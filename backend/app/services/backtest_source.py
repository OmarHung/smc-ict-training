"""回測要用的市場資料：讀取、檢查，並記下「用了哪些資料」。

每個商品讀三樣東西：

- K 線：規則引擎與市場狀態用的時間框架從 `warmup_start` 讀起（暖機），撮合用的時間框架
  如果規則引擎用不到，就只讀 `start` 之後的。**收盤時間晚於 `end` 的 K 線一律不讀**——回測
  結束之後的價格不會進到任何計算裡。
- 資金費率：實際的結算時間與費率。持倉的收付用交易所回報的**實際結算費率**
  （`realized_rate`；沒有回報時才用結算前公布的 `funding_rate`）；特徵用的是公布的費率，
  與資料集相同。沒有資料的期間不會計入，並且會在提醒裡寫明。
- 合約規格：一張代表多少標的、價格與數量的最小單位、最高槓桿。規格沒有同步，或不是正向
  （U 本位）合約，就不回測——系統不會自行假設合約面值。

每一段資料都記下根數、起訖、缺漏的根數與內容雜湊；連同合約規格合起來的雜湊就是這次回測的
「來源資料版本」。
"""

import hashlib
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from itertools import pairwise
from statistics import median
from types import MappingProxyType
from typing import Any

from sqlalchemy.orm import Session

from app.core.timeframes import Timeframe
from app.models import TradingSymbol
from app.modules.backtesting.config import BacktestSpec
from app.modules.backtesting.simulator import SymbolMarket
from app.modules.features.extractor import FundingRates
from app.modules.risk_management.contract import ContractSpec
from app.modules.smc.types import Bar
from app.repositories.analysis import closed_candle_count_stmt
from app.repositories.market_data import find_symbol
from app.services.dataset_source import (
    SeriesInfo,
    SourceDataError,
    SymbolSource,
    load_funding,
    load_series,
    source_data_version,
)

MAX_LISTED = 8
# 兩次結算的間隔超過平常的這麼多倍，就當作中間有資料缺漏
FUNDING_GAP_FACTOR = 1.5
_INSTANT = timedelta(microseconds=1)


class BacktestSourceError(Exception):
    """市場資料不足以回測。訊息可以直接告訴使用者。"""


@dataclass(frozen=True, slots=True)
class MarketSource:
    """一個商品回測要用的全部資料。"""

    data: SymbolSource
    contract: ContractSpec
    settlements: FundingRates = ()
    """（結算時間, 實際結算費率）：持倉的收付用這一份。`data.funding` 是公布的費率，給特徵用。"""
    settlements_checksum: str = ""

    @property
    def symbol(self) -> str:
        return self.data.symbol

    def market(self, spec: BacktestSpec) -> SymbolMarket:
        return SymbolMarket(
            spec=self.contract,
            bars=self.data.series[spec.execution.timeframe],
            funding=self.settlements,
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            **self.data.to_dict(),
            "settlements_checksum": self.settlements_checksum,
            "contract": _contract_dict(self.contract),
        }


def _contract_dict(contract: ContractSpec) -> dict[str, float]:
    return {
        "contract_size": contract.contract_size,
        "tick_size": contract.tick_size,
        "lot_size": contract.lot_size,
        "min_order_size": contract.min_order_size,
        "max_leverage": contract.max_leverage,
    }


