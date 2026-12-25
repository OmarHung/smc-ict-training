"""特徵擷取：用手算過的合成走勢檢查每一類特徵，並確認做多與做空的正規化是對稱的。"""

import math
from collections.abc import Sequence
from datetime import UTC, datetime, timedelta

import pytest

from app.core.timeframes import Timeframe
from app.modules.features import price_action
from app.modules.features.extractor import FEATURE_VERSION, FeatureExtractor, Features
from app.modules.setups.definition import SetupDefinition
from app.modules.setups.engine import SetupEngine
from app.modules.smc.config import SmcConfig
from app.modules.smc.multi_timeframe import merge_bars
from app.modules.smc.types import Bar
from tests.fixtures.bars import BAR_START, close_time, make_bar, ohlc_bars
from tests.fixtures.setups import (
    LONG_REVERSAL,
    SMALL,
    WITH_SESSIONS,
    Row,
    make_definition,
    mirror,
)

pytestmark = pytest.mark.unit

M15 = Timeframe.M15
ATR = 10 / 3  # Setup 成立時（第 8 根收盤）的 ATR
CLOSE = 110.5


def extract_all(
    definition: SetupDefinition,
    series: dict[Timeframe, Sequence[Bar]],
    configs: dict[Timeframe, SmcConfig],
    funding: Sequence[tuple[datetime, float]] = (),
) -> list[Features]:
    engine = SetupEngine("TEST-USDT", [definition], configs=configs)
    extractor = FeatureExtractor([definition.timeframe], funding)
    found: list[Features] = []
    for timeframe, bar in merge_bars(series):
        step = engine.on_bar(timeframe, bar)
        extractor.observe(step, engine.market)
        found.extend(extractor.extract(setup, engine.market) for setup in step.setups)
    return found


def features_of(
    rows: list[Row] = LONG_REVERSAL, config: SmcConfig = SMALL, **changes: object
) -> Features:
    definition = make_definition("sweep_mss_fvg", **changes)
    (features,) = extract_all(definition, {M15: ohlc_bars(rows)}, {M15: config})
    return features


@pytest.fixture(scope="module")
def long_features() -> Features:
    return features_of()


class TestSetupFeatures:
    def test_plan_is_described_in_units_of_atr(self, long_features: Features) -> None:
        assert long_features["is_long"] == 1.0
        assert long_features["risk_atr"] == pytest.approx(4.0 / ATR)
        assert long_features["risk_pct"] == pytest.approx(4.0 / 108.0 * 100)
        assert long_features["risk_reward"] == pytest.approx(2.0)
        assert long_features["entry_distance_atr"] == pytest.approx((CLOSE - 108.0) / ATR)
        assert long_features["entry_zone_size_atr"] == pytest.approx(1.2 / ATR)

    def test_every_condition_becomes_a_flag(self, long_features: Features) -> None:
        assert long_features["cond_risk_reward_ok"] == 1.0
        assert long_features["cond_fvg_with_displacement"] == 1.0
        assert long_features["cond_swept_major_liquidity"] == 0.0
        assert long_features["optional_met_count"] == 0.0


class TestPriceFeatures:
    def test_returns_use_closed_candles_only(self, long_features: Features) -> None:
        assert long_features["ret_1"] == pytest.approx(CLOSE / 109.2 - 1)
        assert long_features["ret_5"] == pytest.approx(CLOSE / 106.5 - 1)
        assert long_features["log_ret_1"] == pytest.approx(math.log(CLOSE / 109.2))

    def test_lookbacks_longer_than_the_history_are_missing_not_guessed(
        self, long_features: Features
    ) -> None:
        assert long_features["ret_20"] is None
        assert long_features["rsi_14"] is None
        assert long_features["volatility_20"] is None
        assert long_features["volume_ratio_20"] is None

    def test_shape_of_the_detection_candle(self, long_features: Features) -> None:
        # 第 8 根：開 109.2、高 111、低 108.6、收 110.5
        assert long_features["body_ratio"] == pytest.approx(1.3 / 2.4)
        assert long_features["upper_wick_ratio"] == pytest.approx(0.5 / 2.4)
        assert long_features["lower_wick_ratio"] == pytest.approx(0.6 / 2.4)
        assert long_features["range_atr"] == pytest.approx(2.4 / ATR)
        assert long_features["bar_direction"] == 1.0
        assert long_features["atr_pct"] == pytest.approx(ATR / CLOSE)
        assert long_features["volume_change"] == 0.0


