"""示範資料集的驗證：檔案沒有被改動、可以乾淨地匯入、區間內沒有缺漏。

這些檔案是後續規則引擎測試的固定輸入，所以內容必須可信且不可悄悄改變。
"""

import hashlib
from dataclasses import dataclass
from pathlib import Path

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import REPO_ROOT, Settings
from app.core.timeframes import Timeframe
from app.models import DataQualityReport
from app.services.bootstrap import ensure_reference_data
from app.services.market_import import CandleImportRequest, import_candle_file
from app.services.market_sync import JobStatus

pytestmark = pytest.mark.integration

DEMO_DIR = REPO_ROOT / "data" / "raw" / "demo"
SYMBOL = "BTC-USDT-SWAP"


@dataclass(frozen=True, slots=True)
class DemoFile:
    name: str
    timeframe: Timeframe
    rows: int
    sha256: str

    @property
    def path(self) -> Path:
        return DEMO_DIR / self.name


DEMO_FILES = (
    DemoFile(
        "okx_BTC-USDT-SWAP_1D_2024-01-01_2026-12-01.parquet",
        Timeframe.D1,
        1065,
        "2ab0768121ebb1dffd4f81cc7685affb0649c27bc89053513c792f7d4184fa75",
    ),
    DemoFile(
        "okx_BTC-USDT-SWAP_4H_2024-01-01_2026-12-01.parquet",
        Timeframe.H4,
        6390,
        "a445d79a72b5e3a13a8980ab3b25961949b3e1af941418e859019dbe15c21ac1",
    ),
    DemoFile(
        "okx_BTC-USDT-SWAP_1H_2026-01-01_2026-12-01.parquet",
        Timeframe.H1,
        8016,
        "9aec9f855fc51a96d8b0359b21c5f8db1e2b3b036e2622b8ad0eccba46cba94c",
    ),
    DemoFile(
        "okx_BTC-USDT-SWAP_15m_2026-09-01_2026-12-01.parquet",
        Timeframe.M15,
        8736,
        "138ca37dad3d1183290db3270b6b9267fc11582ecda9168f778da97152f54fe3",
    ),
    DemoFile(
        "okx_BTC-USDT-SWAP_5m_2026-10-01_2026-12-01.parquet",
        Timeframe.M5,
        17568,
        "f282a8edb948b5c1505ffa2902a28a93d2f29f8a7f27aa2a63da68043dec5015",
    ),
    DemoFile(
        "okx_BTC-USDT-SWAP_1H_2026-11-01_2026-12-01.csv",
        Timeframe.H1,
        720,
        "f9276f4eb7fd9e26cd6be6e92276a5e6885d654bec81dce062bea0a5a152f900",
    ),
)
DEMO_IDS = [demo.name for demo in DEMO_FILES]


@pytest.mark.parametrize("demo", DEMO_FILES, ids=DEMO_IDS)
def test_demo_file_is_unchanged(demo: DemoFile) -> None:
    digest = hashlib.sha256(demo.path.read_bytes()).hexdigest()

    assert digest == demo.sha256


def test_every_file_in_the_demo_directory_is_registered() -> None:
    on_disk = {path.name for path in DEMO_DIR.iterdir() if path.suffix in {".csv", ".parquet"}}

    assert on_disk == {demo.name for demo in DEMO_FILES}


@pytest.mark.parametrize("demo", DEMO_FILES, ids=DEMO_IDS)
def test_demo_file_imports_cleanly_without_gaps(
    db_session: Session, settings: Settings, demo: DemoFile
) -> None:
    # Arrange
    ensure_reference_data(db_session, settings)
    request = CandleImportRequest(
        path=demo.path,
        exchange=settings.default_exchange,
        symbol=SYMBOL,
        timeframe=demo.timeframe,
        requested_by="test",
    )

    # Act
    job = import_candle_file(db_session, request)

    # Assert：全部寫入、沒有任何一列被拒絕
    assert job.status == JobStatus.SUCCEEDED
    assert (job.rows_fetched, job.rows_inserted, job.rows_rejected) == (demo.rows, demo.rows, 0)

    # Assert：區間內沒有缺漏、沒有未收盤的 K 線
    report = db_session.scalars(
        select(DataQualityReport).where(DataQualityReport.sync_job_id == job.id)
    ).one()
    assert report.status == "pass"
    assert (report.total_rows, report.expected_rows) == (demo.rows, demo.rows)
    assert (report.missing_count, report.duplicate_count, report.unclosed_count) == (0, 0, 0)
