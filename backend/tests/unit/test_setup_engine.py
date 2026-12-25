"""Setup 引擎：多時間框架的 HTF Bias、失效規則，以及定義之間互不干擾。"""

from datetime import timedelta

import pytest

from app.core.timeframes import Timeframe
from app.core.trading import TradeDirection
from app.modules.setups.engine import SetupEngine, required_timeframes
from app.modules.setups.types import SetupStatus
from app.modules.smc.config import SmcConfig, SwingConfig
from app.modules.smc.multi_timeframe import merge_bars
from tests.fixtures.bars import BAR_START, close_time, ohlc_bars
from tests.fixtures.setups import (
    LONG_REVERSAL,
    SMALL,
    Row,
    make_definition,
    mirror,
    run_steps,
)
from tests.unit.test_setup_zone_retests import BREAKER_SCENARIO

pytestmark = pytest.mark.unit

M15, H1 = Timeframe.M15, Timeframe.H1
# 1H 用外部結構（1/1）：Swing High 103 在第 2 根確認，第 3 根收盤突破 → 外部趨勢向上
HTF_CONFIG = SmcConfig(
    swing=SwingConfig(internal_left=1, internal_right=1, external_left=1, external_right=1),
    displacement=SMALL.displacement,
    liquidity=SMALL.liquidity,
    session=SMALL.session,
)
HTF_UP: list[Row] = [
    (100.0, 101.0, 99.0, 100.5),
    (100.5, 103.0, 100.0, 102.0),
    (102.0, 102.5, 100.5, 101.0),
    (101.0, 105.0, 100.8, 104.5),
]
CONFIGS = {M15: SMALL, H1: HTF_CONFIG}


def setups_with_bias(htf_rows: list[Row], *, hours_before: int, **changes: object) -> list:
    """15m 的反轉情境（Setup 在 02:15 成立）加上一段 1H K 線；回傳成立的 Setup。"""
    definition = make_definition("sweep_mss_fvg", bias_timeframes=["1H"], **changes)
    htf_start = BAR_START - timedelta(hours=hours_before)
    series = {
        M15: ohlc_bars(LONG_REVERSAL),
        H1: ohlc_bars(htf_rows, timeframe=H1, start=htf_start),
    }
    steps = run_steps(definition, series, configs=CONFIGS)
    return [setup for step in steps for setup in step.setups]


class TestHigherTimeframeBias:
    def test_bias_aligned_when_the_higher_timeframe_trend_is_already_confirmed(self) -> None:
        # 1H 的突破在 00:00 收盤確認，早於 02:15
        (setup,) = setups_with_bias(HTF_UP, hours_before=4, required=["htf_bias_aligned"])

        assert setup.htf_bias == "bullish"
        assert setup.status is SetupStatus.VALID

    def test_higher_timeframe_candle_still_open_at_detection_is_not_used(self) -> None:
        # 同一段 1H K 線晚 3 小時：完成突破的那根 02:00 開盤、03:00 才收盤
        (setup,) = setups_with_bias(HTF_UP, hours_before=1, required=["htf_bias_aligned"])

        assert setup.htf_bias is None
        assert setup.status is SetupStatus.REJECTED
        assert setup.failed_required == ("htf_bias_aligned",)

    def test_opposite_bias_can_exclude_the_setup(self) -> None:
        (setup,) = setups_with_bias(
            mirror(HTF_UP, pivot=205.0), hours_before=4, exclusions=["htf_bias_opposed"]
        )

        assert setup.htf_bias == "bearish"
        assert setup.status is SetupStatus.EXCLUDED

    def test_unknown_bias_is_neither_aligned_nor_opposed(self) -> None:
        (setup,) = setups_with_bias(
            HTF_UP, hours_before=1, optional=["htf_bias_aligned", "htf_bias_opposed"]
        )

        assert setup.conditions["htf_bias_aligned"] is False
        assert setup.conditions["htf_bias_opposed"] is False


