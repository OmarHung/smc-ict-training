"""資料集（建置服務 + 資料庫 + API）測試共用的建構工具。

市場資料是固定種子的隨機走勢：5 分鐘 K 線，加上由它合成的 15 分鐘與 1 小時 K 線，寫進測試交易
（測試結束時 rollback）。六個模型在 15 分鐘上偵測，1 小時當作 HTF Bias 與市場狀態。
"""

from datetime import timedelta
from functools import cache
from typing import Any

from sqlalchemy.orm import Session

from app.core.timeframes import Timeframe
from app.modules.datasets.assembly import AssembledDataset, assemble
from app.modules.datasets.builder import LabelSettings, build_symbol
from app.modules.datasets.recipe import DatasetRecipe, SplitSettings
from app.modules.datasets.regime import RegimeConfig
from app.modules.smc.types import Bar
from app.repositories.analysis import iter_closed_bars
from app.services.dataset_source import load_range
from tests.fixtures.analysis import PRICE_DECIMALS, store_bars
from tests.fixtures.bars import BAR_START, aggregate_bars, random_walk_bars
from tests.fixtures.setups import make_definition

M5, M15, H1 = Timeframe.M5, Timeframe.M15, Timeframe.H1
BTC, ETH = "BTC-USDT-SWAP", "ETH-USDT-SWAP"
FIVE_MINUTE_BARS = 3600  # 1200 根 15 分鐘 K 線，12.5 天
MODELS = (
    "sweep_mss_fvg",
    "order_block_retest",
    "breaker_retest",
    "ote_entry",
    "silver_bullet",
    "judas_swing",
)
WARMUP_DAYS = 2
RANGE_START = BAR_START + timedelta(days=WARMUP_DAYS)
RANGE_END = BAR_START + timedelta(days=11)


@cache
def five_minute_bars(seed: int = 11, count: int = FIVE_MINUTE_BARS) -> tuple[Bar, ...]:
    """價格取到小數兩位的隨機合成 5 分鐘 K 線（存進資料庫再讀出來不會改變）。"""

    def rounded(bar: Bar) -> Bar:
        values = (bar.open, bar.high, bar.low, bar.close, bar.volume)
        return Bar(bar.open_time, bar.close_time, *(round(v, PRICE_DECIMALS) for v in values))

    return tuple(rounded(bar) for bar in random_walk_bars(count, seed=seed, timeframe=M5))


def series_of(five: tuple[Bar, ...]) -> dict[Timeframe, list[Bar]]:
    quarter = aggregate_bars(five, M15, 3)
    return {M5: list(five), M15: quarter, H1: aggregate_bars(quarter, H1, 4)}


def store_series(
    session: Session,
    symbol_id: int,
    *,
    seed: int = 11,
    skip: tuple[Timeframe, ...] = (),
) -> dict[Timeframe, list[Bar]]:
    """把一個商品的 5m / 15m / 1H K 線寫進測試交易；`skip` 列出的時間框架不寫。"""
    series = series_of(five_minute_bars(seed))
    for timeframe, bars in series.items():
        if timeframe not in skip:
            store_bars(session, symbol_id, bars, timeframe=timeframe)
    return series


def make_recipe(symbols: tuple[str, ...] = (BTC,), **changes: Any) -> DatasetRecipe:
    settings: dict[str, Any] = {
        "exchange": "okx",
        "symbols": symbols,
        "start": RANGE_START,
        "end": RANGE_END,
        "warmup_days": WARMUP_DAYS,
        "definitions": tuple(
            make_definition(
                model,
                bias_timeframes=["1H"],
                optional=["htf_bias_aligned"],
                stop_loss={"buffer_atr": 0.1},
            )
            for model in MODELS
        ),
        "regime": RegimeConfig(timeframe=H1),
        "label": LabelSettings(max_holding_bars=48, lower_timeframes={M15: M5}),
        "split": SplitSettings(embargo_hours=6.0),
        **changes,
    }
    return DatasetRecipe(**settings)


def pipeline_output(
    session: Session, recipe: DatasetRecipe, symbol_ids: dict[str, int]
) -> AssembledDataset:
    """直接執行純運算的流程（讀資料庫裡的 K 線），作為「資料庫裡應該有什麼」的對照。"""
    start, end = load_range(recipe)
    builds = []
    for symbol in recipe.symbols:
        loaded = {
            timeframe: list(
                iter_closed_bars(session, symbol_ids[symbol], timeframe, start=start, end=end)
            )
            for timeframe in recipe.data_timeframes
        }
        builds.append(
            build_symbol(
                symbol,
                {timeframe: bars for timeframe, bars in loaded.items() if bars},
                definitions=recipe.definitions,
                configs=recipe.smc_configs,
                regime=recipe.regime,
                label=recipe.label,
                start=recipe.start,
                end=recipe.end,
            )
        )
    return assemble(recipe, builds)
