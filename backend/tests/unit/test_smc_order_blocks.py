"""Order Block 判定的測試。每個案例的 K 線都可以用手推算出結果。"""

from datetime import datetime
from typing import ClassVar

import pytest

from app.modules.smc.config import OrderBlockConfig
from app.modules.smc.order_blocks import find_order_block
from app.modules.smc.types import Bar, BreakKind, Direction, Scope, StructureBreak
from tests.fixtures.bars import bar_time, close_time, ohlc_bars

pytestmark = pytest.mark.unit

# 第 1 根的高點 102 是被突破的 Swing High；第 3 根的低點 99.5 是走勢起點；第 5 根收盤突破。
BULLISH_LEG = [
    (100.0, 101.0, 99.0, 100.5),
    (100.5, 102.0, 100.0, 101.5),
    (101.5, 101.8, 100.5, 100.8),  # 陰線
    (100.8, 101.0, 99.5, 99.8),  # 陰線，走勢起點
    (99.8, 101.5, 99.7, 101.4),
    (101.4, 103.5, 101.3, 103.2),  # 突破 102
]
# 上面那組的鏡像（以 200 為軸）
BEARISH_LEG = [(200 - o, 200 - low, 200 - h, 200 - c) for o, h, low, c in BULLISH_LEG]


def break_at(
    index: int, level_index: int, level: float, direction: Direction = Direction.BULLISH
) -> StructureBreak:
    return StructureBreak(
        kind=BreakKind.BOS,
        scope=Scope.INTERNAL,
        direction=direction,
        level=level,
        level_time=bar_time(level_index),
        time=bar_time(index),
        confirmed_at=close_time(index),
        trend_before=None,
        with_displacement=True,
        after_sweep=False,
    )


def bullish_history() -> tuple[list[Bar], StructureBreak]:
    return ohlc_bars(BULLISH_LEG), break_at(5, level_index=1, level=102.0)


class TestFindOrderBlock:
    DISPLACED: ClassVar[set[tuple[Direction, datetime]]] = {(Direction.BULLISH, bar_time(5))}

    def test_bullish_order_block_is_the_last_bearish_candle_at_the_leg_origin(self) -> None:
        history, structure_break = bullish_history()

        found = find_order_block(history, structure_break, self.DISPLACED, OrderBlockConfig())

        assert found is not None
        assert found.direction is Direction.BULLISH
        assert found.bar.open_time == bar_time(3)
        assert (found.top, found.bottom) == (101.0, 99.5)
        assert found.origin_time == bar_time(3)

    def test_body_boundary_uses_open_and_close_only(self) -> None:
        history, structure_break = bullish_history()
        config = OrderBlockConfig(boundary="body")

        found = find_order_block(history, structure_break, self.DISPLACED, config)

        assert found is not None
        assert (found.top, found.bottom) == (100.8, 99.8)

    def test_walks_back_when_the_origin_candle_is_not_an_opposite_candle(self) -> None:
        rows = list(BULLISH_LEG)
        rows[3] = (100.8, 101.0, 99.5, 100.9)  # 起點是陽線（下影線很長）
        history = ohlc_bars(rows)

        found = find_order_block(
            history, break_at(5, level_index=1, level=102.0), self.DISPLACED, OrderBlockConfig()
        )

        assert found is not None
        assert found.bar.open_time == bar_time(2)  # 往回找到的最後一根陰線
        assert (found.top, found.bottom) == (101.8, 100.5)
        assert found.origin_time == bar_time(3)

    def test_latest_candle_wins_when_several_share_the_lowest_low(self) -> None:
        rows = list(BULLISH_LEG)
        rows[2] = (101.5, 101.8, 99.5, 100.8)  # 與第 3 根同樣的低點
        history = ohlc_bars(rows)

        found = find_order_block(
            history, break_at(5, level_index=1, level=102.0), self.DISPLACED, OrderBlockConfig()
        )

        assert found is not None and found.origin_time == bar_time(3)

    def test_bearish_order_block_is_the_last_bullish_candle_at_the_leg_origin(self) -> None:
        history = ohlc_bars(BEARISH_LEG)
        structure_break = break_at(5, level_index=1, level=98.0, direction=Direction.BEARISH)

        found = find_order_block(
            history, structure_break, {(Direction.BEARISH, bar_time(5))}, OrderBlockConfig()
        )

        assert found is not None
        assert found.direction is Direction.BEARISH
        assert found.bar.open_time == bar_time(3)
        assert (found.top, found.bottom) == (100.5, 99.0)

    def test_no_order_block_without_a_displacement_in_the_leg(self) -> None:
        history, structure_break = bullish_history()

        assert find_order_block(history, structure_break, set(), OrderBlockConfig()) is None

    @pytest.mark.parametrize(
        "displacement",
        [
            (Direction.BULLISH, bar_time(1)),  # 在走勢起點之前
            (Direction.BEARISH, bar_time(4)),  # 方向相反
        ],
    )
    def test_displacement_must_be_inside_the_leg_and_in_the_same_direction(
        self, displacement: tuple[Direction, datetime]
    ) -> None:
        history, structure_break = bullish_history()

        found = find_order_block(history, structure_break, {displacement}, OrderBlockConfig())

        assert found is None

    def test_displacement_requirement_can_be_turned_off(self) -> None:
        history, structure_break = bullish_history()
        config = OrderBlockConfig(require_displacement=False)

        found = find_order_block(history, structure_break, set(), config)

        assert found is not None and found.bar.open_time == bar_time(3)

    def test_gives_up_when_no_opposite_candle_is_within_the_lookback(self) -> None:
        rows = list(BULLISH_LEG)
        rows[3] = (100.8, 101.0, 99.5, 100.9)  # 起點是陽線
        history = ohlc_bars(rows)
        config = OrderBlockConfig(max_lookback=1)  # 只看起點那一根

        found = find_order_block(
            history, break_at(5, level_index=1, level=102.0), self.DISPLACED, config
        )

        assert found is None

    def test_returns_none_when_the_history_does_not_reach_past_the_broken_swing(self) -> None:
        history, _ = bullish_history()
        structure_break = break_at(9, level_index=8, level=102.0)

        assert find_order_block(history, structure_break, set(), OrderBlockConfig()) is None
        assert find_order_block([], structure_break, set(), OrderBlockConfig()) is None

    def test_leg_starts_at_the_oldest_bar_when_the_broken_swing_left_the_history(self) -> None:
        history, structure_break = bullish_history()
        truncated = history[2:]  # 被突破的 Swing 已不在保留的 K 線內

        found = find_order_block(truncated, structure_break, self.DISPLACED, OrderBlockConfig())

        assert found is not None and found.bar.open_time == bar_time(3)