# ---- 合約規格 ----
def contract_spec(symbol: TradingSymbol) -> ContractSpec:
    """由交易所同步的規格建立合約規格；缺任何一項，或不是正向合約，就拒絕。"""
    required = {
        "contract_value": symbol.contract_value,
        "tick_size": symbol.tick_size,
        "lot_size": symbol.lot_size,
        "min_order_size": symbol.min_order_size,
        "max_leverage": symbol.max_leverage,
    }
    missing = [name for name, value in required.items() if value is None]
    if missing or not symbol.base_asset:
        raise BacktestSourceError(
            f"{symbol.symbol} 尚未同步合約規格（缺 {'、'.join(missing) or 'base_asset'}），"
            "無法計算部位大小；請先同步 instrument，系統不會自行假設合約面值"
        )
    currency = (symbol.contract_value_currency or "").upper()
    is_linear = currency == symbol.base_asset.upper() and (
        not symbol.settle_asset
        or not symbol.quote_asset
        or symbol.settle_asset.upper() == symbol.quote_asset.upper()
    )
    if not is_linear:
        raise BacktestSourceError(
            f"{symbol.symbol} 的合約面值以 {currency or '未知幣別'} 計價、以 "
            f"{symbol.settle_asset or '未知幣別'} 結算：回測只支援正向（U 本位）合約"
        )
    try:
        return ContractSpec(
            symbol=symbol.symbol,
            contract_size=float(required["contract_value"] or 0.0)
            * float(symbol.contract_multiplier or 1.0),
            tick_size=float(required["tick_size"] or 0.0),
            lot_size=float(required["lot_size"] or 0.0),
            min_order_size=float(required["min_order_size"] or 0.0),
            max_leverage=float(required["max_leverage"] or 0.0),
        )
    except ValueError as exc:
        raise BacktestSourceError(f"{symbol.symbol} 的合約規格不合理：{exc}") from exc


# ---- 讀取 ----
def _warmed_timeframes(spec: BacktestSpec) -> frozenset[Timeframe]:
    """需要暖機資料的時間框架：規則引擎處理的，加上判斷市場狀態用的。"""
    return frozenset({*spec.engine_timeframes, spec.regime.timeframe})


def load_start(spec: BacktestSpec, timeframe: Timeframe) -> datetime:
    """這個時間框架要從哪一刻開始讀取：需要暖機的往前多讀暖機的那一段。"""
    return spec.warmup_start if timeframe in _warmed_timeframes(spec) else spec.start


def require_symbols(session: Session, spec: BacktestSpec) -> list[TradingSymbol]:
    symbols: list[TradingSymbol] = []
    for name in spec.symbols:
        found = find_symbol(session, spec.exchange, name)
        if found is None:
            raise BacktestSourceError(f"找不到標的 {name}（交易所 {spec.exchange}）")
        symbols.append(found)
    return symbols


def require_bar_budget(
    session: Session, spec: BacktestSpec, symbols: Sequence[TradingSymbol], max_bars: int
) -> None:
    total = sum(
        session.scalar(
            closed_candle_count_stmt(symbol.id, timeframe, load_start(spec, timeframe), spec.end)
        )
        or 0
        for symbol in symbols
        for timeframe in spec.data_timeframes
    )
    if total > max_bars:
        raise BacktestSourceError(
            f"這次回測需要讀取 {total} 根 K 線，超過上限 {max_bars} 根；"
            "請縮小時間範圍、減少商品，或改用較大的撮合時間框架"
        )


def _require_in_range(
    spec: BacktestSpec, symbol: str, timeframe: Timeframe, bars: Sequence[Bar]
) -> None:
    if any(bar.open_time >= spec.start for bar in bars):
        return
    raise BacktestSourceError(
        f"{symbol} {timeframe.value} 在指定的範圍（{spec.start.isoformat()} ～ "
        f"{spec.end.isoformat()}）內沒有已收盤的 K 線，請先同步市場資料"
    )


