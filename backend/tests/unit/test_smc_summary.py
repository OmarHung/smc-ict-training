"""分析結果的標準化輸出：單一時間框架的摘要，以及多時間框架合併後的輸出。"""

import json
from dataclasses import replace
from datetime import UTC, datetime

import pytest

from app.core.timeframes import Timeframe
from app.modules.smc.config import (
    DisplacementConfig,
    LiquidityConfig,
    SessionConfig,
    SmcConfig,
    SwingConfig,
)
from app.modules.smc.engine import SmcEngine
from app.modules.smc.multi_timeframe import MultiTimeframeEngine, merge_bars
from app.modules.smc.premium_discount import PriceZone
from app.modules.smc.types import Direction
from tests.fixtures.bars import close_time, hlc_bars, ohlc_bars
from tests.unit.test_smc_engine import SCENARIO
from tests.unit.test_smc_structure import UPTREND

pytestmark = pytest.mark.unit

# 內部與外部結構都用左 1 右 1，手算的走勢才看得到外部結構
BOTH_SCOPES = SmcConfig(
    swing=SwingConfig(internal_left=1, internal_right=1, external_left=1, external_right=1),
    displacement=DisplacementConfig(atr_period=3),
    liquidity=LiquidityConfig(
        track_previous_day=False,
        track_previous_week=False,
        track_previous_month=False,
        track_sessions=False,
    ),
    session=SessionConfig(sessions=(), opens=()),
)
M15, H1 = Timeframe.M15, Timeframe.H1


def engine_after(rows: list, config: SmcConfig = BOTH_SCOPES) -> SmcEngine:
    engine = SmcEngine(config)
    for bar in ohlc_bars(rows):
        engine.on_bar(bar)
    return engine


class TestTimeframeSummary:
    def test_new_engine_has_nothing_to_report(self) -> None:
        summary = SmcEngine().summary()

        assert (summary.as_of, summary.bias, summary.structure) == (None, None, None)
        assert (summary.premium_discount, summary.range_position, summary.in_ote) == (
            None,
            None,
            None,
        )
        assert (summary.liquidity_sweep, summary.sweep_type, summary.fvg, summary.fvg_type) == (
            False,
            None,
            False,
            None,
        )
        assert (summary.mss, summary.displacement) == (None, None)

    def test_summary_after_the_reversal(self) -> None:
        summary = engine_after(SCENARIO).summary()

        assert summary.as_of == close_time(8)
        assert (summary.bias, summary.internal_trend) == (Direction.BEARISH, Direction.BEARISH)
        assert (summary.mss, summary.displacement) == (Direction.BEARISH, Direction.BEARISH)
        assert (summary.fvg, summary.fvg_type) == (True, Direction.BEARISH)
        # 區間 100.5–108.5，收盤 96.5 在區間下方
        assert summary.premium_discount is PriceZone.DISCOUNT
        assert summary.range_position == pytest.approx(-0.5)
        assert summary.in_ote is False
        assert (summary.liquidity_sweep, summary.sweep_type) == (False, None)  # 只有 Raid

    def test_recent_events_drop_out_after_the_lookback(self) -> None:
        # 多一根沒有新事件的 K 線：高點 102.5 ≥ 第 7 根的低點 102，所以不會形成新的 FVG
        engine = engine_after([*SCENARIO, (96.5, 102.5, 96.2, 97.0)])

        still_recent, no_longer = engine.summary(lookback=2), engine.summary(lookback=1)

        assert (still_recent.mss, still_recent.displacement, still_recent.fvg) == (
            Direction.BEARISH,
            Direction.BEARISH,
            True,
        )
        assert (no_longer.mss, no_longer.displacement, no_longer.fvg) == (None, None, False)
        assert no_longer.bias is Direction.BEARISH  # 趨勢不是「最近發生的事」，不受影響

    def test_structure_label_combines_the_latest_swing_high_and_low(self) -> None:
        engine = SmcEngine(BOTH_SCOPES)
        for bar in hlc_bars(UPTREND):
            engine.on_bar(bar)

        summary = engine.summary()

        assert summary.structure == "HH_HL"
        assert summary.bias is Direction.BULLISH

    def test_fvg_that_was_invalidated_is_not_reported(self) -> None:
        # 第 7 根收盤跌破第 5 根建立的多方 FVG：它已經失效（反轉成 Inverse FVG）
        summary = engine_after(SCENARIO[:8]).summary()

        assert (summary.fvg, summary.fvg_type) == (False, None)

    def test_sweep_is_reported_with_the_side_that_was_taken(self) -> None:
        monday = datetime(2026, 3, 2, tzinfo=UTC)
        rows = [(100.0 + 0.1 * i, 99.0 + 0.1 * i, 99.5 + 0.1 * i) for i in range(6)]
        engine = SmcEngine()
        for bar in hlc_bars(rows, timeframe=H1, start=monday):
            engine.on_bar(bar)  # 第 5 根掃過亞洲時段高點後收回

        summary = engine.summary()

        assert (summary.liquidity_sweep, summary.sweep_type) == (True, "BSL")
        assert summary.active_sessions == ()

    def test_lookback_must_be_positive(self) -> None:
        with pytest.raises(ValueError, match="lookback"):
            SmcEngine().summary(lookback=0)

    def test_summary_is_json_serialisable(self) -> None:
        payload = engine_after(SCENARIO).summary().to_dict()

        assert json.loads(json.dumps(payload))["bias"] == "bearish"
        assert payload["as_of"] == close_time(8).isoformat()
        assert payload["premium_discount"] == "discount"