class TestStructureFeatures:
    def test_trend_and_recent_breaks_relative_to_the_trade(self, long_features: Features) -> None:
        assert long_features["trend_internal"] == 1.0  # 第 7 根的 MSS 之後向上
        assert long_features["trend_external"] == 0.0  # 這份設定沒有外部結構
        assert (long_features["last_mss"], long_features["bars_since_mss"]) == (1.0, 1.0)
        assert (long_features["last_choch"], long_features["bars_since_choch"]) == (1.0, 1.0)
        assert (long_features["last_bos"], long_features["bars_since_bos"]) == (-1.0, 5.0)

    def test_distance_to_the_last_confirmed_swings(self, long_features: Features) -> None:
        # 最近確認的內部 Swing：高點 108（已被越過）、低點 104
        assert long_features["internal_swing_ahead_atr"] == pytest.approx((108.0 - CLOSE) / ATR)
        assert long_features["internal_swing_behind_atr"] == pytest.approx((CLOSE - 104.0) / ATR)
        assert long_features["external_swing_ahead_atr"] is None

    def test_displacement_strength_is_its_body_in_atr(self, long_features: Features) -> None:
        atr_before_bar_7 = (2.5 + 1.5 + 3.4) / 3  # 第 4、5、6 根的真實波幅

        assert long_features["displacement_strength"] == pytest.approx(3.7 / atr_before_bar_7)
        assert long_features["bars_since_displacement"] == 1.0


class TestLiquidityAndZoneFeatures:
    def test_nearest_untouched_liquidity_on_each_side(self, long_features: Features) -> None:
        assert long_features["liquidity_ahead_atr"] is None  # 上方的 110 在第 8 根被取走了
        assert long_features["liquidity_behind_atr"] == pytest.approx((CLOSE - 104.0) / ATR)
        assert long_features["bars_since_sweep"] == 2.0  # 第 6 根掃了下方
        assert long_features["bars_since_opposing_sweep"] is None

    def test_nearest_supporting_zones(self, long_features: Features) -> None:
        assert long_features["ob_distance_atr"] == pytest.approx((CLOSE - 107.4) / ATR)
        assert long_features["ob_mitigated"] == 0.0
        assert long_features["fvg_distance_atr"] == pytest.approx((CLOSE - 108.6) / ATR)
        assert long_features["fvg_size_atr"] == pytest.approx(1.2 / ATR)
        assert long_features["fvg_fill_ratio"] == 0.0

    def test_period_levels_are_missing_when_not_tracked(self, long_features: Features) -> None:
        assert long_features["pdh_distance_atr"] is None
        assert long_features["pwl_distance_atr"] is None

    def test_no_dealing_range_means_no_range_features(self, long_features: Features) -> None:
        assert long_features["range_position"] is None
        assert long_features["entry_in_ote"] is None


