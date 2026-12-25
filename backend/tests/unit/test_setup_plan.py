"""每個模型共用的規則：進場、停損、停利，以及必要 / 加分 / 排除條件的判斷。"""

import json
from dataclasses import replace
from datetime import UTC, datetime, timedelta

import pytest

from app.core.timeframes import Timeframe
from app.modules.setups.types import SetupStatus
from app.modules.smc.config import DisplacementConfig, PremiumDiscountConfig
from tests.fixtures.bars import close_time
from tests.fixtures.setups import (
    LONG_REVERSAL,
    SMALL,
    WITH_SESSIONS,
    Row,
    detect,
    make_definition,
    mirror,
    only,
)

pytestmark = pytest.mark.unit

SWEEP = "sweep_mss_fvg"
# 在情境前面加三根：留下一個沒被碰過的 Swing High 114（上方流動性）
WITH_HIGH_ABOVE: list[Row] = [
    (112.0, 113.0, 111.5, 112.5),
    (112.5, 114.0, 112.0, 113.0),
    (113.0, 113.5, 110.0, 110.2),
    *LONG_REVERSAL,
]
INTERNAL_RANGE = replace(SMALL, premium_discount=PremiumDiscountConfig(scope="internal"))
ATR_AT_DETECTION = 10 / 3  # 第 6、7、8 根的真實波幅 3.4、4.2、2.4 的平均


def setup_for(model: str = SWEEP, rows: list[Row] = LONG_REVERSAL, **changes: object):
    return only(detect(make_definition(model, **changes), rows))[1]


class TestEntry:
    @pytest.mark.parametrize(("level", "price"), [(0.0, 108.6), (0.5, 108.0), (1.0, 107.4)])
    def test_long_entry_is_measured_from_the_top_of_the_zone(
        self, level: float, price: float
    ) -> None:
        assert setup_for(entry={"level": level}).entry_price == pytest.approx(price)

    @pytest.mark.parametrize(("level", "price"), [(0.0, 111.4), (0.5, 112.0), (1.0, 112.6)])
    def test_short_entry_is_measured_from_the_bottom_of_the_zone(
        self, level: float, price: float
    ) -> None:
        setup = setup_for(rows=mirror(LONG_REVERSAL), entry={"level": level})

        assert setup.entry_price == pytest.approx(price)


class TestReferencePrice:
    def test_setup_records_the_close_of_the_bar_that_completed_it(self) -> None:
        setup = setup_for()

        assert setup.reference_price == LONG_REVERSAL[8][3]
        assert setup.to_dict()["reference_price"] == setup.reference_price
        assert "close" not in setup.evidence  # 只記在一個地方


class TestStopLoss:
    def test_buffer_is_a_multiple_of_the_atr_known_at_detection(self) -> None:
        setup = setup_for(stop_loss={"buffer_atr": 0.3})

        assert setup.evidence["atr"] == pytest.approx(ATR_AT_DETECTION)
        assert setup.stop_loss == pytest.approx(104.0 - 0.3 * ATR_AT_DETECTION)
        assert setup.take_profit == pytest.approx(108.0 + 2 * (108.0 - setup.stop_loss))

    def test_buffer_can_be_a_percentage_of_the_structural_level(self) -> None:
        setup = setup_for(stop_loss={"buffer_atr": 0.0, "buffer_pct": 1.0})

        assert setup.stop_loss == pytest.approx(104.0 * 0.99)

    def test_short_stop_buffer_goes_above_the_structural_level(self) -> None:
        setup = setup_for(rows=mirror(LONG_REVERSAL), stop_loss={"buffer_atr": 0.3})

        assert setup.stop_loss == pytest.approx(116.0 + 0.3 * ATR_AT_DETECTION)

    def test_no_setup_while_the_atr_needed_by_the_rules_is_unknown(self) -> None:
        slow_atr = replace(INTERNAL_RANGE, displacement=DisplacementConfig(atr_period=50))
        with_buffer = make_definition("ote_entry", stop_loss={"buffer_atr": 0.1})
        without_buffer = make_definition("ote_entry")

        assert not any(detect(with_buffer, LONG_REVERSAL, config=slow_atr))
        assert any(detect(without_buffer, LONG_REVERSAL, config=slow_atr))