class TestMultiTimeframeSnapshot:
    def engines(self) -> MultiTimeframeEngine:
        return MultiTimeframeEngine({M15: BOTH_SCOPES, H1: BOTH_SCOPES})

    def test_snapshot_before_any_bar(self) -> None:
        snapshot = self.engines().snapshot("BTC-USDT-SWAP")

        assert snapshot["symbol"] == "BTC-USDT-SWAP"
        assert (snapshot["timestamp"], snapshot["market_bias"]) == (None, None)
        assert list(snapshot["timeframes"]) == ["15m", "1H"]

    def test_market_bias_comes_from_the_largest_timeframe_by_default(self) -> None:
        engines = self.engines()
        for bar in ohlc_bars(SCENARIO, timeframe=H1):
            engines.on_bar(H1, bar)

        snapshot = engines.snapshot("BTC-USDT-SWAP")

        assert snapshot["market_bias"] == "bearish"
        assert snapshot["timestamp"] == close_time(8, timeframe=H1).isoformat()
        assert snapshot["timeframes"]["1H"]["mss"] == "bearish"
        assert snapshot["timeframes"]["15m"]["bias"] is None
        json.dumps(snapshot)

    def fed(self, m15_rows: list, h1_rows: list) -> MultiTimeframeEngine:
        engines = self.engines()
        series = {M15: ohlc_bars(m15_rows, timeframe=M15), H1: ohlc_bars(h1_rows, timeframe=H1)}
        for timeframe, bar in merge_bars(series):
            engines.on_bar(timeframe, bar)
        return engines

    def test_bias_timeframes_that_disagree_give_a_neutral_bias(self) -> None:
        # 15m 只走到向上突破；1H 已經反轉向下
        engines = self.fed(SCENARIO[:5], SCENARIO)

        snapshot = engines.snapshot("BTC-USDT-SWAP", bias_timeframes=(M15, H1))

        assert (
            snapshot["timeframes"]["15m"]["bias"],
            snapshot["timeframes"]["1H"]["bias"],
        ) == ("bullish", "bearish")
        assert snapshot["market_bias"] == "neutral"

    def test_bias_timeframes_that_agree_give_that_bias(self) -> None:
        engines = self.fed(SCENARIO[:5], SCENARIO[:5])

        snapshot = engines.snapshot("BTC-USDT-SWAP", bias_timeframes=(M15, H1))

        assert snapshot["market_bias"] == "bullish"

    def test_bias_is_neutral_while_one_of_the_timeframes_has_no_trend_yet(self) -> None:
        engines = self.fed(SCENARIO[:2], SCENARIO[:5])

        snapshot = engines.snapshot("BTC-USDT-SWAP", bias_timeframes=(M15, H1))

        assert snapshot["market_bias"] == "neutral"

    def test_bias_timeframe_must_be_configured(self) -> None:
        with pytest.raises(ValueError, match="時間框架"):
            self.engines().snapshot("BTC-USDT-SWAP", bias_timeframes=(Timeframe.D1,))

    def test_summary_lookback_is_passed_through(self) -> None:
        engines = MultiTimeframeEngine({M15: replace(BOTH_SCOPES, history_size=100)})
        for bar in ohlc_bars([*SCENARIO, (96.5, 97.0, 96.0, 96.6)]):
            engines.on_bar(M15, bar)

        assert engines.snapshot("X", lookback=1)["timeframes"]["15m"]["mss"] is None
        assert engines.snapshot("X", lookback=2)["timeframes"]["15m"]["mss"] == "bearish"