class TestInvalidation:
    """BREAKER_SCENARIO：第 4 根成立多方 Order Block Setup，第 8 根出現向下的 MSS。"""

    def steps(self, **changes: object) -> list:
        definition = make_definition("order_block_retest", directions=["long"], **changes)
        return run_steps(definition, {M15: ohlc_bars(BREAKER_SCENARIO)}, configs={M15: SMALL})

    def test_opposite_shift_invalidates_a_waiting_setup(self) -> None:
        steps = self.steps()
        (setup,) = steps[4].setups
        (invalidation,) = steps[8].invalidations

        assert invalidation.setup_id == setup.setup_id
        assert invalidation.at == close_time(8)
        assert invalidation.reason == "opposite_mss"

    def test_rule_can_be_turned_off(self) -> None:
        steps = self.steps(invalidation={"opposite_break": "none"})

        assert all(step.invalidations == () for step in steps)

    def test_expired_setup_is_no_longer_watched(self) -> None:
        steps = self.steps(max_age_bars=3)  # 第 7 根收盤時到期

        assert all(step.invalidations == () for step in steps)

    def test_setup_that_was_never_valid_is_not_watched(self) -> None:
        steps = self.steps(required=["ob_external"])

        assert steps[4].setups[0].status is SetupStatus.REJECTED
        assert all(step.invalidations == () for step in steps)

    def test_choch_rule_also_reacts_to_a_shift(self) -> None:
        steps = self.steps(invalidation={"opposite_break": "choch"})

        assert [item.reason for item in steps[8].invalidations] == ["opposite_choch"]


class TestDefinitions:
    def test_definitions_are_evaluated_independently(self) -> None:
        definitions = [make_definition("sweep_mss_fvg"), make_definition("order_block_retest")]

        steps = run_steps(definitions, {M15: ohlc_bars(LONG_REVERSAL)}, configs={M15: SMALL})
        found = {index: [s.model for s in step.setups] for index, step in enumerate(steps)}

        assert {index: models for index, models in found.items() if models} == {
            7: ["order_block_retest"],
            8: ["sweep_mss_fvg"],
        }

    def test_definition_only_looks_at_its_own_timeframe(self) -> None:
        hourly = make_definition("order_block_retest", timeframe="1H")
        series = {M15: ohlc_bars(LONG_REVERSAL), H1: ohlc_bars(HTF_UP, timeframe=H1)}

        engine = SetupEngine("TEST-USDT", [hourly, make_definition("sweep_mss_fvg")])
        steps = [engine.on_bar(timeframe, bar) for timeframe, bar in merge_bars(series)]

        assert all(setup.timeframe is step.timeframe for step in steps for setup in step.setups)

    def test_run_yields_only_the_steps_where_something_happened(self) -> None:
        engine = SetupEngine("TEST-USDT", [make_definition("sweep_mss_fvg")], configs={M15: SMALL})

        steps = list(engine.run({M15: ohlc_bars(LONG_REVERSAL)}))

        assert [step.bar.close_time for step in steps] == [close_time(8)]
        assert steps[0].setups[0].direction is TradeDirection.LONG

    def test_required_timeframes_cover_detection_and_bias(self) -> None:
        definitions = [
            make_definition("sweep_mss_fvg", bias_timeframes=["4H", "1H"]),
            make_definition("order_block_retest", timeframe="1H"),
        ]

        assert required_timeframes(definitions) == (M15, H1, Timeframe.H4)

    def test_at_least_one_definition_is_required(self) -> None:
        with pytest.raises(ValueError, match="至少需要一份"):
            SetupEngine("TEST-USDT", [])

    def test_definition_names_must_be_unique(self) -> None:
        twice = [make_definition("sweep_mss_fvg"), make_definition("sweep_mss_fvg")]

        with pytest.raises(ValueError, match="不可重複"):
            SetupEngine("TEST-USDT", twice)

    @pytest.mark.parametrize(
        "changes",
        [
            {"sessions": ["london"], "optional": ["in_session"]},
            {"model": "silver_bullet"},
            {"model": "judas_swing"},
        ],
    )
    def test_session_names_must_exist_in_the_rule_configuration(
        self, changes: dict[str, object]
    ) -> None:
        model = str(changes.pop("model", "sweep_mss_fvg"))
        definition = make_definition(model, **changes)

        with pytest.raises(ValueError, match="沒有的時段"):
            SetupEngine("TEST-USDT", [definition], configs={M15: SMALL})  # SMALL 沒有任何時段
