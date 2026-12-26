"""AI 過濾的規則：模型看過的期間從哪裡到哪裡，以及回測範圍落在那段期間的哪一邊。"""

import math
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

from app.models import DatasetVersion, ModelRecord
from app.modules.backtesting.config import BacktestSpec
from app.modules.datasets.recipe import MAX_EMBARGO_HOURS
from app.services.backtest_model_rules import (
    in_sample_from,
    longest_trade,
    model_warnings,
    out_of_sample_from,
)
from tests.fixtures.backtests import BTC, make_spec

pytestmark = pytest.mark.unit

RANGE_START = datetime(2026, 4, 1, tzinfo=UTC)
TEST_START = datetime(2026, 10, 28, 14, 50, tzinfo=UTC)
RANGE_END = datetime(2026, 12, 1, tzinfo=UTC)
EMBARGO = timedelta(hours=24)
KNOWN_BY = RANGE_START - EMBARGO
"""訓練資料之前的交易，結果最晚要在這個時刻知道（資料集的起點往前一個 embargo）。"""
BEFORE = ("2025-04-01T00:00:00Z", "2026-03-25T00:00:00Z")
ACROSS_THE_START = ("2026-01-01T00:00:00Z", "2026-06-01T00:00:00Z")


def make_version(
    *, split: Any = None, is_split_available: bool = True, test_start: datetime = TEST_START
) -> DatasetVersion:
    """2026-04-01 ～ 12-01 的資料集，測試段從 10-28 開始，embargo 24 小時。"""
    return DatasetVersion(
        recipe={"split": {"embargo_hours": 24.0} if split is None else split},
        symbols=[BTC],
        range_start=RANGE_START,
        range_end=RANGE_END,
        statistics={
            "splits": {"available": is_split_available, "test": {"start": test_start.isoformat()}}
        },
    )


def make_model() -> ModelRecord:
    return ModelRecord(name="expected-r", version=4, gates={"passed": True})


def spec_over(period: tuple[str, str], **changes: Any) -> BacktestSpec:
    start, end = period
    return make_spec(start=start, end=end, **changes)


def period_notes(start: str, end: str, *, since: datetime | None = KNOWN_BY) -> tuple[str, ...]:
    """一個通過門檻、商品也訓練過的模型，用在 `[start, end)` 的回測上會附上的提醒。"""
    spec = make_spec(start=start, end=end)
    return model_warnings(spec, make_model(), make_version(), TEST_START, since)


class TestLongestTrade:
    def test_trade_lasts_at_most_the_entry_window_plus_the_holding_limit(self) -> None:
        # sweep_mss_fvg_15m：進場單最多等 24 根，成交之後最多再持有 96 根，兩者各多算一根
        spec = make_spec(definitions=["sweep_mss_fvg_15m"])

        assert longest_trade(spec) == timedelta(minutes=15) * (24 + 96 + 2)

    def test_longest_definition_decides(self) -> None:
        # ote_entry_1h：進場單最多等 48 根 1H
        spec = make_spec(
            definitions=["silver_bullet_5m", "ote_entry_1h", "sweep_mss_fvg_15m"],
            execution={"timeframe": "5m"},
        )

        assert longest_trade(spec) == timedelta(hours=48 + 96 + 2)

    def test_shorter_holding_limit_shortens_it(self) -> None:
        spec = make_spec(definitions=["sweep_mss_fvg_15m"], execution={"max_holding_bars": 10})

        assert longest_trade(spec) == timedelta(minutes=15) * (24 + 10 + 2)


