"""K 線檔案匯入的整合測試：寫入、冪等、不可覆寫已收盤資料、品質報告、稽核紀錄。"""

from datetime import timedelta
from pathlib import Path

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.timeframes import Timeframe
from app.models import AuditLog, DataQualityReport, DataSyncJob, MarketCandle, TradingSymbol
from app.modules.market_data.candle_files import write_candle_file
from app.modules.market_data.types import Candle
from app.repositories.market_data import find_symbol, load_candles, upsert_candles
from app.services.bootstrap import ensure_reference_data
from app.services.market_import import (
    IMPORT_AUDIT_ACTION,
    CandleImportRequest,
    MarketImportError,
    VolumeUnit,
    import_candle_file,
)
from app.services.market_sync import JobStatus, SyncMode
from tests.fixtures.market import T0, make_candle

pytestmark = pytest.mark.integration

H1 = Timeframe.H1
NOW = T0 + timedelta(hours=48)


@pytest.fixture
def symbol(db_session: Session, settings: Settings) -> TradingSymbol:
    ensure_reference_data(db_session, settings)
    found = find_symbol(db_session, settings.default_exchange, settings.default_symbols[0])
    assert found is not None
    return found


def candle_file(tmp_path: Path, candles: list[Candle], name: str = "candles.csv") -> Path:
    path = tmp_path / name
    write_candle_file(path, candles)
    return path


def request_for(
    target: TradingSymbol, settings: Settings, path: Path, **overrides: object
) -> CandleImportRequest:
    values = {
        "path": path,
        "exchange": settings.default_exchange,
        "symbol": target.symbol,
        "timeframe": H1,
        "requested_by": "test",
    }
    return CandleImportRequest(**{**values, **overrides})  # type: ignore[arg-type]


def candle_count(session: Session) -> int:
    return session.scalar(select(func.count()).select_from(MarketCandle)) or 0


def report_for(session: Session, job: DataSyncJob) -> DataQualityReport:
    report = session.scalars(
        select(DataQualityReport).where(DataQualityReport.sync_job_id == job.id)
    ).one()
    return report


@pytest.mark.parametrize("name", ["candles.csv", "candles.parquet"])
def test_import_stores_candles_and_records_job_report_and_audit(
    db_session: Session, settings: Settings, symbol: TradingSymbol, tmp_path: Path, name: str
) -> None:
    # Arrange
    path = candle_file(tmp_path, [make_candle(i) for i in range(24)], name)

    # Act
    job = import_candle_file(db_session, request_for(symbol, settings, path), now=NOW)

    # Assert：K 線
    stored = load_candles(db_session, symbol.id, H1, T0, NOW)
    assert stored == [make_candle(i) for i in range(24)]
    source = db_session.scalar(select(MarketCandle.source).limit(1))
    assert source == f"import:{name.rsplit('.', 1)[1]}"

    # Assert：工作紀錄
    assert job.mode == SyncMode.IMPORT.value
    assert job.status == JobStatus.SUCCEEDED.value
    assert (job.rows_fetched, job.rows_inserted, job.rows_updated, job.rows_rejected) == (
        24,
        24,
        0,
        0,
    )
    assert (job.range_start, job.range_end) == (T0, T0 + timedelta(hours=24))
    assert job.requested_by == "test"

    # Assert：品質報告
    report = report_for(db_session, job)
    assert report.status == "pass"
    assert (report.total_rows, report.expected_rows, report.missing_count) == (24, 24, 0)

    # Assert：稽核紀錄可追溯到檔案內容
    audit = db_session.scalars(select(AuditLog).where(AuditLog.action == IMPORT_AUDIT_ACTION)).one()
    assert audit.target_id == str(job.id)
    assert audit.detail["file_name"] == name
    assert len(audit.detail["sha256"]) == 64


def test_reimporting_the_same_file_inserts_nothing(
    db_session: Session, settings: Settings, symbol: TradingSymbol, tmp_path: Path
) -> None:
    path = candle_file(tmp_path, [make_candle(i) for i in range(10)])
    request = request_for(symbol, settings, path)
    import_candle_file(db_session, request, now=NOW)

    second = import_candle_file(db_session, request, now=NOW)

    assert candle_count(db_session) == 10
    assert (second.rows_inserted, second.rows_updated) == (0, 0)
    assert second.status == JobStatus.SUCCEEDED.value


