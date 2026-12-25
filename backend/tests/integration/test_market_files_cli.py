"""K 線匯出服務與匯入 / 匯出命令列工具的整合測試。"""

from collections.abc import Iterator
from contextlib import contextmanager
from datetime import timedelta
from pathlib import Path

import pytest
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.timeframes import Timeframe
from app.models import TradingSymbol
from app.modules.market_data.candle_files import read_candle_file, write_candle_file
from app.repositories.market_data import find_symbol, load_candles, upsert_candles
from app.services.bootstrap import ensure_reference_data
from app.services.market_export import CandleExportRequest, MarketExportError, export_candles
from scripts import export_candles as export_cli
from scripts import import_candles as import_cli
from tests.fixtures.market import T0, make_candle

pytestmark = pytest.mark.integration

H1 = Timeframe.H1
SYMBOL = "BTC-USDT-SWAP"
DIRTY_CSV = (
    "open_time,open,high,low,close,volume,is_closed\n"
    "2026-01-01T00:00:00Z,100,105,95,101,10,true\n"
    "2026-01-01T01:00:00Z,101,90,96,102,10,true\n"
    "2026-01-01T02:00:00Z,102,107,97,103,10,true\n"
)


@pytest.fixture
def symbol(db_session: Session, settings: Settings) -> TradingSymbol:
    ensure_reference_data(db_session, settings)
    found = find_symbol(db_session, settings.default_exchange, SYMBOL)
    assert found is not None
    return found


@pytest.fixture
def cli_session(db_session: Session, monkeypatch: pytest.MonkeyPatch) -> Session:
    """讓命令列工具使用測試交易，結束後一併 rollback。"""

    @contextmanager
    def scope() -> Iterator[Session]:
        yield db_session
        db_session.flush()

    monkeypatch.setattr(import_cli, "session_scope", scope)
    monkeypatch.setattr(export_cli, "session_scope", scope)
    return db_session


def export_request(settings: Settings, path: Path, **overrides: object) -> CandleExportRequest:
    values = {
        "path": path,
        "exchange": settings.default_exchange,
        "symbol": SYMBOL,
        "timeframe": H1,
        "start": T0,
        "end": T0 + timedelta(hours=24),
    }
    return CandleExportRequest(**{**values, **overrides})  # type: ignore[arg-type]


class TestExportService:
    @pytest.mark.parametrize("name", ["out.csv", "out.parquet"])
    def test_exported_file_contains_the_stored_candles_in_range(
        self,
        db_session: Session,
        settings: Settings,
        symbol: TradingSymbol,
        tmp_path: Path,
        name: str,
    ) -> None:
        upsert_candles(db_session, symbol.id, H1, [make_candle(i) for i in range(30)], source="okx")

        count = export_candles(db_session, export_request(settings, tmp_path / name))

        assert count == 24
        assert list(read_candle_file(tmp_path / name).candles) == [
            make_candle(i) for i in range(24)
        ]

    def test_unclosed_candles_are_excluded_unless_requested(
        self, db_session: Session, settings: Settings, symbol: TradingSymbol, tmp_path: Path
    ) -> None:
        candles = [make_candle(0), make_candle(1, is_closed=False)]
        upsert_candles(db_session, symbol.id, H1, candles, source="okx")

        closed_only = export_candles(db_session, export_request(settings, tmp_path / "a.csv"))
        everything = export_candles(
            db_session, export_request(settings, tmp_path / "b.csv", include_unclosed=True)
        )

        assert (closed_only, everything) == (1, 2)

    def test_empty_range_is_rejected_without_creating_a_file(
        self, db_session: Session, settings: Settings, symbol: TradingSymbol, tmp_path: Path
    ) -> None:
        with pytest.raises(MarketExportError, match="沒有"):
            export_candles(db_session, export_request(settings, tmp_path / "none.csv"))

        assert not (tmp_path / "none.csv").exists()

    def test_unknown_symbol_is_rejected(
        self, db_session: Session, settings: Settings, symbol: TradingSymbol, tmp_path: Path
    ) -> None:
        request = export_request(settings, tmp_path / "x.csv", symbol="DOGE-USDT-SWAP")

        with pytest.raises(MarketExportError, match="DOGE-USDT-SWAP"):
            export_candles(db_session, request)

    def test_existing_file_is_not_overwritten_by_default(
        self, db_session: Session, settings: Settings, symbol: TradingSymbol, tmp_path: Path
    ) -> None:
        upsert_candles(db_session, symbol.id, H1, [make_candle(0)], source="okx")
        target = tmp_path / "keep.csv"
        target.write_text("important", encoding="utf-8")

        with pytest.raises(MarketExportError, match="已存在"):
            export_candles(db_session, export_request(settings, target))

        assert target.read_text(encoding="utf-8") == "important"


