"""Setup 引擎測試用的合成情境。

每一段走勢都是手算過的：哪一根 K 線掃了流動性、哪一根完成 MSS、哪一根留下 FVG，
寫在各列的註解裡。合成 K 線不代表任何真實行情。
"""

from collections.abc import Mapping, Sequence
from datetime import datetime
from typing import Any

from app.core.timeframes import Timeframe
from app.modules.setups.definition import SetupDefinition
from app.modules.setups.definition_io import definition_from_dict
from app.modules.setups.engine import SetupEngine, SetupStep
from app.modules.setups.types import DetectedSetup
from app.modules.smc.config import (
    DisplacementConfig,
    LiquidityConfig,
    SessionConfig,
    SmcConfig,
    SwingConfig,
)
from app.modules.smc.multi_timeframe import merge_bars
from app.modules.smc.types import Bar
from tests.fixtures.bars import BAR_START, DEFAULT_TIMEFRAME, ohlc_bars

Row = tuple[float, float, float, float]

_SMALL_SWINGS = SwingConfig(internal_left=1, internal_right=1, external_left=50, external_right=50)

# 只看內部結構（1/1）、沒有時段與期間價位的小型設定
SMALL = SmcConfig(
    swing=_SMALL_SWINGS,
    displacement=DisplacementConfig(atr_period=3),
    liquidity=LiquidityConfig(
        swing_scopes=("internal",),
        track_previous_day=False,
        track_previous_week=False,
        track_previous_month=False,
        track_sessions=False,
    ),
    session=SessionConfig(sessions=(), opens=()),
)

# 內部結構（1/1）加上預設的時段、Kill Zone 與開盤價
WITH_SESSIONS = SmcConfig(swing=_SMALL_SWINGS, displacement=DisplacementConfig(atr_period=3))

# 下跌 → 掃低 → 向上轉向：(open, high, low, close)
LONG_REVERSAL: list[Row] = [
    (110.0, 110.5, 108.0, 108.5),
    (108.5, 109.5, 107.5, 109.0),  # 1：Swing Low 107.5
    (109.0, 110.0, 108.5, 108.8),  # 2：Swing High 110
    (108.8, 109.0, 106.0, 106.5),  # 3：收盤跌破 107.5 → 空方 BOS（趨勢向下）
    (106.5, 107.5, 105.0, 107.0),  # 4：Swing Low 105
    (107.0, 108.0, 106.5, 107.2),  # 5：Swing High 108
    (107.2, 107.4, 104.0, 105.5),  # 6：跌破 105 後收回 → 掃掉下方流動性（極值 104）
    (105.5, 109.5, 105.3, 109.2),  # 7：Displacement，收盤突破 108 → CHoCH + MSS；多方 OB 104–107.4
    (109.2, 111.0, 108.6, 110.5),  # 8：第 6 根高點 107.4 < 第 8 根低點 108.6 → 多方 FVG
    (110.5, 111.2, 109.8, 110.0),  # 9：又一個多方 FVG 109.5–109.8；Swing High 111.2
    (110.0, 110.4, 109.0, 109.3),  # 10：確認 Swing High 111.2 → Dealing Range 104–111.2
    (109.3, 109.9, 108.9, 109.6),
]

MIRROR_PIVOT = 220.0


def mirror(rows: Sequence[Row], pivot: float = MIRROR_PIVOT) -> list[Row]:
    """把走勢上下顛倒（價格 p → pivot - p）：多方情境變成完全對稱的空方情境。"""
    return [(pivot - o, pivot - low, pivot - high, pivot - c) for o, high, low, c in rows]


def make_definition(model: str, **changes: Any) -> SetupDefinition:
    """測試用的定義：停損不加緩衝（數字好算），其餘使用預設值；只覆寫想檢查的欄位。"""
    data: dict[str, Any] = {
        "name": f"{model}_test",
        "model": model,
        "version": "1.0.0",
        "timeframe": DEFAULT_TIMEFRAME.value,
        "stop_loss": {"buffer_atr": 0.0},
    }
    return definition_from_dict({**data, **changes})


def run_steps(
    definitions: SetupDefinition | Sequence[SetupDefinition],
    series: Mapping[Timeframe, Sequence[Bar]],
    *,
    configs: Mapping[Timeframe, SmcConfig] | None = None,
) -> list[SetupStep]:
    """跑完整段多時間框架的 K 線，回傳每一根 K 線的處理結果（依收盤時間）。"""
    chosen = [definitions] if isinstance(definitions, SetupDefinition) else list(definitions)
    engine = SetupEngine("TEST-USDT", chosen, configs=configs)
    return [engine.on_bar(timeframe, bar) for timeframe, bar in merge_bars(series)]


def detect(
    definitions: SetupDefinition | Sequence[SetupDefinition],
    rows: Sequence[Row],
    *,
    config: SmcConfig = SMALL,
    timeframe: Timeframe = DEFAULT_TIMEFRAME,
    start: datetime = BAR_START,
) -> list[list[DetectedSetup]]:
    """單一時間框架：回傳每一根 K 線收盤時成立的 Setup。"""
    bars = ohlc_bars(rows, timeframe=timeframe, start=start)
    steps = run_steps(definitions, {timeframe: bars}, configs={timeframe: config})
    return [list(step.setups) for step in steps]


def only(setups_per_bar: Sequence[Sequence[DetectedSetup]]) -> tuple[int, DetectedSetup]:
    """整段走勢裡唯一的那個 Setup：（第幾根 K 線, Setup）。不是剛好一個就失敗。"""
    found = [(index, setup) for index, setups in enumerate(setups_per_bar) for setup in setups]
    assert len(found) == 1, f"預期剛好一個 Setup，實際有 {len(found)} 個"
    return found[0]