def test_import_never_overwrites_closed_candles_already_stored(
    db_session: Session, settings: Settings, symbol: TradingSymbol, tmp_path: Path
) -> None:
    # Arrange：交易所來源已存在一根已收盤 K 線
    original = make_candle(0, close=999.0, high=1000.0)
    upsert_candles(db_session, symbol.id, H1, [original], source="okx")
    path = candle_file(tmp_path, [make_candle(0), make_candle(1)])

    # Act
    job = import_candle_file(db_session, request_for(symbol, settings, path), now=NOW)

    # Assert：原資料不變，只新增原本沒有的那根
    stored = load_candles(db_session, symbol.id, H1, T0, NOW)
    assert stored == [original, make_candle(1)]
    assert (job.rows_inserted, job.rows_updated) == (1, 0)


def test_candle_whose_close_time_is_in_the_future_is_stored_as_unclosed(
    db_session: Session, settings: Settings, symbol: TradingSymbol, tmp_path: Path
) -> None:
    # 第 47 根在 NOW 收盤（已收盤）；第 48 根在 NOW 才開盤（未收盤），即使檔案標示為已收盤
    path = candle_file(tmp_path, [make_candle(47), make_candle(48)])

    import_candle_file(db_session, request_for(symbol, settings, path), now=NOW)

    stored = load_candles(
        db_session, symbol.id, H1, T0, NOW + timedelta(hours=2), closed_only=False
    )
    assert [c.is_closed for c in stored] == [True, False]


def test_gaps_in_the_file_produce_a_warning_report(
    db_session: Session, settings: Settings, symbol: TradingSymbol, tmp_path: Path
) -> None:
    path = candle_file(tmp_path, [make_candle(i) for i in (0, 1, 2, 5, 6)])

    job = import_candle_file(db_session, request_for(symbol, settings, path), now=NOW)

    report = report_for(db_session, job)
    assert report.status == "warn"
    assert report.missing_count == 2
    assert report.gaps == [
        {
            "start": (T0 + timedelta(hours=3)).isoformat(),
            "end": (T0 + timedelta(hours=4)).isoformat(),
            "missing": 2,
        }
    ]


def test_invalid_and_unparsable_rows_are_rejected_and_reported(
    db_session: Session, settings: Settings, symbol: TradingSymbol, tmp_path: Path
) -> None:
    # Arrange：第 2 列 high < low（不合理）、第 3 列價格無法解析
    path = tmp_path / "dirty.csv"
    path.write_text(
        "open_time,open,high,low,close,volume\n"
        "2026-01-01T00:00:00Z,100,105,95,101,10\n"
        "2026-01-01T01:00:00Z,101,90,96,102,10\n"
        "2026-01-01T02:00:00Z,abc,107,97,103,10\n"
        "2026-01-01T03:00:00Z,103,108,98,104,10\n",
        encoding="utf-8",
    )

    request = request_for(symbol, settings, path, allow_rejected=True)

    job = import_candle_file(db_session, request, now=NOW)

    assert (job.rows_fetched, job.rows_inserted, job.rows_rejected) == (4, 2, 2)
    report = report_for(db_session, job)
    assert report.status == "fail"
    assert report.invalid_count == 2
    codes = {issue["code"] for issue in report.issues}
    assert "unparsable_row" in codes
    assert "high_below_body" in codes


def test_contract_volume_is_converted_using_the_synced_contract_value(
    db_session: Session, settings: Settings, symbol: TradingSymbol, tmp_path: Path
) -> None:
    symbol.contract_value, symbol.contract_value_currency, symbol.base_asset = 0.01, "BTC", "BTC"
    db_session.flush()
    path = candle_file(tmp_path, [make_candle(0, volume=250.0)])
    request = request_for(symbol, settings, path, volume_unit=VolumeUnit.CONTRACTS)

    import_candle_file(db_session, request, now=NOW)

    (stored,) = load_candles(db_session, symbol.id, H1, T0, NOW)
    assert stored.volume == pytest.approx(2.5)
    assert stored.volume_contracts == 250.0


def test_contract_volume_conversion_includes_the_contract_multiplier(
    db_session: Session, settings: Settings, symbol: TradingSymbol, tmp_path: Path
) -> None:
    # 一張合約的 base asset 數量是「面值 × 乘數」；只乘面值會低估成交量
    symbol.contract_value, symbol.contract_value_currency, symbol.base_asset = 0.01, "BTC", "BTC"
    symbol.contract_multiplier = 10.0
    db_session.flush()
    path = candle_file(tmp_path, [make_candle(0, volume=250.0)])
    request = request_for(symbol, settings, path, volume_unit=VolumeUnit.CONTRACTS)

    import_candle_file(db_session, request, now=NOW)

    (stored,) = load_candles(db_session, symbol.id, H1, T0, NOW)
    assert stored.volume == pytest.approx(25.0)
    assert stored.volume_contracts == 250.0


