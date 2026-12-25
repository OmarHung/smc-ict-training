"""K 線檔案（CSV / Parquet）讀寫的單元測試。"""

from datetime import UTC, datetime
from pathlib import Path

import polars as pl
import pytest

from app.core.timeframes import Timeframe
from app.modules.market_data.candle_files import (
    CandleFileError,
    parse_timestamp,
    read_candle_file,
    scale_contract_volume,
    write_candle_file,
)
from tests.fixtures.market import T0, make_candle

pytestmark = pytest.mark.unit


def _write(path: Path, text: str) -> Path:
    path.write_text(text, encoding="utf-8")
    return path


class TestParseTimestamp:
    def test_iso_string_with_offset_is_converted_to_utc(self) -> None:
        assert parse_timestamp("2026-01-01T08:00:00+08:00", None) == T0

    def test_iso_string_with_z_suffix_is_utc(self) -> None:
        assert parse_timestamp("2026-01-01T00:00:00Z", None) == T0

    @pytest.mark.parametrize(
        "value",
        [1767225600, "1767225600", 1767225600000, "1767225600000", 1767225600000000],
        ids=["seconds", "seconds-text", "millis", "millis-text", "micros"],
    )
    def test_epoch_unit_is_detected_from_magnitude(self, value: object) -> None:
        assert parse_timestamp(value, None) == T0

    def test_naive_timestamp_without_timezone_is_rejected(self) -> None:
        with pytest.raises(ValueError, match="時區"):
            parse_timestamp("2026-01-01 00:00:00", None)

    def test_naive_timestamp_uses_given_timezone(self) -> None:
        # 台北沒有日光節約時間：08:00 (UTC+8) = 00:00 UTC
        assert parse_timestamp("2026-01-01 08:00:00", "Asia/Taipei") == T0

    def test_naive_timestamp_honours_daylight_saving_time(self) -> None:
        # 紐約 1 月為 EST (UTC-5)，7 月為 EDT (UTC-4)
        winter = parse_timestamp("2026-01-15 09:30:00", "America/New_York")
        summer = parse_timestamp("2026-07-15 09:30:00", "America/New_York")

        assert winter == datetime(2026, 1, 15, 14, 30, tzinfo=UTC)
        assert summer == datetime(2026, 7, 15, 13, 30, tzinfo=UTC)

    def test_ambiguous_small_number_is_rejected(self) -> None:
        # 20260101 可能是日期也可能是 epoch，不猜測
        with pytest.raises(ValueError, match="無法判斷"):
            parse_timestamp("20260101", None)

    def test_compact_date_time_is_not_mistaken_for_an_epoch(self) -> None:
        # 20260101000000 若當成 epoch 毫秒會變成西元 2612 年
        with pytest.raises(ValueError, match="無法判斷"):
            parse_timestamp("20260101000000", None)

    def test_garbage_is_rejected(self) -> None:
        with pytest.raises(ValueError):
            parse_timestamp("not-a-time", None)

    def test_unknown_timezone_is_rejected(self) -> None:
        with pytest.raises(CandleFileError, match="時區"):
            parse_timestamp("2026-01-01 00:00:00", "Mars/Olympus")