class TestTimeFeatures:
    def test_time_of_day_is_encoded_on_a_circle(self, long_features: Features) -> None:
        angle = 2 * math.pi * (2.25 / 24)  # 02:15 UTC

        assert long_features["hour_sin"] == pytest.approx(math.sin(angle))
        assert long_features["hour_cos"] == pytest.approx(math.cos(angle))
        assert long_features["weekday"] == 0.0  # 2026-03-02 是星期一

    def test_distance_to_each_configured_open(self) -> None:
        features = features_of(config=WITH_SESSIONS)

        # 2026-03-02 00:00 UTC 的第一根就是 Daily Open（開盤 110）；紐約午夜（05:00 UTC）還沒到
        assert features["daily_open_distance_atr"] == pytest.approx((CLOSE - 110.0) / ATR)
        assert features["midnight_open_distance_atr"] is None

    def test_open_that_is_no_longer_the_current_one_is_missing(self) -> None:
        # 前一天 00:00 有一根，之後缺到今天 00:15：昨天的 Daily Open 不可以當成今天的
        yesterday = make_bar(0, 110.0, 110.5, 108.0, 110.0, start=BAR_START - timedelta(days=1))
        today = ohlc_bars(LONG_REVERSAL, start=BAR_START + timedelta(minutes=15))
        definition = make_definition("sweep_mss_fvg")

        found = extract_all(definition, {M15: [yesterday, *today]}, {M15: WITH_SESSIONS})

        assert found, "這個走勢應該仍然有 Setup"
        assert all(features["daily_open_distance_atr"] is None for features in found)

    def test_sessions_running_at_detection(self) -> None:
        # 5 分鐘 K 線：Setup 在 15:15 UTC = 紐約 10:15 成立
        definition = make_definition("sweep_mss_fvg", timeframe="5m")
        start = datetime(2026, 3, 2, 14, 30, tzinfo=UTC)
        bars = ohlc_bars(LONG_REVERSAL, timeframe=Timeframe.M5, start=start)

        (features,) = extract_all(definition, {Timeframe.M5: bars}, {Timeframe.M5: WITH_SESSIONS})

        assert features["session_new_york_am"] == 1.0
        assert features["session_london"] == 0.0
        assert (features["in_session"], features["in_killzone"], features["in_macro"]) == (
            1.0,
            0.0,
            1.0,  # Silver Bullet 的時間窗
        )


class TestDirectionNormalisation:
    """把走勢上下顛倒，做空的特徵應該與做多的一樣（以 ATR 計的距離是完全對稱的）。"""

    SYMMETRIC = (
        "risk_atr",
        "risk_reward",
        "entry_distance_atr",
        "entry_zone_size_atr",
        "range_atr",
        "body_ratio",
        "bar_direction",
        "trend_internal",
        "last_mss",
        "last_bos",
        "bars_since_bos",
        "internal_swing_ahead_atr",
        "internal_swing_behind_atr",
        "displacement_strength",
        "liquidity_behind_atr",
        "bars_since_sweep",
        "ob_distance_atr",
        "fvg_distance_atr",
        "fvg_size_atr",
    )

    def test_short_features_mirror_the_long_ones(self, long_features: Features) -> None:
        short = features_of(mirror(LONG_REVERSAL))

        assert short["is_long"] == 0.0
        for name in self.SYMMETRIC:
            assert short[name] == pytest.approx(long_features[name]), name

    def test_wicks_keep_their_raw_orientation(self, long_features: Features) -> None:
        short = features_of(mirror(LONG_REVERSAL))

        assert short["upper_wick_ratio"] == pytest.approx(long_features["lower_wick_ratio"])

    def test_returns_are_positive_when_price_moved_in_favour_of_the_trade(self) -> None:
        short = features_of(mirror(LONG_REVERSAL))

        assert short["ret_1"] == pytest.approx(1 - 109.5 / 110.8)


class TestHigherTimeframes:
    def test_trend_of_timeframes_not_in_the_analysis_is_missing(
        self, long_features: Features
    ) -> None:
        assert long_features["htf_trend_1H"] is None
        assert long_features["htf_bias"] == 0.0

    def test_trend_of_a_larger_timeframe_uses_only_its_closed_candles(self) -> None:
        from tests.unit.test_setup_engine import CONFIGS, HTF_UP

        definition = make_definition("sweep_mss_fvg", bias_timeframes=["1H"])
        m15 = ohlc_bars(LONG_REVERSAL)

        def with_htf_from(hours_before: int) -> Features:
            start = BAR_START - timedelta(hours=hours_before)
            htf = ohlc_bars(HTF_UP, timeframe=Timeframe.H1, start=start)
            (features,) = extract_all(definition, {M15: m15, Timeframe.H1: htf}, CONFIGS)
            return features

        known, still_open = with_htf_from(4), with_htf_from(1)

        assert (known["htf_trend_1H"], known["htf_bias"]) == (1.0, 1.0)
        assert (still_open["htf_trend_1H"], still_open["htf_bias"]) == (0.0, 0.0)