def test_contract_volume_without_synced_spec_is_rejected(
    db_session: Session, settings: Settings, symbol: TradingSymbol, tmp_path: Path
) -> None:
    # 合約面值尚未同步時不可自行假設
    path = candle_file(tmp_path, [make_candle(0)])
    request = request_for(symbol, settings, path, volume_unit=VolumeUnit.CONTRACTS)

    with pytest.raises(MarketImportError, match="合約"):
        import_candle_file(db_session, request, now=NOW)

    assert candle_count(db_session) == 0


def test_unknown_symbol_is_rejected(
    db_session: Session, settings: Settings, symbol: TradingSymbol, tmp_path: Path
) -> None:
    path = candle_file(tmp_path, [make_candle(0)])
    request = request_for(symbol, settings, path, symbol="DOGE-USDT-SWAP")

    with pytest.raises(MarketImportError, match="DOGE-USDT-SWAP"):
        import_candle_file(db_session, request, now=NOW)

    assert candle_count(db_session) == 0


def test_file_without_any_valid_candle_is_rejected(
    db_session: Session, settings: Settings, symbol: TradingSymbol, tmp_path: Path
) -> None:
    path = tmp_path / "all-bad.csv"
    path.write_text(
        "open_time,open,high,low,close,volume\n2026-01-01T00:00:00Z,abc,105,95,101,10\n",
        encoding="utf-8",
    )

    with pytest.raises(MarketImportError, match="沒有任何有效"):
        import_candle_file(db_session, request_for(symbol, settings, path), now=NOW)

    assert db_session.scalar(select(func.count()).select_from(DataSyncJob)) == 0


def test_contract_volume_of_an_inverse_contract_is_rejected(
    db_session: Session, settings: Settings, symbol: TradingSymbol, tmp_path: Path
) -> None:
    # 反向合約的面值以 USD 計：張數 × 面值是名目金額，不是 base asset 數量
    symbol.contract_value, symbol.contract_value_currency, symbol.base_asset = 100.0, "USD", "BTC"
    db_session.flush()
    path = candle_file(tmp_path, [make_candle(0, volume=250.0)])
    request = request_for(symbol, settings, path, volume_unit=VolumeUnit.CONTRACTS)

    with pytest.raises(MarketImportError, match="USD"):
        import_candle_file(db_session, request, now=NOW)

    assert candle_count(db_session) == 0


DIRTY_CSV = (
    "open_time,open,high,low,close,volume,is_closed\n"
    "2026-01-01T00:00:00Z,100,105,95,101,10,true\n"
    "2026-01-01T01:00:00Z,101,90,96,102,10,true\n"
    "2026-01-01T02:00:00Z,102,107,97,103,10,true\n"
)


def test_any_rejected_row_aborts_the_import_by_default(
    db_session: Session, settings: Settings, symbol: TradingSymbol, tmp_path: Path
) -> None:
    path = tmp_path / "dirty.csv"
    path.write_text(DIRTY_CSV, encoding="utf-8")

    with pytest.raises(MarketImportError, match="1 列") as caught:
        import_candle_file(db_session, request_for(symbol, settings, path), now=NOW)

    assert "high 低於" in str(caught.value)
    assert candle_count(db_session) == 0
    assert db_session.scalar(select(func.count()).select_from(DataSyncJob)) == 0


def minute_candles(count: int, step_minutes: int) -> list[Candle]:
    return [
        make_candle(0, open_time=T0 + timedelta(minutes=step_minutes * index))
        for index in range(count)
    ]


def test_file_with_a_finer_timeframe_than_requested_is_rejected(
    db_session: Session, settings: Settings, symbol: TradingSymbol, tmp_path: Path
) -> None:
    # 15 分鐘線的檔案誤用 1H 匯入：整點的那幾列不可以被當成 1H K 線存進去
    path = candle_file(tmp_path, minute_candles(8, 15))

    with pytest.raises(MarketImportError, match="間隔"):
        import_candle_file(db_session, request_for(symbol, settings, path), now=NOW)

    assert candle_count(db_session) == 0


def test_file_with_a_coarser_timeframe_than_requested_is_rejected(
    db_session: Session, settings: Settings, symbol: TradingSymbol, tmp_path: Path
) -> None:
    # 1H 的檔案誤用 15m 匯入：每一列都對齊 15 分鐘，但沒有任何兩列相鄰
    path = candle_file(tmp_path, [make_candle(i) for i in range(6)])
    request = request_for(symbol, settings, path, timeframe=Timeframe.M15)

    with pytest.raises(MarketImportError, match="間隔"):
        import_candle_file(db_session, request, now=NOW)

    assert candle_count(db_session) == 0


