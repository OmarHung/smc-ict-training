"""資料集建置要用的市場資料：讀取、檢查，並記下「用了哪些資料」。

讀取的範圍比配方的 [start, end) 寬：

- 往前多讀 `warmup_days` 天，讓結構、區域、流動性在 `start` 時已經就緒。
- 往後多讀一段（最長的等待成交 + 最長的持有時間），只用來判定 `end` 之前成立的 Setup 的結果。

只讀已收盤的 K 線。每一段資料都記下根數、起訖、缺漏的根數與內容雜湊；全部合起來的雜湊就是
這個資料集的「來源資料版本」——資料有任何不同，這個值就不同。
"""

import hashlib
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from types import MappingProxyType
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.timeframes import Timeframe
from app.models import FundingRateRecord, TradingSymbol
from app.modules.datasets.quality import QualityCheck
from app.modules.datasets.recipe import DatasetRecipe
from app.modules.features.extractor import FundingRates
from app.modules.smc.types import Bar
from app.repositories.analysis import bar_signature, iter_closed_bars

# 等待成交與持有的根數之外，再多讀幾根，確保最後一筆標籤所在的 K 線也讀得到
HORIZON_EXTRA_BARS = 2
MAX_LISTED = 8


class SourceDataError(Exception):
    """市場資料不足以建置資料集。訊息可以直接告訴使用者。"""


@dataclass(frozen=True, slots=True)
class SeriesInfo:
    """一個商品 × 時間框架實際讀到的資料。"""

    timeframe: Timeframe
    bars: int
    first_bar_time: datetime | None
    last_bar_time: datetime | None
    """最後一根 K 線的開盤時間。"""
    missing_bars: int
    checksum: str | None

    @property
    def last_close_time(self) -> datetime | None:
        if self.last_bar_time is None:
            return None
        return self.last_bar_time + self.timeframe.delta

    def to_dict(self) -> dict[str, Any]:
        return {
            "bars": self.bars,
            "first_bar_time": self.first_bar_time.isoformat() if self.first_bar_time else None,
            "last_bar_time": self.last_bar_time.isoformat() if self.last_bar_time else None,
            "missing_bars": self.missing_bars,
            "checksum": self.checksum,
        }


@dataclass(frozen=True, slots=True)
class SymbolSource:
    symbol: str
    symbol_id: int
    series: Mapping[Timeframe, Sequence[Bar]]
    """有資料的時間框架 → K 線。小週期沒有資料時不會出現在這裡。"""
    info: Mapping[Timeframe, SeriesInfo]
    funding: FundingRates
    funding_checksum: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "series": {timeframe.value: info.to_dict() for timeframe, info in self.info.items()},
            "funding_rates": {
                "count": len(self.funding),
                "first_time": self.funding[0][0].isoformat() if self.funding else None,
                "last_time": self.funding[-1][0].isoformat() if self.funding else None,
                "checksum": self.funding_checksum,
            },
        }


def label_horizon(recipe: DatasetRecipe) -> timedelta:
    """`end` 之後還要讀多久的 K 線，才足以判定 `end` 之前成立的 Setup 的結果。"""
    holding = recipe.label.max_holding_bars + HORIZON_EXTRA_BARS
    return max(
        (definition.max_age_bars + holding) * definition.timeframe.delta
        for definition in recipe.definitions
    )


def load_range(recipe: DatasetRecipe) -> tuple[datetime, datetime]:
    """要讀取的 K 線範圍（開盤時間落在 [起, 訖)）。"""
    return recipe.warmup_start, recipe.end + label_horizon(recipe)


def required_timeframes(recipe: DatasetRecipe) -> tuple[Timeframe, ...]:
    """沒有資料就無法建置的時間框架：規則引擎用的，加上判斷市場狀態用的。"""
    needed = {*recipe.engine_timeframes, recipe.regime.timeframe}
    return tuple(sorted(needed, key=lambda timeframe: timeframe.seconds))