class TestReadCsv:
    def test_reads_generic_csv_with_iso_timestamps(self, tmp_path: Path) -> None:
        path = _write(
            tmp_path / "candles.csv",
            "open_time,open,high,low,close,volume\n"
            "2026-01-01T00:00:00Z,100,105,95,101,10\n"
            "2026-01-01T01:00:00Z,101,106,96,102,12.5\n",
        )

        parsed = read_candle_file(path)

        assert parsed.file_format == "csv"
        assert parsed.total_rows == 2
        assert parsed.row_errors == ()
        assert [c.open_time for c in parsed.candles] == [T0, T0 + Timeframe.H1.delta]
        first = parsed.candles[0]
        assert (first.open, first.high, first.low, first.close, first.volume) == (
            100.0,
            105.0,
            95.0,
            101.0,
            10.0,
        )
        assert first.is_closed is True
        assert first.volume_contracts is None

    def test_reads_tradingview_export(self, tmp_path: Path) -> None:
        # TradingView 匯出：time 為 epoch 秒、成交量欄位為大寫 Volume，並可能夾帶指標欄位
        path = _write(
            tmp_path / "OKX_BTCUSDT.P, 60.csv",
            "time,open,high,low,close,Volume,RSI\n"
            "1767225600,100,105,95,101,10,55.2\n"
            "1767229200,101,106,96,102,12,57.1\n",
        )

        parsed = read_candle_file(path)

        assert [c.open_time for c in parsed.candles] == [T0, T0 + Timeframe.H1.delta]
        assert [c.volume for c in parsed.candles] == [10.0, 12.0]

    def test_missing_closed_column_is_reported(self, tmp_path: Path) -> None:
        path = _write(
            tmp_path / "tv.csv",
            "time,open,high,low,close,Volume\n1767225600,100,105,95,101,10\n",
        )

        assert read_candle_file(path).closed_flag_missing is True

    def test_blank_closed_value_counts_as_missing(self, tmp_path: Path) -> None:
        path = _write(
            tmp_path / "partial.csv",
            "time,open,high,low,close,volume,is_closed\n"
            "1767225600,100,105,95,101,10,true\n"
            "1767229200,101,106,96,102,12,\n",
        )

        assert read_candle_file(path).closed_flag_missing is True

    def test_explicit_closed_column_is_not_missing(self, tmp_path: Path) -> None:
        path = tmp_path / "ours.csv"
        write_candle_file(path, [make_candle(0), make_candle(1)])

        assert read_candle_file(path).closed_flag_missing is False

    def test_optional_columns_are_read_when_present(self, tmp_path: Path) -> None:
        path = _write(
            tmp_path / "full.csv",
            "open_time,open,high,low,close,volume,volume_contracts,quote_volume,trade_count,"
            "is_closed\n"
            "2026-01-01T00:00:00Z,100,105,95,101,10,1000,1005.5,42,true\n"
            "2026-01-01T01:00:00Z,101,106,96,102,12,1200,,,false\n",
        )

        first, second = read_candle_file(path).candles

        assert (first.volume_contracts, first.quote_volume, first.trade_count) == (
            1000.0,
            1005.5,
            42,
        )
        assert first.is_closed is True
        assert (second.quote_volume, second.trade_count) == (None, None)
        assert second.is_closed is False

    def test_missing_required_columns_are_listed(self, tmp_path: Path) -> None:
        path = _write(tmp_path / "bad.csv", "time,open,close\n1767225600,100,101\n")

        with pytest.raises(CandleFileError) as error:
            read_candle_file(path)

        message = str(error.value)
        assert "high" in message and "low" in message and "volume" in message

    def test_unparsable_rows_are_reported_not_silently_dropped(self, tmp_path: Path) -> None:
        path = _write(
            tmp_path / "dirty.csv",
            "time,open,high,low,close,volume\n"
            "1767225600,100,105,95,101,10\n"
            "1767229200,abc,106,96,102,12\n"
            "not-a-time,101,106,96,102,12\n"
            "1767236400,103,108,98,104,\n",
        )

        parsed = read_candle_file(path)

        assert parsed.total_rows == 4
        assert len(parsed.candles) == 1
        assert [error.row for error in parsed.row_errors] == [2, 3, 4]
        assert "open" in parsed.row_errors[0].message
        assert "volume" in parsed.row_errors[2].message

    def test_naive_timestamps_require_timezone(self, tmp_path: Path) -> None:
        path = _write(
            tmp_path / "naive.csv",
            "datetime,open,high,low,close,volume\n2026-01-01 08:00:00,100,105,95,101,10\n",
        )

        without_timezone = read_candle_file(path)
        with_timezone = read_candle_file(path, naive_timezone="Asia/Taipei")

        assert without_timezone.candles == ()
        assert "時區" in without_timezone.row_errors[0].message
        assert with_timezone.candles[0].open_time == T0

    def test_empty_file_is_rejected(self, tmp_path: Path) -> None:
        with pytest.raises(CandleFileError, match="沒有資料"):
            read_candle_file(_write(tmp_path / "empty.csv", ""))

    def test_header_only_file_is_rejected(self, tmp_path: Path) -> None:
        path = _write(tmp_path / "header.csv", "time,open,high,low,close,volume\n")

        with pytest.raises(CandleFileError, match="沒有資料"):
            read_candle_file(path)

    def test_missing_file_is_rejected(self, tmp_path: Path) -> None:
        with pytest.raises(CandleFileError, match="找不到"):
            read_candle_file(tmp_path / "nope.csv")

    def test_unsupported_extension_is_rejected(self, tmp_path: Path) -> None:
        with pytest.raises(CandleFileError, match="不支援"):
            read_candle_file(_write(tmp_path / "candles.xlsx", "x"))


class TestParquet:
    def test_reads_parquet_with_timezone_aware_datetime(self, tmp_path: Path) -> None:
        path = tmp_path / "candles.parquet"
        pl.DataFrame(
            {
                "timestamp": [T0, T0 + Timeframe.H1.delta],
                "open": [100.0, 101.0],
                "high": [105.0, 106.0],
                "low": [95.0, 96.0],
                "close": [101.0, 102.0],
                "volume": [10.0, 12.0],
            }
        ).write_parquet(path)

        parsed = read_candle_file(path)

        assert parsed.file_format == "parquet"
        assert [c.open_time for c in parsed.candles] == [T0, T0 + Timeframe.H1.delta]
        assert all(c.open_time.tzinfo is UTC for c in parsed.candles)

    def test_corrupt_parquet_is_rejected(self, tmp_path: Path) -> None:
        with pytest.raises(CandleFileError, match="無法讀取"):
            read_candle_file(_write(tmp_path / "broken.parquet", "not parquet"))


class TestRoundTrip:
    @pytest.mark.parametrize("extension", ["csv", "parquet"])
    def test_written_file_reads_back_identically(self, tmp_path: Path, extension: str) -> None:
        candles = (
            make_candle(0, volume=0.1 + 0.2, quote_volume=12345.678901234567, trade_count=7),
            make_candle(1, volume_contracts=250.0),
            make_candle(2, is_closed=False),
        )
        path = tmp_path / f"roundtrip.{extension}"

        write_candle_file(path, candles)
        parsed = read_candle_file(path)

        assert parsed.candles == candles
        assert parsed.row_errors == ()

    def test_writing_no_candles_is_rejected(self, tmp_path: Path) -> None:
        with pytest.raises(CandleFileError, match="沒有"):
            write_candle_file(tmp_path / "empty.csv", ())


class TestScaleContractVolume:
    def test_contract_volume_is_converted_to_base_asset(self) -> None:
        candles = (make_candle(0, volume=250.0),)

        (converted,) = scale_contract_volume(candles, contract_value=0.01)

        assert converted.volume == pytest.approx(2.5)
        assert converted.volume_contracts == 250.0
        assert candles[0].volume == 250.0  # 原物件不被修改

    @pytest.mark.parametrize("contract_value", [0.0, -1.0])
    def test_non_positive_contract_value_is_rejected(self, contract_value: float) -> None:
        with pytest.raises(ValueError):
            scale_contract_volume((make_candle(0),), contract_value=contract_value)