def load_market_source(
    session: Session,
    spec: BacktestSpec,
    symbol: TradingSymbol,
    *,
    requires_bars_in_range: bool = True,
    contract_override: ContractSpec | None = None,
) -> MarketSource:
    """讀取一個商品回測所需的全部資料；任何一個時間框架沒有資料就丟出 `BacktestSourceError`。

    `requires_bars_in_range`：Setup 所在的時間框架與撮合用的時間框架，在 `start` 之後必須有 K 線。
    回測一定要（否則整段範圍沒有東西可以算）；模擬交易剛開始時還沒有，所以不檢查。
    """
    contract = contract_override or contract_spec(symbol)
    if contract.symbol != symbol.symbol:
        raise BacktestSourceError("指定的合約規格與行情商品不同")
    series: dict[Timeframe, Sequence[Bar]] = {}
    info: dict[Timeframe, SeriesInfo] = {}
    for timeframe in spec.data_timeframes:
        start = load_start(spec, timeframe)
        try:
            bars, loaded = load_series(
                session, symbol, timeframe, start, spec.end, closed_by=spec.end
            )
        except SourceDataError as exc:
            raise BacktestSourceError(str(exc)) from exc
        if not bars:
            raise BacktestSourceError(
                f"{symbol.symbol} {timeframe.value} 在 {start.isoformat()} ～ "
                f"{spec.end.isoformat()} 之間沒有已收盤的 K 線；請先同步市場資料"
                "（撮合用的時間框架沒有資料時，可以改用較大的 execution.timeframe）"
            )
        series[timeframe], info[timeframe] = bars, loaded
    if requires_bars_in_range:
        for timeframe in {*spec.trigger_timeframes, spec.execution.timeframe}:
            _require_in_range(spec, symbol.symbol, timeframe, series[timeframe])
    # 結算時間剛好在 `end` 的那一次也要讀到：持倉到最後一刻的部位要付這一次
    until = spec.end + _INSTANT
    funding, funding_checksum = load_funding(session, symbol, spec.warmup_start, until)
    settlements, settlements_checksum = load_funding(
        session, symbol, spec.warmup_start, until, settled=True
    )
    data = SymbolSource(
        symbol=symbol.symbol,
        symbol_id=symbol.id,
        series=MappingProxyType(series),
        info=MappingProxyType(info),
        funding=funding,
        funding_checksum=funding_checksum,
    )
    return MarketSource(
        data=data,
        contract=contract,
        settlements=settlements,
        settlements_checksum=settlements_checksum,
    )


def data_version(sources: Sequence[MarketSource]) -> str:
    """所有輸入資料（K 線、資金費率、合約規格）合起來的雜湊。"""
    digest = hashlib.sha256()
    digest.update(source_data_version([source.data for source in sources]).encode())
    for source in sorted(sources, key=lambda item: item.symbol):
        fields = "|".join(
            f"{name}={value!r}" for name, value in _contract_dict(source.contract).items()
        )
        digest.update(f"\n{source.symbol}|contract|{fields}".encode())
        digest.update(f"\n{source.symbol}|settlements|{source.settlements_checksum}".encode())
    return digest.hexdigest()


def source_summary(spec: BacktestSpec, sources: Sequence[MarketSource]) -> dict[str, Any]:
    """實際讀了哪些資料（存進工作紀錄，讓結果可以追溯到資料）。"""
    return {
        "warmup_start": spec.warmup_start.isoformat(),
        "start": spec.start.isoformat(),
        "end": spec.end.isoformat(),
        "execution_timeframe": spec.execution.timeframe.value,
        "symbols": {source.symbol: source.to_dict() for source in sources},
    }


# ---- 對資料的提醒 ----
def _listed(items: Sequence[str]) -> str:
    shown = "；".join(items[:MAX_LISTED])
    return f"{shown}；另外還有 {len(items) - MAX_LISTED} 項" if len(items) > MAX_LISTED else shown


def _gap_warning(sources: Sequence[MarketSource]) -> str | None:
    gaps = [
        f"{source.symbol} {timeframe.value} 缺 {info.missing_bars} 根"
        for source in sources
        for timeframe, info in source.data.info.items()
        if info.missing_bars
    ]
    if not gaps:
        return None
    return (
        f"K 線有缺漏：{_listed(gaps)}。缺漏期間的型態不會被偵測到，"
        "持倉的停損與停利要到下一根有資料的 K 線才會被檢查（以那一根的開盤價跳空成交）。"
    )