class TestOrderBlockContext:
    """Order Block 另外記錄：造成突破的走勢裡有沒有 Displacement、有沒有留下 FVG。"""

    DISPLACED: ClassVar[set[tuple[Direction, datetime]]] = {(Direction.BULLISH, bar_time(5))}

    def test_candidate_records_the_displacement_in_the_leg(self) -> None:
        history, structure_break = bullish_history()
        optional = OrderBlockConfig(require_displacement=False)

        with_it = find_order_block(history, structure_break, self.DISPLACED, optional)
        without = find_order_block(history, structure_break, set(), optional)

        assert with_it is not None and with_it.with_displacement is True
        assert without is not None and without.with_displacement is False

    def test_candidate_records_an_fvg_left_by_the_leg(self) -> None:
        history, structure_break = bullish_history()
        gap_in_leg = {(Direction.BULLISH, bar_time(4))}

        found = find_order_block(
            history, structure_break, self.DISPLACED, OrderBlockConfig(), fvg_times=gap_in_leg
        )

        assert found is not None and found.with_fvg is True

    @pytest.mark.parametrize(
        "gap",
        [
            pytest.param((Direction.BULLISH, bar_time(2)), id="before-the-leg-origin"),
            pytest.param((Direction.BEARISH, bar_time(4)), id="opposite-direction"),
        ],
    )
    def test_fvg_must_be_inside_the_leg_and_in_the_same_direction(
        self, gap: tuple[Direction, datetime]
    ) -> None:
        history, structure_break = bullish_history()

        found = find_order_block(
            history, structure_break, self.DISPLACED, OrderBlockConfig(), fvg_times={gap}
        )

        assert found is not None and found.with_fvg is False

    def test_order_block_can_require_an_fvg(self) -> None:
        history, structure_break = bullish_history()
        config = OrderBlockConfig(require_fvg=True)
        gap_in_leg = {(Direction.BULLISH, bar_time(4))}

        assert find_order_block(history, structure_break, self.DISPLACED, config) is None
        assert (
            find_order_block(history, structure_break, self.DISPLACED, config, fvg_times=gap_in_leg)
            is not None
        )