class TestCommandLine:
    def test_import_cli_stores_the_file(
        self, cli_session: Session, symbol: TradingSymbol, tmp_path: Path
    ) -> None:
        path = tmp_path / "in.csv"
        write_candle_file(path, [make_candle(i) for i in range(5)])

        exit_code = import_cli.main(
            ["--file", str(path), "--symbol", SYMBOL, "--timeframe", "1h", "--exchange", "okx"]
        )

        assert exit_code == 0
        stored = load_candles(cli_session, symbol.id, H1, T0, T0 + timedelta(hours=5))
        assert len(stored) == 5

    def test_import_cli_returns_failure_for_a_bad_file(
        self, cli_session: Session, symbol: TradingSymbol, tmp_path: Path
    ) -> None:
        exit_code = import_cli.main(
            ["--file", str(tmp_path / "missing.csv"), "--symbol", SYMBOL, "--timeframe", "1H"]
        )

        assert exit_code == 1

    def test_import_cli_refuses_a_file_with_rejected_rows(
        self, cli_session: Session, symbol: TradingSymbol, tmp_path: Path
    ) -> None:
        path = tmp_path / "dirty.csv"
        path.write_text(DIRTY_CSV, encoding="utf-8")

        exit_code = import_cli.main(["--file", str(path), "--symbol", SYMBOL, "--timeframe", "1H"])

        assert exit_code == 1
        assert load_candles(cli_session, symbol.id, H1, T0, T0 + timedelta(hours=5)) == []

    def test_import_cli_can_import_only_the_valid_rows_when_asked(
        self, cli_session: Session, symbol: TradingSymbol, tmp_path: Path
    ) -> None:
        path = tmp_path / "dirty.csv"
        path.write_text(DIRTY_CSV, encoding="utf-8")

        exit_code = import_cli.main(
            ["--file", str(path), "--symbol", SYMBOL, "--timeframe", "1H", "--allow-rejected"]
        )

        assert exit_code == 0
        assert len(load_candles(cli_session, symbol.id, H1, T0, T0 + timedelta(hours=5))) == 2

    def test_import_cli_as_of_marks_the_forming_candle_as_unclosed(
        self, cli_session: Session, symbol: TradingSymbol, tmp_path: Path
    ) -> None:
        path = tmp_path / "in.csv"
        write_candle_file(path, [make_candle(i) for i in range(3)])

        exit_code = import_cli.main(
            [
                "--file",
                str(path),
                "--symbol",
                SYMBOL,
                "--timeframe",
                "1H",
                "--as-of",
                "2026-01-01T02:10:00Z",
            ]
        )

        assert exit_code == 0
        stored = load_candles(
            cli_session, symbol.id, H1, T0, T0 + timedelta(hours=5), closed_only=False
        )
        assert [candle.is_closed for candle in stored] == [True, True, False]

    def test_import_cli_rejects_an_as_of_time_without_timezone(
        self, cli_session: Session, symbol: TradingSymbol, tmp_path: Path
    ) -> None:
        with pytest.raises(SystemExit):
            import_cli.main(
                [
                    "--file",
                    str(tmp_path / "in.csv"),
                    "--symbol",
                    SYMBOL,
                    "--timeframe",
                    "1H",
                    "--as-of",
                    "2026-01-01T02:10:00",
                ]
            )

    def test_export_cli_then_import_cli_round_trips(
        self, cli_session: Session, symbol: TradingSymbol, tmp_path: Path
    ) -> None:
        upsert_candles(cli_session, symbol.id, H1, [make_candle(i) for i in range(6)], source="okx")
        path = tmp_path / "out.parquet"

        exit_code = export_cli.main(
            [
                "--symbol",
                SYMBOL,
                "--timeframe",
                "1H",
                "--start",
                "2026-01-01T00:00:00Z",
                "--end",
                "2026-01-01T06:00:00+00:00",
                "--out",
                str(path),
            ]
        )

        assert exit_code == 0
        assert len(read_candle_file(path).candles) == 6

    def test_export_cli_rejects_a_time_without_timezone(
        self, cli_session: Session, symbol: TradingSymbol, tmp_path: Path
    ) -> None:
        with pytest.raises(SystemExit):
            export_cli.main(
                [
                    "--symbol",
                    SYMBOL,
                    "--timeframe",
                    "1H",
                    "--start",
                    "2026-01-01T00:00:00",
                    "--end",
                    "2026-01-02T00:00:00Z",
                    "--out",
                    str(tmp_path / "x.csv"),
                ]
            )