def _coverage_warning(spec: BacktestSpec, sources: Sequence[MarketSource]) -> str | None:
    warmed = _warmed_timeframes(spec)
    problems: list[str] = []
    for source in sources:
        for timeframe, info in source.data.info.items():
            name = f"{source.symbol} {timeframe.value}"
            if info.first_bar_time is None or info.last_close_time is None:
                continue
            if info.first_bar_time > spec.start:
                problems.append(f"{name} 從 {info.first_bar_time.isoformat()} 才有資料")
            elif timeframe in warmed and info.first_bar_time >= spec.warmup_start + timeframe.delta:
                problems.append(
                    f"{name} 的暖機資料不足（從 {info.first_bar_time.isoformat()} 開始）"
                )
            if info.last_close_time + timeframe.delta <= spec.end:
                problems.append(f"{name} 的資料只到 {info.last_close_time.isoformat()}")
    if not problems:
        return None
    return (
        f"資料沒有涵蓋整個回測範圍：{_listed(problems)}。沒有資料的期間不會有任何交易，"
        "年化的指標是以整個指定範圍的天數計算的。"
    )


def _settlement_was_due(spec: BacktestSpec, recorded: Sequence[datetime]) -> bool:
    """範圍內沒有任何資金費率紀錄時：照平常的間隔，範圍結束以前是不是早就該結算了。

    能參考的只有範圍之前的紀錄。不到兩筆時看不出間隔，當作該有（寧可多提醒）。
    """
    intervals = [later - earlier for earlier, later in pairwise(recorded)]
    if not intervals:
        return True
    return recorded[-1] + median(intervals) <= spec.end


def _funding_problems(spec: BacktestSpec, source: MarketSource) -> list[str]:
    recorded = [moment for moment, _ in source.data.funding]
    moments = [moment for moment in recorded if moment > spec.start]
    if not moments:
        # 範圍比結算的間隔短（例如剛開始的模擬交易）時，沒有紀錄不代表缺資料
        if not _settlement_was_due(spec, recorded):
            return []
        return [f"{source.symbol} 在回測範圍內沒有資金費率資料"]
    intervals = [later - earlier for earlier, later in pairwise(moments)]
    if not intervals:
        return []
    limit = median(intervals) * FUNDING_GAP_FACTOR
    problems: list[str] = []
    # 第一筆離 `start` 比平常的間隔還遠：前面那一段沒有資料
    if source.data.funding[0][0] > spec.start and moments[0] - spec.start > limit:
        problems.append(f"{source.symbol} 的資金費率從 {moments[0].isoformat()} 才有")
    gaps = sum(1 for interval in intervals if interval > limit)
    if gaps:
        problems.append(f"{source.symbol} 的資金費率有 {gaps} 段間隔異常地長（可能缺資料）")
    return problems


def _funding_warning(spec: BacktestSpec, sources: Sequence[MarketSource]) -> str | None:
    if not spec.execution.apply_funding:
        return (
            "這次回測設定為不計入資金費率（execution.apply_funding = false）："
            "持倉跨過結算時間的收付沒有算進損益。"
        )
    problems = [problem for source in sources for problem in _funding_problems(spec, source)]
    if not problems:
        return None
    return (
        f"資金費率的資料不完整：{_listed(problems)}。沒有資料的期間不會計入資金費率，"
        "那段期間持倉的成本（或收入）沒有反映在績效裡。"
    )


def source_warnings(spec: BacktestSpec, sources: Sequence[MarketSource]) -> list[str]:
    """市場資料本身的問題：缺漏、涵蓋範圍、資金費率。沒有問題時是空的。"""
    found = (
        _gap_warning(sources),
        _coverage_warning(spec, sources),
        _funding_warning(spec, sources),
    )
    return [warning for warning in found if warning is not None]
