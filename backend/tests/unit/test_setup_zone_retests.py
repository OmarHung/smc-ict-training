"""Order Block Retest 與 Breaker Block Retest 模型。"""

import pytest

from app.core.trading import TradeDirection
from app.modules.setups.types import SetupStatus
from tests.fixtures.bars import bar_time, close_time
from tests.fixtures.setups import LONG_REVERSAL, Row, detect, make_definition, mirror, only

pytestmark = pytest.mark.unit

# 上漲後反轉：第 3 根是多方 Order Block，第 8 根收盤跌破它 → 轉成空方 Breaker
BREAKER_SCENARIO: list[Row] = [
    (100.0, 101.0, 99.0, 100.5),
    (100.5, 102.0, 100.0, 101.5),
    (101.5, 103.0, 101.0, 102.5),  # 2：Swing High 103
    (102.5, 102.8, 100.5, 101.0),  # 3：之後成為多方 Order Block 100.5–102.8
    (101.0, 106.0, 100.8, 105.5),  # 4：Displacement，收盤突破 103 → BOS
    (105.5, 108.0, 105.0, 107.5),  # 5：之後成為空方 Order Block 105–108
    (107.5, 108.5, 104.0, 104.5),
    (104.5, 105.0, 102.0, 102.5),
    (102.5, 103.0, 96.0, 96.5),  # 8：收盤跌破 100.5 → CHoCH + MSS；OB 失效 → Breaker
    (96.5, 97.0, 95.0, 96.0),
]


class TestOrderBlockRetest:
    MODEL = "order_block_retest"

    def test_setup_appears_when_the_break_that_creates_the_block_is_confirmed(self) -> None:
        index, setup = only(detect(make_definition(self.MODEL), LONG_REVERSAL))

        assert index == 7
        assert setup.detected_at == close_time(7)
        assert setup.direction is TradeDirection.LONG

    def test_entry_zone_is_the_block_and_the_stop_is_its_far_side(self) -> None:
        near_edge = make_definition(self.MODEL, entry={"level": 0.0})

        _, setup = only(detect(near_edge, LONG_REVERSAL))

        assert (setup.entry_low, setup.entry_high) == (104.0, 107.4)
        assert setup.entry_price == 107.4  # 近端：價格由上往下先碰到的上緣
        assert setup.stop_loss == 104.0
        assert setup.take_profit == pytest.approx(107.4 + 2 * 3.4)
        assert setup.evidence["order_block"]["time"] == bar_time(6).isoformat()

    def test_conditions_describe_the_move_that_created_the_block(self) -> None:
        _, setup = only(detect(make_definition(self.MODEL), LONG_REVERSAL))

        assert setup.conditions["ob_with_displacement"] is True
        assert setup.conditions["ob_from_choch"] is True
        assert setup.conditions["ob_external"] is False  # 由內部結構的突破建立
        assert setup.conditions["after_sweep"] is True  # 第 6 根才掃過下方流動性
        # 突破當根收盤時 FVG 還沒成立（要等第 8 根收盤）
        assert setup.conditions["ob_with_fvg"] is False

    def test_sweep_condition_only_looks_back_a_limited_number_of_bars(self) -> None:
        definition = make_definition(self.MODEL, params={"sweep_lookback": 1})

        _, setup = only(detect(definition, LONG_REVERSAL))

        assert setup.conditions["after_sweep"] is False  # Sweep 在前一根，不在這一根

    def test_bearish_block_gives_a_short_setup(self) -> None:
        index, setup = only(detect(make_definition(self.MODEL), mirror(LONG_REVERSAL)))

        assert (index, setup.direction) == (7, TradeDirection.SHORT)
        assert (setup.entry_low, setup.entry_high) == pytest.approx((112.6, 116.0))
        assert setup.stop_loss == pytest.approx(116.0)

    def test_each_block_produces_its_own_setup(self) -> None:
        setups_per_bar = detect(make_definition(self.MODEL), BREAKER_SCENARIO)
        found = {
            index: [s.direction for s in setups] for index, setups in enumerate(setups_per_bar)
        }

        assert {index: directions for index, directions in found.items() if directions} == {
            4: [TradeDirection.LONG],
            8: [TradeDirection.SHORT],
        }


class TestBreakerRetest:
    MODEL = "breaker_retest"

    def test_setup_appears_when_the_order_block_fails(self) -> None:
        index, setup = only(detect(make_definition(self.MODEL), BREAKER_SCENARIO))

        assert index == 8
        assert setup.detected_at == close_time(8)
        assert setup.direction is TradeDirection.SHORT  # 多方 OB 失效 → 空方 Breaker

    def test_entry_zone_is_the_failed_block_and_the_stop_is_above_it(self) -> None:
        near_edge = make_definition(self.MODEL, entry={"level": 0.0})

        _, setup = only(detect(near_edge, BREAKER_SCENARIO))

        assert (setup.entry_low, setup.entry_high) == (100.5, 102.8)
        assert setup.entry_price == 100.5  # 近端：價格由下往上先碰到的下緣
        assert setup.stop_loss == 102.8
        assert setup.take_profit == pytest.approx(100.5 - 2 * 2.3)
        assert setup.evidence["breaker"]["kind"] == "breaker"

    def test_breaker_conditions(self) -> None:
        definition = make_definition(self.MODEL, optional=["breaker_external", "after_sweep"])

        _, setup = only(detect(definition, BREAKER_SCENARIO))

        assert setup.status is SetupStatus.VALID
        assert setup.conditions["breaker_external"] is False
        assert setup.conditions["after_sweep"] is False  # 上方流動性被取走但沒有收回
        assert setup.optional_met == ()

    def test_no_breaker_while_the_order_block_still_holds(self) -> None:
        setups_per_bar = detect(make_definition(self.MODEL), BREAKER_SCENARIO[:8])

        assert all(setups == [] for setups in setups_per_bar)