class TestTakeProfit:
    def test_risk_multiple(self) -> None:
        setup = setup_for(take_profit={"risk_multiple": 3.0})

        assert setup.take_profit == pytest.approx(108.0 + 3 * 4.0)
        assert setup.risk_reward == pytest.approx(3.0)
        assert setup.evidence["target_source"] == "risk_multiple"

    def test_liquidity_target_is_the_nearest_untouched_level_beyond_the_entry(self) -> None:
        setup = setup_for(rows=WITH_HIGH_ABOVE, take_profit={"mode": "liquidity"})

        assert setup.take_profit == 114.0
        assert setup.risk_reward == pytest.approx(1.5)
        assert setup.evidence["target_source"] == "liquidity"

    def test_falls_back_to_the_risk_multiple_when_there_is_no_level(self) -> None:
        setup = setup_for(take_profit={"mode": "liquidity"})

        assert setup.take_profit == pytest.approx(116.0)
        assert setup.evidence["target_source"] == "liquidity_unavailable"

    @pytest.mark.parametrize("scale", [0.7371, 3.3, 13.37, 437.123])
    @pytest.mark.parametrize("rows", [LONG_REVERSAL, mirror(LONG_REVERSAL)], ids=["long", "short"])
    def test_fixed_multiple_is_the_risk_reward_whatever_the_price_scale(
        self, rows: list[Row], scale: float
    ) -> None:
        # 停利價是算出來的（進場價 ± 風險 × 倍數），再反推回去會有浮點誤差
        # （例如 1.4999999999999978）；門檻與倍數相同時，這個誤差不可以讓合格的 Setup 被拒絕
        scaled = [(o * scale, h * scale, low * scale, c * scale) for o, h, low, c in rows]

        setup = setup_for(
            rows=scaled,
            take_profit={"risk_multiple": 1.5},
            min_risk_reward=1.5,
            required=["risk_reward_ok"],
        )

        assert setup.risk_reward == 1.5
        assert setup.status is SetupStatus.VALID

    def test_fallback_to_the_risk_multiple_reports_that_multiple(self) -> None:
        setup = setup_for(take_profit={"mode": "liquidity", "risk_multiple": 1.5})

        assert setup.evidence["target_source"] == "liquidity_unavailable"
        assert setup.risk_reward == 1.5

    def test_no_setup_when_the_target_would_not_be_a_positive_price(self) -> None:
        # 空單：進場 112、停損 116，風險 4；100 倍的目標是 -288，不是一個可以成交的價格
        definition = make_definition(SWEEP, take_profit={"risk_multiple": 100.0})

        assert not any(detect(definition, mirror(LONG_REVERSAL)))
        assert any(detect(make_definition(SWEEP), mirror(LONG_REVERSAL)))


class TestConditionRoles:
    def test_failed_required_condition_rejects_the_setup(self) -> None:
        setup = setup_for(
            rows=WITH_HIGH_ABOVE,
            take_profit={"mode": "liquidity"},
            required=["risk_reward_ok"],
            min_risk_reward=2.0,
        )

        assert setup.status is SetupStatus.REJECTED
        assert setup.failed_required == ("risk_reward_ok",)

    def test_optional_conditions_never_change_the_status(self) -> None:
        setup = setup_for(optional=["swept_major_liquidity", "fvg_with_displacement"])

        assert setup.status is SetupStatus.VALID
        assert setup.optional_met == ("fvg_with_displacement",)  # 另一個不成立，照樣有效

    def test_exclusion_wins_even_when_every_required_condition_holds(self) -> None:
        setup = setup_for(
            required=["risk_reward_ok"], exclusions=["stop_too_wide"], max_risk_atr=1.0
        )

        assert setup.status is SetupStatus.EXCLUDED
        assert (setup.failed_required, setup.hit_exclusions) == ((), ("stop_too_wide",))

    def test_excluded_setup_still_reports_its_failed_required_conditions(self) -> None:
        setup = setup_for(
            required=["swept_major_liquidity"], exclusions=["stop_too_wide"], max_risk_atr=1.0
        )

        assert setup.status is SetupStatus.EXCLUDED
        assert setup.failed_required == ("swept_major_liquidity",)

    def test_every_evaluated_condition_is_recorded_with_its_result(self) -> None:
        setup = setup_for()

        assert setup.conditions == {
            "risk_reward_ok": True,
            "favourable_price_zone": False,  # 這份設定沒有 Dealing Range
            "entry_already_passed": False,
            "fvg_with_displacement": True,
            "swept_major_liquidity": False,
        }


