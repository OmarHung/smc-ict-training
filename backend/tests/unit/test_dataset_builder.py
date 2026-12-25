"""資料集的單一商品建置：偵測 Setup → 擷取特徵 → 判斷市場狀態 → 產生標籤。"""

from dataclasses import replace
from datetime import time, timedelta

import pytest

from app.core.timeframes import Timeframe
from app.modules.datasets.builder import BuildAborted, LabelSettings, build_symbol
from app.modules.datasets.regime import RegimeConfig, TrendRegime
from app.modules.labels.types import LabelOutcome, LabelResolution
from app.modules.setups.types import SetupStatus
from app.modules.smc.config import SessionConfig, SessionDefinition
from tests.fixtures.bars import BAR_START, close_time, ohlc_bars
from tests.fixtures.setups import LONG_REVERSAL, SMALL, Row, make_definition

pytestmark = pytest.mark.unit

M15, M5 = Timeframe.M15, Timeframe.M5
# 反轉情境之後：回到 FVG 成交（進場 108），再漲到停利 116
AFTERMATH: list[Row] = [
    (109.6, 109.8, 107.5, 108.2),  # 12：跌破 108 → 成交
    (108.2, 112.0, 108.0, 111.5),  # 13
    (111.5, 116.5, 111.0, 116.0),  # 14：碰到 116 → 停利
    (116.0, 116.4, 115.0, 115.5),
]
ROWS = [*LONG_REVERSAL, *AFTERMATH]
REGIME = RegimeConfig(
    timeframe=M15, trend_period=4, trend_threshold=0.5, volatility_period=2, volatility_baseline=6
)
START, END = BAR_START, BAR_START + timedelta(days=1)


def build(rows: list[Row] = ROWS, **changes: object):
    settings = {
        "definitions": [make_definition("sweep_mss_fvg")],
        "configs": {M15: SMALL},
        "regime": REGIME,
        "label": LabelSettings(max_holding_bars=10),
        "start": START,
        "end": END,
        **changes,
    }
    series = settings.pop("series", {M15: ohlc_bars(rows)})
    return build_symbol("TEST-USDT", series, **settings)  # type: ignore[arg-type]


def sweep_sample(result):
    (sample,) = [s for s in result.samples if s.setup.detected_at == close_time(8)]
    return sample


class TestSample:
    def test_valid_setup_becomes_a_sample_with_features_and_a_label(self) -> None:
        sample = sweep_sample(build())

        assert sample.setup.status is SetupStatus.VALID
        assert sample.features is not None
        assert sample.features["risk_reward"] == pytest.approx(2.0)
        assert sample.label is not None
        assert sample.label.outcome is LabelOutcome.TP_FIRST

    def test_label_follows_the_plan_after_detection(self) -> None:
        label = sweep_sample(build()).label

        assert label is not None
        assert label.entry_time == close_time(12)
        assert label.exit_time == close_time(14)
        assert label.bars_to_entry == 4  # 第 9、10、11 根沒有成交，第 12 根成交
        assert label.realized_r == pytest.approx(2.0)
        assert label.label_end_time == close_time(14)

    def test_costs_reduce_the_net_result(self) -> None:
        costly = LabelSettings(max_holding_bars=10, cost_per_side_pct=0.1)

        label = sweep_sample(build(label=costly)).label

        assert label is not None
        assert label.realized_r == pytest.approx(2.0)
        assert label.realized_r_net == pytest.approx(2.0 - (108.0 + 116.0) * 0.001 / 4.0)

    def test_regime_is_the_one_known_at_detection(self) -> None:
        sample = sweep_sample(build())

        # 第 4–8 根的收盤：107 → 107.2 → 105.5 → 109.2 → 110.5，淨 +3.5、路徑 0.2 + 1.7 + 3.7 + 1.3
        assert sample.regime.efficiency_ratio == pytest.approx(3.5 / 6.9)
        assert sample.regime.trend is TrendRegime.BULL

    def test_regime_ignores_bars_that_close_after_detection(self) -> None:
        with_future, without_future = build(), build(ROWS[:9])

        assert sweep_sample(with_future).regime == sweep_sample(without_future).regime

    def test_rejected_setup_is_kept_without_features_or_label(self) -> None:
        strict = make_definition("sweep_mss_fvg", required=["swept_major_liquidity"])

        sample = sweep_sample(build(definitions=[strict]))

        assert sample.setup.status is SetupStatus.REJECTED
        assert (sample.features, sample.label) == (None, None)

    def test_sessions_active_at_detection_are_recorded(self) -> None:
        assert sweep_sample(build()).sessions == ()  # 這份設定沒有任何時段


