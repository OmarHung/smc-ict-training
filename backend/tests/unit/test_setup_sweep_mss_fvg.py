"""Liquidity Sweep + MSS + FVG 模型：用手算過的合成走勢檢查。"""

import pytest

from app.core.trading import TradeDirection
from app.modules.setups.types import SetupStatus
from tests.fixtures.bars import bar_time, close_time
from tests.fixtures.setups import LONG_REVERSAL, detect, make_definition, mirror, only

pytestmark = pytest.mark.unit

MODEL = "sweep_mss_fvg"


class TestLongSetup:
    def test_setup_appears_when_the_fvg_third_candle_closes(self) -> None:
        index, setup = only(detect(make_definition(MODEL), LONG_REVERSAL))

        assert index == 8
        assert setup.detected_at == close_time(8)
        assert (setup.model, setup.direction) == (MODEL, TradeDirection.LONG)
        assert setup.status is SetupStatus.VALID

    def test_entry_zone_is_the_fvg_and_the_stop_is_the_sweep_extreme(self) -> None:
        _, setup = only(detect(make_definition(MODEL), LONG_REVERSAL))

        assert (setup.entry_low, setup.entry_high) == (107.4, 108.6)
        assert setup.entry_price == pytest.approx(108.0)  # FVG 的中點
        assert setup.stop_loss == 104.0  # 第 6 根掃低的最低價
        assert setup.take_profit == pytest.approx(116.0)  # 風險 4 的 2 倍
        assert setup.risk_reward == pytest.approx(2.0)

    def test_evidence_points_at_the_sweep_the_shift_and_the_gap(self) -> None:
        _, setup = only(detect(make_definition(MODEL), LONG_REVERSAL))
        evidence = setup.evidence

        assert evidence["sweep"]["price"] == 105.0
        assert evidence["sweep"]["swept_at"] == close_time(6).isoformat()
        assert evidence["mss"]["time"] == bar_time(7).isoformat()
        assert evidence["mss"]["level"] == 108.0
        assert evidence["fvg"]["time"] == bar_time(7).isoformat()
        assert evidence["fvg"]["created_at"] == close_time(8).isoformat()

    def test_every_part_of_the_pattern_was_known_at_detection(self) -> None:
        _, setup = only(detect(make_definition(MODEL), LONG_REVERSAL))
        evidence = setup.evidence
        known_at = [
            evidence["sweep"]["swept_at"],
            evidence["mss"]["confirmed_at"],
            evidence["fvg"]["created_at"],
        ]

        assert max(known_at) <= setup.detected_at.isoformat()

    def test_one_sweep_produces_one_setup_even_if_the_move_leaves_more_gaps(self) -> None:
        setups_per_bar = detect(make_definition(MODEL), LONG_REVERSAL)

        assert setups_per_bar[9] == []  # 第 9 根又留下一個 FVG，但那次 Sweep 已經用過了


class TestShortSetup:
    def test_mirrored_market_gives_the_mirrored_short_setup(self) -> None:
        index, setup = only(detect(make_definition(MODEL), mirror(LONG_REVERSAL)))

        assert (index, setup.direction) == (8, TradeDirection.SHORT)
        assert (setup.entry_low, setup.entry_high) == pytest.approx((111.4, 112.6))
        assert setup.entry_price == pytest.approx(112.0)
        assert setup.stop_loss == pytest.approx(116.0)
        assert setup.take_profit == pytest.approx(104.0)

    def test_definition_can_be_limited_to_one_direction(self) -> None:
        long_only = make_definition(MODEL, directions=["long"])

        assert all(setups == [] for setups in detect(long_only, mirror(LONG_REVERSAL)))


class TestIncompletePatterns:
    def test_no_setup_without_a_sweep(self) -> None:
        rows = list(LONG_REVERSAL)
        rows[6] = (107.2, 107.4, 105.2, 105.5)  # 沒有跌破 105

        assert all(setups == [] for setups in detect(make_definition(MODEL), rows))

    def test_no_setup_when_the_reversal_has_no_displacement(self) -> None:
        rows = list(LONG_REVERSAL)
        rows[7] = (105.5, 108.6, 105.3, 108.2)  # 收盤突破 108，但實體不夠大 → 只有 CHoCH
        rows[8] = (108.2, 111.0, 107.6, 110.5)

        assert all(setups == [] for setups in detect(make_definition(MODEL), rows))

    def test_sweep_older_than_the_pattern_window_does_not_count(self) -> None:
        too_short = make_definition(MODEL, params={"max_pattern_bars": 1})

        assert all(setups == [] for setups in detect(too_short, LONG_REVERSAL))

    def test_pattern_window_must_be_a_sensible_number_of_bars(self) -> None:
        with pytest.raises(ValueError, match="max_pattern_bars"):
            make_definition(MODEL, params={"max_pattern_bars": 0})


class TestModelConditions:
    def test_gap_left_by_a_displacement_candle_is_recorded(self) -> None:
        definition = make_definition(MODEL, optional=["fvg_with_displacement"])

        _, setup = only(detect(definition, LONG_REVERSAL))

        assert setup.conditions["fvg_with_displacement"] is True
        assert setup.optional_met == ("fvg_with_displacement",)

    def test_plain_swing_low_is_not_major_liquidity(self) -> None:
        definition = make_definition(MODEL, required=["swept_major_liquidity"])

        _, setup = only(detect(definition, LONG_REVERSAL))

        assert setup.status is SetupStatus.REJECTED
        assert setup.failed_required == ("swept_major_liquidity",)