def load_series(
    session: Session,
    symbol: TradingSymbol,
    timeframe: Timeframe,
    start: datetime,
    end: datetime,
    *,
    closed_by: datetime | None = None,
) -> tuple[list[Bar], SeriesInfo]:
    """讀出開盤時間落在 [start, end) 的已收盤 K 線，以及這一段資料的摘要與內容雜湊。

    `closed_by`：有給的話，收盤時間晚於這一刻的 K 線不讀（也不算進雜湊）。
    """
    digest = hashlib.sha256()
    bars: list[Bar] = []
    missing = 0
    for bar in iter_closed_bars(session, symbol.id, timeframe, start=start, end=end):
        if closed_by is not None and bar.close_time > closed_by:
            break
        if bar.close_time - bar.open_time != timeframe.delta:
            raise SourceDataError(
                f"{symbol.symbol} {timeframe.value} 的 K 線 {bar.open_time.isoformat()} "
                "收盤時間與時間框架不符，無法使用；請檢查這段市場資料"
            )
        if bars:
            missing += (bar.open_time - bars[-1].close_time) // timeframe.delta
        digest.update(bar_signature(bar))
        bars.append(bar)
    info = SeriesInfo(
        timeframe=timeframe,
        bars=len(bars),
        first_bar_time=bars[0].open_time if bars else None,
        last_bar_time=bars[-1].open_time if bars else None,
        missing_bars=missing,
        checksum=digest.hexdigest() if bars else None,
    )
    return bars, info


def load_funding(
    session: Session,
    symbol: TradingSymbol,
    start: datetime,
    end: datetime,
    *,
    settled: bool = False,
) -> tuple[FundingRates, str]:
    """讀出結算時間落在 [start, end) 的資金費率，以及它們的內容雜湊。

    `settled`：False 是結算前公布的費率（特徵用的就是這個，資料集與回測要一致）；
    True 是交易所事後回報的**實際結算費率**，沒有回報時才退回公布的費率——
    計算持倉實際收付的金額要用這一個。
    """
    rate = (
        func.coalesce(FundingRateRecord.realized_rate, FundingRateRecord.funding_rate)
        if settled
        else FundingRateRecord.funding_rate
    )
    stmt = (
        select(FundingRateRecord.funding_time, rate)
        .where(
            FundingRateRecord.symbol_id == symbol.id,
            FundingRateRecord.funding_time >= start,
            FundingRateRecord.funding_time < end,
        )
        .order_by(FundingRateRecord.funding_time)
    )
    rates = [(moment, float(rate)) for moment, rate in session.execute(stmt).all()]
    digest = hashlib.sha256()
    for moment, rate in rates:
        digest.update(f"{moment.isoformat()}|{rate!r}\n".encode())
    return tuple(rates), digest.hexdigest()


def load_symbol_source(
    session: Session, recipe: DatasetRecipe, symbol: TradingSymbol
) -> SymbolSource:
    """讀取一個商品建置所需的全部資料；必要的時間框架沒有資料時丟出 `SourceDataError`。"""
    start, end = load_range(recipe)
    required = required_timeframes(recipe)
    series: dict[Timeframe, Sequence[Bar]] = {}
    info: dict[Timeframe, SeriesInfo] = {}
    for timeframe in recipe.data_timeframes:
        bars, loaded = load_series(session, symbol, timeframe, start, end)
        info[timeframe] = loaded
        if bars:
            series[timeframe] = bars
        elif timeframe in required:
            raise SourceDataError(
                f"{symbol.symbol} {timeframe.value} 在 {start.isoformat()} ～ {end.isoformat()} "
                "之間沒有已收盤的 K 線，請先同步市場資料"
            )
    for timeframe in recipe.trigger_timeframes:
        in_range = [bar for bar in series[timeframe] if recipe.start <= bar.open_time < recipe.end]
        if not in_range:
            raise SourceDataError(
                f"{symbol.symbol} {timeframe.value} 在指定的範圍（{recipe.start.isoformat()} ～ "
                f"{recipe.end.isoformat()}）內沒有已收盤的 K 線，請先同步市場資料"
            )
    funding, funding_checksum = load_funding(session, symbol, recipe.warmup_start, recipe.end)
    return SymbolSource(
        symbol=symbol.symbol,
        symbol_id=symbol.id,
        series=MappingProxyType(series),
        info=MappingProxyType(info),
        funding=funding,
        funding_checksum=funding_checksum,
    )


