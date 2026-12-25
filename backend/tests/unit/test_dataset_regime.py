"""市場狀態（Regime）的規則分類：趨勢用效率比，波動用近期相對於基準的真實波幅。"""

import pytest

from app.core.timeframes import Timeframe
from app.modules.datasets.regime import (
    RegimeConfig,
    RegimeTracker,
    TrendRegime,
    VolatilityRegime,
)
from app.modules.smc.types import Bar
from tests.fixtures.bars import make_bar

pytestmark = pytest.mark.unit

H4 = Timeframe.H4
SMALL = RegimeConfig(
    trend_period=4,
    trend_threshold=0.5,
    volatility_period=2,
    volatility_baseline=6,
    high_volatility_ratio=1.5,
    low_volatility_ratio=0.6,
)


def bars_from(closes: list[float], half_range: float | list[float] = 1.0) -> list[Bar]:
    """每根 K 線以收盤價為中心、上下各 `half_range`；開盤價是前一根的收盤價。"""
    ranges = half_range if isinstance(half_range, list) else [half_range] * len(closes)
    bars: list[Bar] = []
    previous = closes[0]
    for index, (close, half) in enumerate(zip(closes, ranges, strict=True)):
        high, low = max(close, previous) + half, min(close, previous) - half
        bars.append(make_bar(index, previous, high, low, close, timeframe=H4))
        previous = close
    return bars


def regime_after(bars: list[Bar], config: RegimeConfig = SMALL):
    tracker = RegimeTracker(config)
    for bar in bars:
        tracker.on_bar(bar)
    return tracker.current()


class TestTrend:
    def test_steady_rise_is_a_bull_trend(self) -> None:
        regime = regime_after(bars_from([100.0, 101.0, 102.0, 103.0, 104.0]))

        assert regime.trend is TrendRegime.BULL
        assert regime.efficiency_ratio == pytest.approx(1.0)  # 每一步都往同一個方向

    def test_steady_fall_is_a_bear_trend(self) -> None:
        regime = regime_after(bars_from([104.0, 103.0, 102.0, 101.0, 100.0]))

        assert regime.trend is TrendRegime.BEAR

    def test_back_and_forth_is_sideways(self) -> None:
        regime = regime_after(bars_from([100.0, 102.0, 100.0, 102.0, 100.5]))

        # 淨變動 0.5，路徑長度 2 + 2 + 2 + 1.5
        assert regime.efficiency_ratio == pytest.approx(0.5 / 7.5)
        assert regime.trend is TrendRegime.SIDEWAY

    def test_threshold_decides_between_trend_and_sideways(self) -> None:
        closes = [100.0, 102.0, 101.0, 103.0, 102.0]  # 淨變動 2，路徑長度 6 → 效率比 1/3
        strict = regime_after(bars_from(closes), SMALL)
        loose = regime_after(bars_from(closes), RegimeConfig(trend_period=4, trend_threshold=0.3))

        assert strict.trend is TrendRegime.SIDEWAY
        assert loose.trend is TrendRegime.BULL

    def test_flat_market_is_sideways(self) -> None:
        regime = regime_after(bars_from([100.0] * 5))

        assert (regime.trend, regime.efficiency_ratio) == (TrendRegime.SIDEWAY, 0.0)

    def test_only_the_last_trend_period_matters(self) -> None:
        regime = regime_after(bars_from([50.0, 60.0, 100.0, 101.0, 102.0, 103.0, 104.0]))

        assert regime.efficiency_ratio == pytest.approx(1.0)

    def test_unknown_until_there_is_enough_history(self) -> None:
        regime = regime_after(bars_from([100.0, 101.0, 102.0, 103.0]))  # 需要 4 + 1 根

        assert (regime.trend, regime.efficiency_ratio) == (None, None)


class TestVolatility:
    FLAT = [100.0] * 7

    def test_recent_ranges_far_above_the_baseline_are_high_volatility(self) -> None:
        regime = regime_after(bars_from(self.FLAT, [1.0, 1.0, 1.0, 1.0, 1.0, 4.0, 4.0]))

        # 近 2 根的真實波幅 8%，基準（近 6 根）是 (2 + 2 + 2 + 2 + 8 + 8) / 6 = 4%
        assert regime.volatility_ratio == pytest.approx(2.0)
        assert regime.volatility is VolatilityRegime.HIGH

    def test_recent_ranges_far_below_the_baseline_are_low_volatility(self) -> None:
        regime = regime_after(bars_from(self.FLAT, [4.0, 4.0, 4.0, 4.0, 4.0, 1.0, 1.0]))

        assert regime.volatility_ratio == pytest.approx(2.0 / 6.0)
        assert regime.volatility is VolatilityRegime.LOW

    def test_ranges_in_line_with_the_baseline_are_normal(self) -> None:
        regime = regime_after(bars_from(self.FLAT))

        assert regime.volatility_ratio == pytest.approx(1.0)
        assert regime.volatility is VolatilityRegime.NORMAL

    def test_true_range_includes_the_gap_from_the_previous_close(self) -> None:
        # 最後兩根各跳空 5：K 線本身的高低差仍然是 2，真實波幅卻是 6
        bars = bars_from([100.0] * 5)
        bars.append(make_bar(5, 105.0, 106.0, 104.0, 105.0, timeframe=H4))
        bars.append(make_bar(6, 100.0, 101.0, 99.0, 100.0, timeframe=H4))

        regime = regime_after(bars)

        assert regime.volatility is VolatilityRegime.HIGH

    def test_unknown_until_the_baseline_is_full(self) -> None:
        regime = regime_after(bars_from([100.0] * 6))  # 需要 6 + 1 根

        assert (regime.volatility, regime.volatility_ratio) == (None, None)


class TestConfig:
    @pytest.mark.parametrize(
        ("changes", "message"),
        [
            ({"trend_period": 1}, "trend_period"),
            ({"trend_threshold": 1.5}, "trend_threshold"),
            ({"volatility_period": 10, "volatility_baseline": 10}, "volatility_baseline"),
            ({"high_volatility_ratio": 0.9}, "high_volatility_ratio"),
            ({"low_volatility_ratio": 1.2}, "low_volatility_ratio"),
        ],
    )
    def test_invalid_rules_are_rejected(self, changes: dict[str, float], message: str) -> None:
        with pytest.raises(ValueError, match=message):
            RegimeConfig(**changes)  # type: ignore[arg-type]

    def test_bars_must_arrive_in_order(self) -> None:
        tracker = RegimeTracker(SMALL)
        first, second = bars_from([100.0, 101.0])
        tracker.on_bar(second)

        with pytest.raises(ValueError, match="依時間順序"):
            tracker.on_bar(first)

    def test_regime_as_plain_values(self) -> None:
        regime = regime_after(bars_from([100.0, 101.0, 102.0, 103.0, 104.0, 105.0, 106.0]))

        assert regime.to_dict() == {
            "trend": "bull_trend",
            "volatility": "normal_volatility",
            "efficiency_ratio": pytest.approx(1.0),
            "volatility_ratio": pytest.approx(1.0, rel=0.05),
        }