def test_candles_dated_in_the_future_abort_the_import(
    db_session: Session, settings: Settings, symbol: TradingSymbol, tmp_path: Path
) -> None:
    # 時間格式或時區弄錯時最常見的結果：出現還沒發生的 K 線
    path = candle_file(tmp_path, [make_candle(47), make_candle(48), make_candle(49)])

    with pytest.raises(MarketImportError, match="晚於現在"):
        import_candle_file(db_session, request_for(symbol, settings, path), now=NOW)

    assert candle_count(db_session) == 0


TRADINGVIEW_CSV = (
    "time,open,high,low,close,Volume\n"
    "2026-01-01T00:00:00Z,100,105,95,101,10\n"
    "2026-01-01T01:00:00Z,101,106,96,102,10\n"
    "2026-01-01T02:00:00Z,102,102.5,101.9,102.2,0.7\n"
)


def stored_closed_flags(session: Session, target: TradingSymbol) -> list[bool]:
    stored = load_candles(session, target.id, H1, T0, NOW, closed_only=False)
    return [candle.is_closed for candle in stored]


def test_last_candle_of_a_file_without_closed_flags_is_stored_as_unclosed(
    db_session: Session, settings: Settings, symbol: TradingSymbol, tmp_path: Path
) -> None:
    # 檔案沒有 is_closed 欄位，也不知道它是何時匯出的：最後一列可能是匯出當下還在形成的 K 線
    path = tmp_path / "tv.csv"
    path.write_text(TRADINGVIEW_CSV, encoding="utf-8")

    job = import_candle_file(db_session, request_for(symbol, settings, path), now=NOW)

    assert stored_closed_flags(db_session, symbol) == [True, True, False]
    report = report_for(db_session, job)
    assert report.status == "warn"
    assert report.unclosed_count == 1
    assert [issue["code"] for issue in report.issues] == ["stale_unclosed"]


def test_unconfirmed_last_candle_is_later_replaced_by_the_exchange_value(
    db_session: Session, settings: Settings, symbol: TradingSymbol, tmp_path: Path
) -> None:
    path = tmp_path / "tv.csv"
    path.write_text(TRADINGVIEW_CSV, encoding="utf-8")
    import_candle_file(db_session, request_for(symbol, settings, path), now=NOW)
    final = make_candle(2, open=102.0, high=109.0, low=101.0, close=108.0, volume=55.0)

    upsert_candles(db_session, symbol.id, H1, [final], source="okx")

    stored = load_candles(db_session, symbol.id, H1, T0, NOW)
    assert stored[-1] == final


def test_as_of_time_decides_which_candles_were_closed_when_the_file_was_exported(
    db_session: Session, settings: Settings, symbol: TradingSymbol, tmp_path: Path
) -> None:
    path = tmp_path / "tv.csv"
    path.write_text(TRADINGVIEW_CSV, encoding="utf-8")
    exported_mid_candle = request_for(
        symbol, settings, path, as_of=T0 + timedelta(hours=2, minutes=10)
    )

    import_candle_file(db_session, exported_mid_candle, now=NOW)

    assert stored_closed_flags(db_session, symbol) == [True, True, False]


def test_as_of_after_the_last_close_confirms_every_candle(
    db_session: Session, settings: Settings, symbol: TradingSymbol, tmp_path: Path
) -> None:
    path = tmp_path / "tv.csv"
    path.write_text(TRADINGVIEW_CSV, encoding="utf-8")
    request = request_for(symbol, settings, path, as_of=T0 + timedelta(hours=3))

    job = import_candle_file(db_session, request, now=NOW)

    assert stored_closed_flags(db_session, symbol) == [True, True, True]
    assert report_for(db_session, job).status == "pass"


def test_as_of_cannot_confirm_candles_that_have_not_closed_yet(
    db_session: Session, settings: Settings, symbol: TradingSymbol, tmp_path: Path
) -> None:
    # as_of 填了未來的時間：仍以實際的現在為準
    path = candle_file(tmp_path, [make_candle(46), make_candle(47)])
    request = request_for(symbol, settings, path, as_of=NOW + timedelta(days=30))

    import_candle_file(db_session, request, now=NOW - timedelta(minutes=30))

    stored = load_candles(db_session, symbol.id, H1, T0, NOW, closed_only=False)
    assert [candle.is_closed for candle in stored] == [True, False]