def source_data_version(sources: Sequence[SymbolSource]) -> str:
    """所有輸入資料（每個商品每個時間框架的 K 線，加上資金費率）合起來的雜湊。"""
    digest = hashlib.sha256()
    for source in sorted(sources, key=lambda item: item.symbol):
        for timeframe, info in source.info.items():
            digest.update(
                f"{source.symbol}|{timeframe.value}|{info.bars}|{info.checksum}\n".encode()
            )
        digest.update(f"{source.symbol}|funding|{source.funding_checksum}\n".encode())
    return digest.hexdigest()


# ---- 市場資料的品質檢查 ----
def _listed(items: Sequence[str]) -> str:
    shown = "；".join(items[:MAX_LISTED])
    return f"{shown}；另外還有 {len(items) - MAX_LISTED} 項" if len(items) > MAX_LISTED else shown


def _gaps(recipe: DatasetRecipe, sources: Sequence[SymbolSource]) -> QualityCheck:
    required = required_timeframes(recipe)
    gaps = [
        f"{source.symbol} {timeframe.value} 缺 {source.info[timeframe].missing_bars} 根"
        for source in sources
        for timeframe in required
        if source.info[timeframe].missing_bars
    ]
    if gaps:
        detail = f"K 線有缺漏（缺漏期間的型態不會被偵測到）：{_listed(gaps)}"
        return QualityCheck("source_gaps", "warn", detail)
    return QualityCheck("source_gaps", "pass", "規則引擎使用的 K 線沒有缺漏")


def _coverage(recipe: DatasetRecipe, sources: Sequence[SymbolSource]) -> QualityCheck:
    problems: list[str] = []
    for source in sources:
        for timeframe in required_timeframes(recipe):
            info = source.info[timeframe]
            name = f"{source.symbol} {timeframe.value}"
            if info.first_bar_time is None or info.last_close_time is None:
                continue
            if info.first_bar_time > recipe.start:
                problems.append(f"{name} 從 {info.first_bar_time.isoformat()} 才有資料")
            elif info.first_bar_time >= recipe.warmup_start + timeframe.delta:
                problems.append(
                    f"{name} 的暖機資料不足（從 {info.first_bar_time.isoformat()} 開始）"
                )
            if info.last_close_time < recipe.end:
                problems.append(f"{name} 的資料只到 {info.last_close_time.isoformat()}")
    if problems:
        detail = f"資料沒有涵蓋整個範圍：{_listed(problems)}"
        return QualityCheck("source_coverage", "warn", detail)
    return QualityCheck("source_coverage", "pass", "資料涵蓋暖機期間與整個範圍")


def _lower_timeframes(recipe: DatasetRecipe, sources: Sequence[SymbolSource]) -> QualityCheck:
    lower = recipe.label.lower_timeframes
    if not lower:
        detail = "沒有使用小週期資料：同一根 K 線內無法分辨先後時一律採保守假設"
        return QualityCheck("lower_timeframe_data", "pass", detail)
    absent = [
        f"{source.symbol} 沒有 {small.value} 的 K 線（{timeframe.value} 的 Setup 改用保守假設）"
        for source in sources
        for timeframe, small in lower.items()
        if small not in source.series
    ]
    if absent:
        return QualityCheck("lower_timeframe_data", "warn", _listed(absent))
    return QualityCheck("lower_timeframe_data", "pass", "判斷先後用的小週期 K 線都有資料")


def _funding(recipe: DatasetRecipe, sources: Sequence[SymbolSource]) -> QualityCheck:
    problems: list[str] = []
    for source in sources:
        if not source.funding:
            problems.append(f"{source.symbol} 沒有資金費率資料")
        elif source.funding[0][0] > recipe.start:
            problems.append(f"{source.symbol} 的資金費率從 {source.funding[0][0].isoformat()} 才有")
    if problems:
        detail = f"{_listed(problems)}。沒有資料的期間，funding_rate 特徵是空的"
        return QualityCheck("funding_data", "warn", detail)
    return QualityCheck("funding_data", "pass", "資金費率涵蓋整個範圍")


def source_checks(
    recipe: DatasetRecipe, sources: Sequence[SymbolSource]
) -> tuple[QualityCheck, ...]:
    """市場資料本身的檢查：缺漏、涵蓋範圍、小週期資料、資金費率。"""
    return (
        _gaps(recipe, sources),
        _coverage(recipe, sources),
        _lower_timeframes(recipe, sources),
        _funding(recipe, sources),
    )
