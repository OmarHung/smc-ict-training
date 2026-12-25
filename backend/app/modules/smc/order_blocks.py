"""Order Block 的判定。

Order Block 是「造成結構突破的那段走勢起點之前，最後一根反向的 K 線」：

1. 結構被突破（BOS 或 CHoCH）時，往回找這段走勢的起點：
   被突破的 Swing 之後，到突破當根為止，價格最低（多方）或最高（空方）的那根 K 線。
2. 從起點（含）往回找最後一根反向 K 線：多方突破找陰線，空方突破找陽線。
3. 可要求這段走勢中必須有同方向的 Displacement（`require_displacement`）、
   或必須留下同方向的 FVG（`require_fvg`），否則不建立。兩者是否出現都會記錄在結果裡。

區域範圍可設定為含影線（`wick`）或只取實體（`body`）。
Order Block 在突破當根收盤時才成立，所以起點到突破之間的 K 線不算回測。
"""

from collections.abc import Collection, Sequence
from dataclasses import dataclass
from datetime import datetime

from app.modules.smc.config import OrderBlockConfig
from app.modules.smc.types import Bar, Direction, StructureBreak


@dataclass(frozen=True, slots=True)
class OrderBlockCandidate:
    direction: Direction
    bar: Bar
    top: float
    bottom: float
    origin_time: datetime
    """走勢起點那根 K 線。"""
    with_displacement: bool = False
    """走勢起點到突破之間有同方向的 Displacement。"""
    with_fvg: bool = False
    """走勢起點到突破之間留下了同方向的 FVG。"""


def _origin_index(history: Sequence[Bar], first: int, direction: Direction) -> int:
    """走勢起點：區間內的最低點（多方）或最高點（空方）；有多根相同時取最晚的一根。"""
    indices = range(first, len(history))
    if direction is Direction.BULLISH:
        return min(indices, key=lambda index: (history[index].low, -index))
    return max(indices, key=lambda index: (history[index].high, index))


def _is_opposite(bar: Bar, direction: Direction) -> bool:
    return bar.is_bearish if direction is Direction.BULLISH else bar.is_bullish


def find_order_block(
    history: Sequence[Bar],
    structure_break: StructureBreak,
    displacement_times: Collection[tuple[Direction, datetime]],
    config: OrderBlockConfig,
    fvg_times: Collection[tuple[Direction, datetime]] = (),
) -> OrderBlockCandidate | None:
    """`history` 是由舊到新、以突破當根結尾的近期 K 線。找不到符合條件的 K 線時回傳 None。

    `displacement_times` 是 Displacement 所在的 K 線；`fvg_times` 是 FVG 中間那根 K 線。
    """
    if not history:
        return None
    direction = structure_break.direction
    leg_start = next(
        (i for i, bar in enumerate(history) if bar.open_time > structure_break.level_time), None
    )
    if leg_start is None:
        return None
    origin = _origin_index(history, leg_start, direction)

    origin_time, break_time = history[origin].open_time, history[-1].open_time

    def in_leg(moments: Collection[tuple[Direction, datetime]]) -> bool:
        return any(
            found_direction is direction and origin_time <= moment <= break_time
            for found_direction, moment in moments
        )

    with_displacement, with_fvg = in_leg(displacement_times), in_leg(fvg_times)
    if config.require_displacement and not with_displacement:
        return None
    if config.require_fvg and not with_fvg:
        return None

    oldest = max(0, origin - config.max_lookback + 1)
    for index in range(origin, oldest - 1, -1):
        bar = history[index]
        if not _is_opposite(bar, direction):
            continue
        if config.boundary == "wick":
            top, bottom = bar.high, bar.low
        else:
            top, bottom = max(bar.open, bar.close), min(bar.open, bar.close)
        return OrderBlockCandidate(
            direction, bar, top, bottom, origin_time, with_displacement, with_fvg
        )
    return None