class TestFundingRate:
    def rate_with(self, funding: list[tuple[datetime, float]]) -> float | None:
        definition = make_definition("sweep_mss_fvg")
        series = {M15: ohlc_bars(LONG_REVERSAL)}
        (features,) = extract_all(definition, series, {M15: SMALL}, funding)
        return features["funding_rate"]

    def test_latest_rate_settled_before_detection_is_used(self) -> None:
        detected = close_time(8)
        funding = [
            (detected - timedelta(hours=9), 0.0001),
            (detected - timedelta(hours=1), 0.0002),
            (detected + timedelta(minutes=1), 0.0009),  # 還沒發生
        ]

        assert self.rate_with(funding) == 0.0002

    def test_rate_settled_exactly_at_detection_is_known(self) -> None:
        assert self.rate_with([(close_time(8), 0.0003)]) == 0.0003

    def test_stale_or_missing_rates_are_reported_as_missing(self) -> None:
        assert self.rate_with([]) is None
        assert self.rate_with([(close_time(8) - timedelta(hours=25), 0.0001)]) is None


class TestExtractionMoment:
    def test_features_cannot_be_extracted_after_the_fact(self) -> None:
        definition = make_definition("sweep_mss_fvg")
        engine = SetupEngine("TEST-USDT", [definition], configs={M15: SMALL})
        extractor = FeatureExtractor([M15])
        steps = []
        for bar in ohlc_bars(LONG_REVERSAL):
            step = engine.on_bar(M15, bar)
            extractor.observe(step, engine.market)
            steps.append(step)
        (setup,) = steps[8].setups

        with pytest.raises(ValueError, match="不能事後補算"):
            extractor.extract(setup, engine.market)  # 引擎已經處理到第 11 根

    def test_feature_version_is_declared(self) -> None:
        assert FEATURE_VERSION == "1.0.0"


class TestPriceAction:
    def bars(self, closes: list[float], volumes: list[float] | None = None) -> list[Bar]:
        volumes = volumes or [100.0] * len(closes)
        return [
            make_bar(index, close, close + 1, close - 1, close, volume=volumes[index])
            for index, close in enumerate(closes)
        ]

    def test_rsi_of_a_steady_rise_and_a_steady_fall(self) -> None:
        rising = self.bars([100.0 + step for step in range(15)])
        falling = self.bars([100.0 - step for step in range(15)])

        assert price_action.rsi(rising) == 100.0
        assert price_action.rsi(falling) == 0.0

    def test_rsi_weighs_gains_against_losses(self) -> None:
        closes = [100.0, 103.0, 102.0, 105.0, 104.0]  # 漲 3、跌 1、漲 3、跌 1

        assert price_action.rsi(self.bars(closes), period=4) == pytest.approx(75.0)

    def test_rsi_without_any_change_is_neutral(self) -> None:
        assert price_action.rsi(self.bars([100.0] * 15)) == 50.0

    def test_volatility_is_the_standard_deviation_of_log_returns(self) -> None:
        closes = [100.0, 110.0, 99.0]
        returns = [math.log(1.1), math.log(0.9)]
        mean = sum(returns) / 2
        expected = math.sqrt(sum((value - mean) ** 2 for value in returns) / 2)

        assert price_action.volatility(self.bars(closes), period=2) == pytest.approx(expected)

    def test_volume_ratio_compares_with_the_bars_before_it(self) -> None:
        bars = self.bars([100.0] * 4, [100.0, 200.0, 300.0, 400.0])

        assert price_action.volume_ratio(bars, period=3) == pytest.approx(2.0)
        assert price_action.volume_change(bars) == pytest.approx(400.0 / 300.0 - 1)

    def test_candle_without_a_range_has_no_shape(self) -> None:
        flat = make_bar(0, 100.0, 100.0, 100.0, 100.0)

        assert price_action.candle_shape(flat)["body_ratio"] is None