class TestSeenPeriod:
    def test_seen_period_ends_where_the_test_segment_starts(self) -> None:
        assert out_of_sample_from(make_version()) == TEST_START

    def test_backtest_that_ends_before_the_dataset_is_unseen_up_to_one_embargo_before_it(
        self,
    ) -> None:
        # 回測在 `end` 強制平倉，所以每一筆交易的結果都在資料集開始前至少一個 embargo 就知道了：
        # 與資料集切開訓練、驗證、測試時同一條規則
        assert in_sample_from(make_version(), spec_over(BEFORE)) == KNOWN_BY

    def test_backtest_that_ends_exactly_one_embargo_before_the_dataset_needs_no_extra_gap(
        self,
    ) -> None:
        spec = make_spec(start="2026-01-01T00:00:00Z", end=KNOWN_BY.isoformat())

        assert in_sample_from(make_version(), spec) == KNOWN_BY

    def test_backtest_that_runs_into_the_dataset_leaves_room_for_the_longest_trade(self) -> None:
        # Setup 成立之後最久要 `longest_trade` 才出場：晚於這條線成立的，出場時訓練資料可能已經
        # 開始，而且要到出場才知道——所以一律不算樣本外
        spec = spec_over(ACROSS_THE_START)

        assert in_sample_from(make_version(), spec) == KNOWN_BY - longest_trade(spec)

    def test_dataset_built_without_an_embargo_is_seen_from_its_start(self) -> None:
        version = make_version(split={"embargo_hours": 0})

        assert in_sample_from(version, spec_over(BEFORE)) == RANGE_START

    @pytest.mark.parametrize(
        "split",
        [
            {},
            {"embargo_hours": None},
            {"embargo_hours": "24"},
            {"embargo_hours": True},
            {"embargo_hours": -1.0},
            {"embargo_hours": math.nan},
            {"embargo_hours": math.inf},
            {"embargo_hours": MAX_EMBARGO_HOURS + 1},
            {"embargo_hours": 10**400},
            "24 hours",
        ],
    )
    def test_start_is_unknown_when_the_embargo_cannot_be_read(self, split: Any) -> None:
        # 不知道要留多少緩衝（或紀錄的值不可能是配方接受的），就不把訓練資料之前的期間當作沒看過
        assert in_sample_from(make_version(split=split), spec_over(BEFORE)) is None

    def test_longest_embargo_a_recipe_accepts_is_used(self) -> None:
        version = make_version(split={"embargo_hours": MAX_EMBARGO_HOURS})
        spec = make_spec(start="2025-04-01T00:00:00Z", end="2026-02-01T00:00:00Z")

        assert in_sample_from(version, spec) == RANGE_START - timedelta(hours=MAX_EMBARGO_HOURS)

    def test_start_is_unknown_when_the_dataset_has_no_time_split(self) -> None:
        version = make_version(is_split_available=False)

        assert in_sample_from(version, spec_over(BEFORE)) is None

    def test_start_that_is_not_before_the_test_segment_is_ignored(self) -> None:
        # 紀錄互相矛盾（測試段比資料集的起點還早）：兩段樣本外會重疊，寧可不認這個起點
        version = make_version(test_start=KNOWN_BY)

        assert in_sample_from(version, spec_over(BEFORE)) is None


class TestPeriodWarnings:
    def test_backtest_inside_the_seen_period_has_no_unseen_period(self) -> None:
        (note,) = period_notes("2026-05-01T00:00:00Z", "2026-06-01T00:00:00Z")

        assert "沒有樣本外的期間" in note and TEST_START.isoformat() in note

    def test_backtest_before_the_training_data_is_not_called_seen(self) -> None:
        assert period_notes("2025-04-01T00:00:00Z", "2026-03-25T00:00:00Z") == ()

    def test_backtest_that_starts_before_the_training_data_has_an_unseen_period(self) -> None:
        assert period_notes("2026-01-01T00:00:00Z", "2026-06-01T00:00:00Z") == ()

    def test_backtest_before_the_dataset_counts_as_seen_when_the_start_is_unknown(self) -> None:
        (note,) = period_notes("2025-04-01T00:00:00Z", "2026-03-25T00:00:00Z", since=None)

        assert "沒有樣本外的期間" in note

    def test_backtest_reaching_into_the_test_segment_says_it_was_already_used(self) -> None:
        (note,) = period_notes("2026-11-01T00:00:00Z", "2026-12-20T00:00:00Z")

        assert "已經被用來評估模型" in note
        assert f"完全沒有被用過的資料是 {RANGE_END.isoformat()} 之後的期間" in note

    def test_backtest_spanning_everything_names_both_unused_periods(self) -> None:
        # 訓練資料之前的那一段也沒有被用過：只說「之後」會與同一份報告的樣本外比較互相矛盾
        (note,) = period_notes("2025-04-01T00:00:00Z", "2026-12-20T00:00:00Z")

        assert "已經被用來評估模型" in note
        assert KNOWN_BY.isoformat() in note and RANGE_END.isoformat() in note
        assert "之前與" in note

    def test_backtest_after_the_dataset_needs_no_note(self) -> None:
        assert period_notes("2026-12-02T00:00:00Z", "2026-12-20T00:00:00Z") == ()