class TestRiskSizeConditions:
    # 風險 4，ATR 約 3.33
    @pytest.mark.parametrize(("limit", "expected"), [(1.0, True), (1.3, False), (2.0, False)])
    def test_stop_too_wide(self, limit: float, expected: bool) -> None:
        setup = setup_for(optional=["stop_too_wide"], max_risk_atr=limit)

        assert setup.conditions["stop_too_wide"] is expected

    @pytest.mark.parametrize(("limit", "expected"), [(2.0, True), (1.1, False), (0.5, False)])
    def test_stop_too_tight(self, limit: float, expected: bool) -> None:
        setup = setup_for(optional=["stop_too_tight"], min_risk_atr=limit)

        assert setup.conditions["stop_too_tight"] is expected


class TestPriceZone:
    def test_long_entry_in_the_discount_half_is_favourable(self) -> None:
        # 第 7 根收盤時的 Dealing Range 是 104–108（中點 106）
        low_entry = make_definition("order_block_retest", entry={"level": 0.9})
        high_entry = make_definition("order_block_retest", entry={"level": 0.0})

        (low,) = detect(low_entry, LONG_REVERSAL, config=INTERNAL_RANGE)[7]
        (high,) = detect(high_entry, LONG_REVERSAL, config=INTERNAL_RANGE)[7]

        assert low.entry_price == pytest.approx(104.34)
        assert low.conditions["favourable_price_zone"] is True
        assert (high.entry_price, high.conditions["favourable_price_zone"]) == (107.4, False)

    def test_short_entry_in_the_premium_half_is_favourable(self) -> None:
        high_entry = make_definition("order_block_retest", entry={"level": 0.9})

        (setup,) = detect(high_entry, mirror(LONG_REVERSAL), config=INTERNAL_RANGE)[7]

        assert setup.entry_price == pytest.approx(115.66)
        assert setup.conditions["favourable_price_zone"] is True

    def test_entry_on_top_of_the_stop_is_not_a_trade_plan(self) -> None:
        # 進場價在區域遠端、停損也在遠端而且沒有緩衝：風險為零，不產生 Setup
        at_the_stop = make_definition("order_block_retest", entry={"level": 1.0})

        assert not any(detect(at_the_stop, LONG_REVERSAL, config=INTERNAL_RANGE))


class TestSession:
    # 5 分鐘 K 線：Setup 在 15:15 UTC = 紐約 10:15 成立
    START = datetime(2026, 3, 2, 14, 30, tzinfo=UTC)

    def status_with(self, sessions: list[str]) -> SetupStatus:
        definition = make_definition(
            SWEEP, timeframe="5m", sessions=sessions, required=["in_session"]
        )
        setups = detect(
            definition,
            LONG_REVERSAL,
            config=WITH_SESSIONS,
            timeframe=Timeframe.M5,
            start=self.START,
        )
        return only(setups)[1].status

    def test_condition_holds_when_a_listed_session_is_running_at_detection(self) -> None:
        assert self.status_with(["london", "new_york_am"]) is SetupStatus.VALID

    def test_condition_fails_outside_the_listed_sessions(self) -> None:
        assert self.status_with(["london", "new_york_killzone"]) is SetupStatus.REJECTED


class TestLifetimeAndIdentity:
    def test_setup_expires_after_the_configured_number_of_bars(self) -> None:
        setup = setup_for(max_age_bars=6)

        assert setup.expires_at == close_time(8) + 6 * timedelta(minutes=15)
        assert setup.entry_deadline == setup.expires_at

    def test_same_input_gives_the_same_setup_id(self) -> None:
        assert setup_for().setup_id == setup_for().setup_id

    def test_setup_id_depends_on_the_definition_version_and_direction(self) -> None:
        base = setup_for()

        assert setup_for(version="1.0.1").setup_id != base.setup_id
        assert setup_for(rows=mirror(LONG_REVERSAL)).setup_id != base.setup_id

    def test_standard_output_can_be_serialised_as_json(self) -> None:
        payload = json.loads(json.dumps(setup_for().to_dict()))

        assert payload["setup_type"] == SWEEP
        assert payload["direction"] == "long"
        assert payload["status"] == "valid"
        assert payload["entry_zone"] == {"low": 107.4, "high": 108.6}
        assert payload["stop_loss"] == 104.0
        assert payload["conditions"]["risk_reward_ok"] is True
        assert payload["invalidated_at"] is None