class TestTargetAlreadyPassed:
    """停利放在 0.3R：Setup 成立時價格已經在停利之上。"""

    def test_setup_whose_target_is_already_behind_price_is_still_tradable(self) -> None:
        near_target = {"mode": "risk_multiple", "risk_multiple": 0.3}
        definition = make_definition("sweep_mss_fvg", min_risk_reward=0.1, take_profit=near_target)

        sample = sweep_sample(build(definitions=[definition]))

        assert sample.setup.take_profit < sample.setup.reference_price
        assert sample.label is not None
        # 等價格回到進場價 108 成交（第 12 根），再回到停利
        assert sample.label.outcome is LabelOutcome.TP_FIRST
        assert sample.label.entry_time == close_time(12)


class TestEntryDeadline:
    def test_setup_that_expires_before_price_returns_is_cancelled(self) -> None:
        short_lived = make_definition("sweep_mss_fvg", max_age_bars=3)  # 第 9–11 根

        label = sweep_sample(build(definitions=[short_lived])).label

        assert label is not None
        assert label.outcome is LabelOutcome.CANCELLED
        assert label.label_end_time == close_time(11)

    def test_bar_that_closes_after_the_deadline_is_not_part_of_the_wait(self) -> None:
        # 時間窗在 03:10 結束，不在 15 分鐘 K 線的格線上：03:00–03:15 那一根（第 12 根）跨過期限，
        # 它裡面的成交可能發生在期限之後，不可以算（第 12 根跌破進場價 108）
        odd_window = SessionDefinition("odd_window", "UTC", time(1, 0), time(3, 10), "macro")
        config = replace(SMALL, session=SessionConfig(sessions=(odd_window,), opens=()))
        definition = make_definition("silver_bullet", params={"windows": ["odd_window"]})

        result = build(definitions=[definition], configs={M15: config})
        (sample,) = [s for s in result.samples if s.setup.status is SetupStatus.VALID]

        assert sample.setup.expires_at == BAR_START + timedelta(hours=3, minutes=10)
        assert sample.label is not None
        assert sample.label.outcome is LabelOutcome.CANCELLED
        assert sample.label.resolution == LabelResolution.NOT_FILLED
        assert sample.label.label_end_time == close_time(11)

    def test_deadline_inside_the_first_bar_leaves_nothing_to_wait_for(self) -> None:
        # 時間窗在成立之後 5 分鐘（02:20）就結束：沒有任何一根 K 線在期限之前收盤
        odd_window = SessionDefinition("odd_window", "UTC", time(1, 0), time(2, 20), "macro")
        config = replace(SMALL, session=SessionConfig(sessions=(odd_window,), opens=()))
        definition = make_definition("silver_bullet", params={"windows": ["odd_window"]})

        result = build(definitions=[definition], configs={M15: config})
        (sample,) = [s for s in result.samples if s.setup.status is SetupStatus.VALID]

        assert sample.label is not None
        assert sample.label.outcome is LabelOutcome.CANCELLED
        assert sample.label.label_end_time == BAR_START + timedelta(hours=2, minutes=20)

    def test_invalidated_setup_cannot_be_filled_afterwards(self) -> None:
        rows = [
            *LONG_REVERSAL,
            (109.6, 109.7, 108.4, 108.5),  # 12：Swing Low 108.4 之後會被跌破
            (108.5, 109.4, 108.3, 109.2),  # 13
            (109.2, 109.3, 101.0, 101.5),  # 14：向下的 Displacement，跌破結構 → 反方向的 MSS
            (101.5, 102.0, 100.0, 100.5),
        ]

        sample = sweep_sample(build(rows))

        assert sample.setup.invalidated_at is not None
        assert sample.setup.invalidation_reason == "opposite_mss"
        assert sample.label is not None
        assert sample.label.label_end_time is not None
        assert sample.label.label_end_time <= sample.setup.invalidated_at


