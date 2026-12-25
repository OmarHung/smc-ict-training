"""OTE Entry 模型。"""

from dataclasses import replace

import pytest

from app.core.trading import TradeDirection
from app.modules.setups.types import SetupStatus
from app.modules.smc.config import PremiumDiscountConfig
from tests.fixtures.bars import bar_time, close_time
from tests.fixtures.setups import LONG_REVERSAL, SMALL, detect, make_definition, mirror

pytestmark = pytest.mark.unit

MODEL = "ote_entry"
# Dealing Range 取內部結構的 Swing（測試用的小型設定沒有外部 Swing）
INTERNAL_RANGE = replace(SMALL, premium_discount=PremiumDiscountConfig(scope="internal"))
RANGE_SIZE = 111.2 - 104.0


def detect_at(index: int, rows: list, **changes: object) -> list:
    return detect(make_definition(MODEL, **changes), rows, config=INTERNAL_RANGE)[index]


class TestLongSetup:
    def test_setup_appears_when_the_swing_that_ends_the_leg_is_confirmed(self) -> None:
        (setup,) = detect_at(10, LONG_REVERSAL)

        assert setup.detected_at == close_time(10)
        assert setup.direction is TradeDirection.LONG  # 低點 104 在前、高點 111.2 在後

    def test_entry_zone_is_the_62_to_79_percent_retracement(self) -> None:
        (setup,) = detect_at(10, LONG_REVERSAL)

        assert setup.entry_high == pytest.approx(111.2 - 0.62 * RANGE_SIZE)
        assert setup.entry_low == pytest.approx(111.2 - 0.79 * RANGE_SIZE)
        assert setup.entry_price == pytest.approx(111.2 - 0.705 * RANGE_SIZE)
        assert setup.stop_loss == 104.0  # 走勢的起點

    def test_structure_target_is_the_end_of_the_leg(self) -> None:
        (setup,) = detect_at(10, LONG_REVERSAL, take_profit={"mode": "structure"})

        assert setup.take_profit == 111.2
        assert setup.risk_reward == pytest.approx(0.705 / 0.295)
        assert setup.evidence["target_source"] == "structure"

    def test_structure_target_can_be_extended_beyond_the_leg(self) -> None:
        (setup,) = detect_at(
            10,
            LONG_REVERSAL,
            take_profit={"mode": "structure"},
            params={"target_extension": 0.5},
        )

        assert setup.take_profit == pytest.approx(111.2 + 0.5 * RANGE_SIZE)

    def test_leg_conditions_look_only_inside_the_leg(self) -> None:
        (setup,) = detect_at(10, LONG_REVERSAL)

        assert setup.conditions["leg_with_displacement"] is True  # 第 7 根
        assert setup.conditions["leg_broke_structure"] is True  # 第 7 根的 CHoCH
        assert setup.evidence["dealing_range"]["low_time"] == bar_time(6).isoformat()
        assert setup.evidence["dealing_range"]["high_time"] == bar_time(9).isoformat()

    def test_small_leg_without_a_displacement_fails_that_condition(self) -> None:
        required = {"required": ["leg_with_displacement"]}

        # 第 3 根確認的區間 107.5–110：這段走勢裡沒有 Displacement
        (setup,) = detect_at(3, LONG_REVERSAL, **required)

        assert setup.status is SetupStatus.REJECTED
        assert setup.failed_required == ("leg_with_displacement",)


class TestShortSetup:
    def test_mirrored_leg_gives_a_short_into_the_premium_side(self) -> None:
        (setup,) = detect_at(10, mirror(LONG_REVERSAL), take_profit={"mode": "structure"})

        assert setup.direction is TradeDirection.SHORT
        assert setup.entry_price == pytest.approx(108.8 + 0.705 * RANGE_SIZE)
        assert setup.stop_loss == pytest.approx(116.0)
        assert setup.take_profit == pytest.approx(108.8)


class TestEntryAlreadyPassed:
    def test_price_already_inside_the_zone_can_be_excluded(self) -> None:
        rows = list(LONG_REVERSAL)
        rows[10] = (110.0, 110.4, 105.8, 106.0)  # 確認高點的同時，收盤已經跌到進場價之下

        (setup,) = detect_at(10, rows, exclusions=["entry_already_passed"])

        assert setup.status is SetupStatus.EXCLUDED
        assert setup.hit_exclusions == ("entry_already_passed",)

    def test_extension_must_not_be_negative(self) -> None:
        with pytest.raises(ValueError, match="target_extension"):
            make_definition(MODEL, params={"target_extension": -0.1})
