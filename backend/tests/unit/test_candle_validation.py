from dataclasses import replace
from datetime import UTC, datetime, timedelta

import pytest

from app.core.timeframes import Timeframe
from app.modules.market_data.types import Candle
from app.modules.market_data.validation import (
    MAX_STORABLE_VALUE,
    IssueCode,
    find_gaps,
    normalize_candles,
    summarize_stored,
    validate_candle,
)

pytestmark = pytest.mark.unit

T0 = datetime(2026, 1, 1, tzinfo=UTC)
H1 = Timeframe.H1


def candle(hour: int, **overrides: object) -> Candle:
    base = Candle(
        open_time=T0 + timedelta(hours=hour),
        open=100.0,
        high=110.0,
        low=95.0,
        close=105.0,
        volume=10.0,
        is_closed=True,
    )
    return replace(base, **overrides)  # type: ignore[arg-type]


def codes(candle_: Candle) -> set[IssueCode]:
    return {issue.code for issue in validate_candle(candle_, H1)}


def test_well_formed_candle_has_no_issues() -> None:
    assert validate_candle(candle(0), H1) == ()


@pytest.mark.parametrize(
    ("overrides", "expected"),
    [
        ({"high": 104.0}, IssueCode.HIGH_BELOW_BODY),
        ({"low": 101.0}, IssueCode.LOW_ABOVE_BODY),
        ({"open": 0.0, "low": 0.0}, IssueCode.NON_POSITIVE_PRICE),
        ({"volume": -1.0}, IssueCode.NEGATIVE_VOLUME),
        ({"close": float("nan")}, IssueCode.NON_FINITE),
        ({"open_time": T0 + timedelta(minutes=7)}, IssueCode.MISALIGNED_TIME),
        ({"quote_volume": float("nan")}, IssueCode.NON_FINITE),
        ({"volume_contracts": float("inf")}, IssueCode.NON_FINITE),
        ({"volume_contracts": -5.0}, IssueCode.NEGATIVE_VOLUME),
        ({"quote_volume": -0.1}, IssueCode.NEGATIVE_VOLUME),
        ({"trade_count": -1}, IssueCode.NEGATIVE_VOLUME),
        ({"high": MAX_STORABLE_VALUE}, IssueCode.OUT_OF_RANGE),
        ({"volume": MAX_STORABLE_VALUE * 10}, IssueCode.OUT_OF_RANGE),
        ({"quote_volume": MAX_STORABLE_VALUE}, IssueCode.OUT_OF_RANGE),
    ],
)
def test_invalid_candles_are_flagged(overrides: dict[str, object], expected: IssueCode) -> None:
    assert expected in codes(candle(0, **overrides))


def test_normalize_sorts_candles_by_open_time() -> None:
    result = normalize_candles([candle(2), candle(0), candle(1)], H1)

    assert [c.open_time.hour for c in result.candles] == [0, 1, 2]
    assert result.was_sorted is False


def test_normalize_reports_already_sorted_input() -> None:
    assert normalize_candles([candle(0), candle(1)], H1).was_sorted is True


def test_normalize_removes_duplicates_and_counts_them() -> None:
    result = normalize_candles([candle(0), candle(0), candle(1)], H1)

    assert len(result.candles) == 2
    assert result.duplicates_removed == 1


def test_duplicate_resolution_prefers_the_closed_candle() -> None:
    unclosed = candle(0, close=101.0, is_closed=False)
    closed = candle(0, close=105.0, is_closed=True)

    result = normalize_candles([closed, unclosed], H1)

    assert result.candles == (closed,)


def test_normalize_drops_invalid_candles_and_reports_them() -> None:
    bad = candle(1, high=1.0)

    result = normalize_candles([candle(0), bad, candle(2)], H1)

    assert [c.open_time.hour for c in result.candles] == [0, 2]
    assert [issue.open_time for issue in result.issues] == [bad.open_time]


def test_no_gaps_when_series_is_complete() -> None:
    times = [T0 + timedelta(hours=h) for h in range(5)]

    assert find_gaps(times, H1, T0, T0 + timedelta(hours=5)) == ()


def test_gaps_inside_the_series_are_reported_with_missing_counts() -> None:
    times = [T0 + timedelta(hours=h) for h in (0, 1, 4, 5, 7)]

    gaps = find_gaps(times, H1, T0, T0 + timedelta(hours=8))

    assert [(g.start.hour, g.end.hour, g.missing) for g in gaps] == [(2, 3, 2), (6, 6, 1)]


def test_missing_candles_at_both_ends_of_the_requested_range_are_gaps() -> None:
    times = [T0 + timedelta(hours=h) for h in (2, 3)]

    gaps = find_gaps(times, H1, T0, T0 + timedelta(hours=6))

    assert [(g.start.hour, g.end.hour, g.missing) for g in gaps] == [(0, 1, 2), (4, 5, 2)]


def test_empty_series_is_one_gap_covering_the_whole_range() -> None:
    gaps = find_gaps([], H1, T0, T0 + timedelta(hours=3))

    assert [(g.start.hour, g.end.hour, g.missing) for g in gaps] == [(0, 2, 3)]


def test_gaps_accept_any_iterable_of_open_times() -> None:
    times = (T0 + timedelta(hours=h) for h in (0, 2))

    gaps = find_gaps(times, H1, T0, T0 + timedelta(hours=3))

    assert [(g.start.hour, g.missing) for g in gaps] == [(1, 1)]


def stored(*rows: tuple[int, bool]) -> list[tuple[datetime, bool]]:
    return [(T0 + timedelta(hours=hour), is_closed) for hour, is_closed in rows]


NOW = T0 + timedelta(hours=24)


def test_stored_summary_counts_rows_against_the_expected_number() -> None:
    rows = stored(*[(hour, True) for hour in range(24)])

    summary = summarize_stored(rows, H1, T0, T0 + timedelta(hours=24), now=NOW)

    assert (summary.total_rows, summary.expected_rows, summary.missing_count) == (24, 24, 0)
    assert summary.unclosed_count == 0
    assert summary.stale_unclosed == ()
    assert summary.gaps == ()


def test_stored_summary_reports_gaps() -> None:
    rows = stored((0, True), (1, True), (3, True))

    summary = summarize_stored(rows, H1, T0, T0 + timedelta(hours=4), now=NOW)

    assert summary.missing_count == 1
    assert [(g.start.hour, g.end.hour) for g in summary.gaps] == [(2, 2)]


def test_stored_summary_reads_the_rows_in_a_single_pass() -> None:
    rows = iter(stored((0, True), (1, False)))  # 只能走訪一次的來源

    summary = summarize_stored(rows, H1, T0, T0 + timedelta(hours=2), now=NOW)

    assert (summary.total_rows, summary.unclosed_count) == (2, 1)


def test_unclosed_candle_whose_close_time_has_passed_is_stale() -> None:
    rows = stored((0, True), (1, False), (2, True), (3, False))
    now = T0 + timedelta(hours=3, minutes=30)  # 第 3 根還在形成中，第 1 根早該收盤

    summary = summarize_stored(rows, H1, T0, T0 + timedelta(hours=4), now=now)

    assert summary.unclosed_count == 2
    assert summary.stale_unclosed == (T0 + timedelta(hours=1),)


def test_candle_closing_exactly_now_is_stale_when_still_unclosed() -> None:
    rows = stored((0, False))

    summary = summarize_stored(rows, H1, T0, T0 + timedelta(hours=1), now=T0 + timedelta(hours=1))

    assert summary.stale_unclosed == (T0,)
