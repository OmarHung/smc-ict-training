"""Judas Swing 模型：Kill Zone 裡對前一個時段高低點的假突破。"""

from datetime import timedelta

import pytest

from app.core.timeframes import Timeframe
from app.core.trading import TradeDirection
from app.modules.setups.engine import SetupEngine
from app.modules.setups.types import SetupStatus
from tests.fixtures.bars import BAR_START, close_time, make_bar, ohlc_bars
from tests.fixtures.setups import WITH_SESSIONS, Row, detect, make_definition, mirror, only

pytestmark = pytest.mark.unit

MODEL = "judas_swing"
QUIET: tuple[Row, Row] = ((101.0, 101.4, 100.8, 101.0), (101.0, 101.2, 100.6, 101.0))


def quiet(count: int) -> list[Row]:
    """在 100.6–101.4 之間來回的盤整 K 線。"""
    return [QUIET[index % 2] for index in range(count)]


def judas_rows(*, before_sweep: int = 8) -> list[Row]:
    """15 分鐘 K 線，從 2026-03-02 00:00 UTC 起（冬令時間，紐約 = UTC-5）。

    亞洲時段（紐約 20:00–00:00）= UTC 01:00–05:00 = 第 4–19 根，高 102、低 100。
    紐約午夜 = UTC 05:00 = 第 20 根，開盤價 101。
    倫敦 Kill Zone（紐約 02:00–05:00）= UTC 07:00–10:00 = 第 28 根起。
    """
    return [
        *quiet(4),
        (101.0, 102.0, 100.8, 101.5),  # 4：亞洲時段的高點 102
        (101.5, 101.8, 100.0, 100.6),  # 5：亞洲時段的低點 100
        *quiet(14),  # 6–19
        *quiet(before_sweep),  # 20 起：亞洲時段結束之後的盤整
        (101.0, 101.2, 100.4, 100.6),
        (100.6, 100.9, 99.5, 100.4),  # 跌破亞洲低點 100 後收回（預設是第 29 根，07:15）
        (100.4, 101.0, 100.2, 100.9),
    ]


SWEEP_BAR = 29


def detect_judas(rows: list[Row], **changes: object) -> list:
    return detect(make_definition(MODEL, **changes), rows, config=WITH_SESSIONS)


class TestLongSetup:
    def test_false_break_of_the_asia_low_in_the_london_killzone(self) -> None:
        index, setup = only(detect_judas(judas_rows()))

        assert index == SWEEP_BAR
        assert setup.detected_at == close_time(SWEEP_BAR)
        assert setup.direction is TradeDirection.LONG
        assert setup.evidence["swept"]["label"] == "asia_low"

    def test_entry_waits_for_a_retest_of_the_swept_level(self) -> None:
        at_the_level = make_definition(MODEL, entry={"level": 1.0})

        _, setup = only(detect(at_the_level, judas_rows(), config=WITH_SESSIONS))

        assert (setup.entry_low, setup.entry_high) == (100.0, 100.4)  # 被掃的價位 → 收盤價
        assert setup.entry_price == 100.0
        assert setup.stop_loss == 99.5  # 假跌破的最低價

    def test_structure_target_is_the_other_end_of_the_session(self) -> None:
        _, setup = only(
            detect_judas(judas_rows(), entry={"level": 1.0}, take_profit={"mode": "structure"})
        )

        assert setup.take_profit == 102.0
        assert setup.risk_reward == pytest.approx(4.0)
        assert setup.evidence["other_end"] == {"label": "asia_high", "price": 102.0}

    def test_false_break_below_the_midnight_open_is_recorded(self) -> None:
        _, setup = only(detect_judas(judas_rows(), optional=["beyond_open"]))

        assert setup.conditions["beyond_open"] is True  # 最低 99.5 < 午夜開盤價 101
        assert setup.optional_met == ("beyond_open",)

    def test_condition_is_false_when_the_open_price_is_not_todays(self) -> None:
        # 只設定 Daily Open（00:00 UTC）而 K 線從 00:15 開始：今天的開盤價沒有看到。
        # 前一天 00:00 的那一根雖然記得，但不是目前這一個
        definition = make_definition(
            MODEL, optional=["beyond_open"], params={"open_name": "daily_open"}
        )
        yesterday = make_bar(0, 101.0, 101.4, 100.8, 101.0, start=BAR_START - timedelta(days=1))
        today = ohlc_bars(judas_rows()[1:], start=BAR_START + timedelta(minutes=15))
        engine = SetupEngine("TEST-USDT", [definition], configs={Timeframe.M15: WITH_SESSIONS})

        setups = [
            setup
            for bar in [yesterday, *today]
            for setup in engine.on_bar(Timeframe.M15, bar).setups
        ]

        (setup,) = setups
        assert setup.conditions["beyond_open"] is False

    def test_condition_is_false_when_the_open_price_is_unknown(self) -> None:
        definition = make_definition(
            MODEL, required=["beyond_open"], params={"open_name": "not_configured"}
        )

        _, setup = only(detect(definition, judas_rows(), config=WITH_SESSIONS))

        assert setup.status is SetupStatus.REJECTED


class TestShortSetup:
    def test_false_break_of_the_asia_high_gives_a_short(self) -> None:
        rows = mirror(judas_rows(), pivot=202.0)

        _, setup = only(detect_judas(rows, entry={"level": 1.0}, take_profit={"mode": "structure"}))

        assert setup.direction is TradeDirection.SHORT
        assert setup.evidence["swept"]["label"] == "asia_high"
        assert setup.entry_price == pytest.approx(102.0)
        assert setup.stop_loss == pytest.approx(102.5)
        assert setup.take_profit == pytest.approx(100.0)


class TestNotAJudasSwing:
    def test_same_sweep_outside_the_killzone_is_ignored(self) -> None:
        early = judas_rows(before_sweep=5)  # 假跌破在 06:30 UTC = 紐約 01:30

        assert all(setups == [] for setups in detect_judas(early))

    def test_session_that_ended_too_long_ago_does_not_count(self) -> None:
        stale = {"max_session_age_hours": 2.0}  # 亞洲時段 05:00 結束，假跌破在 07:30 確認

        assert all(setups == [] for setups in detect_judas(judas_rows(), params=stale))

    def test_only_the_reference_sessions_are_watched(self) -> None:
        london_only = {"reference_sessions": ["london"]}

        assert all(setups == [] for setups in detect_judas(judas_rows(), params=london_only))

    def test_break_that_does_not_close_back_inside_is_not_false(self) -> None:
        rows = judas_rows()
        rows[SWEEP_BAR] = (100.6, 100.9, 99.5, 99.8)  # 收盤留在亞洲低點之下

        assert all(setups == [] for setups in detect_judas(rows))

    def test_session_age_must_be_positive(self) -> None:
        with pytest.raises(ValueError, match="max_session_age_hours"):
            make_definition(MODEL, params={"max_session_age_hours": 0})
