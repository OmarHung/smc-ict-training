from datetime import UTC, datetime, timedelta, timezone

import pytest

from app.core.timeframes import Timeframe, ensure_utc, is_supported_time, parse_timeframe

pytestmark = pytest.mark.unit


def utc(*args: int) -> datetime:
    return datetime(*args, tzinfo=UTC)


@pytest.mark.parametrize(
    ("timeframe", "seconds"),
    [
        (Timeframe.M1, 60),
        (Timeframe.M5, 300),
        (Timeframe.M15, 900),
        (Timeframe.H1, 3600),
        (Timeframe.H4, 14400),
        (Timeframe.D1, 86400),
    ],
)
def test_timeframe_duration(timeframe: Timeframe, seconds: int) -> None:
    assert timeframe.seconds == seconds
    assert timeframe.delta == timedelta(seconds=seconds)


@pytest.mark.parametrize(
    ("timeframe", "moment", "expected"),
    [
        (Timeframe.M15, utc(2026, 1, 1, 10, 44, 59), utc(2026, 1, 1, 10, 30)),
        (Timeframe.H1, utc(2026, 1, 1, 10, 59, 59), utc(2026, 1, 1, 10, 0)),
        (Timeframe.H4, utc(2026, 1, 1, 11, 0), utc(2026, 1, 1, 8, 0)),
        (Timeframe.D1, utc(2026, 1, 1, 23, 59), utc(2026, 1, 1, 0, 0)),
        (Timeframe.M5, utc(2026, 1, 1, 10, 5), utc(2026, 1, 1, 10, 5)),
    ],
)
def test_floor_aligns_to_utc_boundaries(
    timeframe: Timeframe, moment: datetime, expected: datetime
) -> None:
    assert timeframe.floor(moment) == expected


def test_floor_converts_other_timezones_to_utc() -> None:
    taipei = timezone(timedelta(hours=8))
    moment = datetime(2026, 1, 1, 8, 30, tzinfo=taipei)  # = 00:30 UTC

    assert Timeframe.D1.floor(moment) == utc(2026, 1, 1)


def test_close_time_is_open_time_plus_duration() -> None:
    assert Timeframe.H4.close_time(utc(2026, 1, 1, 8)) == utc(2026, 1, 1, 12)


def test_is_aligned_detects_off_boundary_times() -> None:
    assert Timeframe.H1.is_aligned(utc(2026, 1, 1, 10)) is True
    assert Timeframe.H1.is_aligned(utc(2026, 1, 1, 10, 1)) is False


def test_count_between_counts_candle_opens_in_half_open_range() -> None:
    start, end = utc(2026, 1, 1), utc(2026, 1, 2)

    assert Timeframe.H1.count_between(start, end) == 24
    assert Timeframe.D1.count_between(start, end) == 1
    assert Timeframe.H1.count_between(end, start) == 0


def test_count_between_only_counts_aligned_opens() -> None:
    # 10:30–12:30 之間只有 11:00 與 12:00 兩根 1H K 線開盤
    assert Timeframe.H1.count_between(utc(2026, 1, 1, 10, 30), utc(2026, 1, 1, 12, 30)) == 2


def test_count_between_is_exact_when_the_boundaries_have_fractional_seconds() -> None:
    start = utc(2026, 1, 1)
    half_second = timedelta(milliseconds=500)

    # 結尾帶小數秒：00:05:00 開盤的那根仍早於結尾
    assert Timeframe.M1.count_between(start, start + timedelta(minutes=5) + half_second) == 6
    # 起點帶小數秒：00:00:00 開盤的那根早於起點，不算
    assert Timeframe.M1.count_between(start + half_second, start + timedelta(minutes=5)) == 4
    assert Timeframe.M1.count_between(start + half_second, start + timedelta(seconds=30)) == 0


@pytest.mark.parametrize(
    ("moment", "expected"),
    [
        (utc(2026, 1, 1, 10, 0), utc(2026, 1, 1, 10, 0)),
        (utc(2026, 1, 1, 10, 0, 1), utc(2026, 1, 1, 11, 0)),
        (utc(2026, 1, 1, 10, 0) + timedelta(microseconds=1), utc(2026, 1, 1, 11, 0)),
    ],
)
def test_ceil_returns_the_first_open_time_at_or_after_the_moment(
    moment: datetime, expected: datetime
) -> None:
    assert Timeframe.H1.ceil(moment) == expected


def test_naive_datetimes_are_rejected() -> None:
    with pytest.raises(ValueError, match="時區"):
        ensure_utc(datetime(2026, 1, 1))


@pytest.mark.parametrize(
    ("moment", "expected"),
    [
        (utc(2000, 1, 1), True),
        (utc(2099, 12, 31, 23, 59, 59), True),
        (utc(1999, 12, 31, 23, 59, 59), False),
        (utc(2100, 1, 1), False),
        (datetime(1, 1, 1, tzinfo=timezone(timedelta(hours=14))), False),
        (datetime(9999, 12, 31, 23, 59, 59, tzinfo=timezone(timedelta(hours=-12))), False),
    ],
)
def test_only_years_the_system_can_do_arithmetic_on_are_supported(
    moment: datetime, expected: bool
) -> None:
    """極端的時間換算成 UTC 或再往前後推算會超出 datetime 的範圍；判斷本身不可以先出錯。"""
    assert is_supported_time(moment) is expected


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("1m", Timeframe.M1),
        ("15m", Timeframe.M15),
        ("1H", Timeframe.H1),
        ("1h", Timeframe.H1),
        ("4h", Timeframe.H4),
        ("1D", Timeframe.D1),
        ("1d", Timeframe.D1),
    ],
)
def test_parse_timeframe_accepts_common_spellings(raw: str, expected: Timeframe) -> None:
    assert parse_timeframe(raw) is expected


def test_parse_timeframe_error_does_not_echo_a_very_long_value() -> None:
    with pytest.raises(ValueError) as caught:
        parse_timeframe("x" * 20_000)

    assert len(str(caught.value)) < 200
    assert "共 20000 個字元" in str(caught.value)


@pytest.mark.parametrize("raw", ["2H", "", "1 hour"])
def test_parse_timeframe_error_still_shows_short_values(raw: str) -> None:
    with pytest.raises(ValueError, match="不支援的時間框架") as caught:
        parse_timeframe(raw)

    assert repr(raw) in str(caught.value)


@pytest.mark.parametrize("raw", ["1M", "2H", "", "abc"])
def test_parse_timeframe_rejects_unsupported_values(raw: str) -> None:
    # "1M" 可能被誤解為「月」，本系統不支援，必須明確拒絕而不是當成 1 分鐘
    with pytest.raises(ValueError, match="不支援的時間框架"):
        parse_timeframe(raw)