class TestRange:
    def test_only_setups_detected_inside_the_range_are_kept(self) -> None:
        before = build(start=close_time(9), end=END)
        after = build(start=START, end=close_time(8))

        assert all(s.setup.detected_at != close_time(8) for s in before.samples)
        assert all(s.setup.detected_at != close_time(8) for s in after.samples)

    def test_range_end_is_exclusive_and_start_is_inclusive(self) -> None:
        result = build(start=close_time(8), end=close_time(8) + timedelta(seconds=1))

        assert [s.setup.detected_at for s in result.samples] == [close_time(8)]

    def test_label_may_use_bars_after_the_range_end(self) -> None:
        result = build(start=START, end=close_time(9))

        assert sweep_sample(result).label.outcome is LabelOutcome.TP_FIRST  # type: ignore[union-attr]

    def test_label_is_incomplete_when_the_data_ends_too_early(self) -> None:
        label = sweep_sample(build(ROWS[:11])).label

        assert label is not None
        assert label.outcome is LabelOutcome.INCOMPLETE


class TestLowerTimeframe:
    # 第 12 根（03:00–03:15）同時碰到進場 108、停損 104 與停利 116：15 分鐘看不出先後
    BOTH = (*LONG_REVERSAL, (109.6, 116.5, 103.5, 109.0), (109.0, 109.5, 108.5, 109.2))

    def lower_bars(self, rows: list[Row]):
        start = BAR_START + 12 * M15.delta
        return ohlc_bars(rows, timeframe=M5, start=start)

    def test_without_lower_timeframe_data_the_ambiguous_bar_is_a_stop(self) -> None:
        label = sweep_sample(build(list(self.BOTH))).label

        assert label is not None
        assert label.outcome is LabelOutcome.SL_FIRST
        assert label.resolution == "conservative_same_bar"

    def test_lower_timeframe_data_settles_the_order_inside_the_bar(self) -> None:
        inside = [
            (109.6, 109.8, 107.9, 108.5),  # 先成交
            (108.5, 116.5, 108.2, 116.2),  # 再到停利
            (116.2, 116.4, 103.5, 109.0),  # 之後才跌到停損
        ]
        series = {M15: ohlc_bars(self.BOTH), M5: self.lower_bars(inside)}
        label_settings = LabelSettings(max_holding_bars=10, lower_timeframes={M15: M5})

        label = sweep_sample(build(series=series, label=label_settings)).label

        assert label is not None
        assert label.outcome is LabelOutcome.TP_FIRST
        assert label.resolution == "lower_timeframe"
        assert label.exit_time == BAR_START + 12 * M15.delta + 2 * M5.delta

    def test_lower_timeframe_bars_are_never_fed_to_the_rule_engine(self) -> None:
        series = {M15: ohlc_bars(ROWS), M5: self.lower_bars([(109.6, 109.8, 107.9, 108.5)])}
        label_settings = LabelSettings(max_holding_bars=10, lower_timeframes={M15: M5})

        result = build(series=series, label=label_settings)

        assert set(result.bars_processed) == {M15}


class TestInputs:
    def test_missing_timeframe_is_reported(self) -> None:
        definition = make_definition("sweep_mss_fvg", bias_timeframes=["1H"])

        with pytest.raises(ValueError, match="1H"):
            build(definitions=[definition])

    def test_range_must_not_be_empty(self) -> None:
        with pytest.raises(ValueError, match="end"):
            build(start=END, end=START)

    def test_long_builds_can_be_stopped_between_bars(self) -> None:
        def stop() -> None:
            raise BuildAborted("超過時間上限")

        with pytest.raises(BuildAborted):
            build(tick=stop)

    def test_long_builds_can_be_stopped_while_labelling(self) -> None:
        calls: list[int] = []

        def stop_after_detection() -> None:
            calls.append(len(calls))
            if len(calls) > 1:  # 第一次在逐根處理 K 線時（這段走勢不到一批），之後的在產生標籤時
                raise BuildAborted("超過時間上限")

        with pytest.raises(BuildAborted):
            build(tick=stop_after_detection)

    def test_bars_processed_are_counted_per_timeframe(self) -> None:
        assert build().bars_processed == {M15: len(ROWS)}

    def test_label_settings_are_validated(self) -> None:
        with pytest.raises(ValueError, match="max_holding_bars"):
            LabelSettings(max_holding_bars=0)
        with pytest.raises(ValueError, match="小於"):
            LabelSettings(lower_timeframes={M5: M15})
