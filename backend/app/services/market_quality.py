"""K 線資料品質報告：以資料庫中「實際存下來的資料」為準產生，而不是以單次抓取的內容。"""

import uuid
from collections.abc import Sequence
from datetime import datetime
from typing import Any

from sqlalchemy.orm import Session

from app.core.timeframes import Timeframe
from app.models import DataQualityReport
from app.modules.market_data.candle_files import RowError
from app.modules.market_data.validation import (
    CandleIssue,
    QualityStatus,
    StoredSummary,
    summarize_stored,
)
from app.repositories.market_data import candle_presence_stmt

MAX_STORED_GAPS = 200
MAX_STORED_ISSUES = 50
SCAN_BATCH_ROWS = 10_000
CANDLE_DATA_TYPE = "candles"
UNPARSABLE_ROW_CODE = "unparsable_row"
STALE_UNCLOSED_CODE = "stale_unclosed"


def _issue_records(
    rejected: Sequence[CandleIssue], unparsed_rows: Sequence[RowError], stale: Sequence[datetime]
) -> list[dict[str, Any]]:
    records: list[dict[str, Any]] = [
        {
            "open_time": issue.open_time.isoformat(),
            "code": issue.code.value,
            "message": issue.message,
        }
        for issue in rejected
    ]
    records.extend(
        {"row": error.row, "code": UNPARSABLE_ROW_CODE, "message": error.message}
        for error in unparsed_rows
    )
    records.extend(
        {
            "open_time": open_time.isoformat(),
            "code": STALE_UNCLOSED_CODE,
            "message": "收盤時間已過，但尚未確認為已收盤",
        }
        for open_time in stale
    )
    return records[:MAX_STORED_ISSUES]


def _scan_stored(
    session: Session,
    symbol_id: int,
    timeframe: Timeframe,
    start: datetime,
    end: datetime,
    now: datetime,
) -> StoredSummary:
    """以串流方式讀取已儲存的 K 線；一次只在記憶體中保留一批。"""
    stmt = candle_presence_stmt(symbol_id, timeframe, start, end)
    rows = session.execute(stmt.execution_options(yield_per=SCAN_BATCH_ROWS))
    return summarize_stored(
        ((open_time, is_closed) for open_time, is_closed in rows), timeframe, start, end, now=now
    )


def write_candle_quality_report(
    session: Session,
    *,
    symbol_id: int,
    sync_job_id: uuid.UUID,
    timeframe: Timeframe,
    start: datetime,
    end: datetime,
    now: datetime,
    rejected: Sequence[CandleIssue],
    duplicates: int,
    unparsed_rows: Sequence[RowError] = (),
    rejected_count: int | None = None,
) -> DataQualityReport:
    """檢查 [start, end) 內已儲存的 K 線並寫入品質報告。

    - `fail`：來源資料中有被拒絕的 K 線（不合理或無法解析）。
    - `warn`：有缺漏、來源資料有重複，或有收盤時間已過（以 `now` 為準）卻仍未確認的 K 線。
    - `pass`：完整且乾淨。

    `rejected_count`：被拒絕的總數。工作中斷後恢復執行時，記憶體中的 `rejected`
    只剩恢復之後的部分，這時以工作紀錄累計的數字為準。
    """
    summary = _scan_stored(session, symbol_id, timeframe, start, end, now)
    listed = len({issue.open_time for issue in rejected}) + len(unparsed_rows)
    invalid = listed if rejected_count is None else max(listed, rejected_count)

    status: QualityStatus = "pass"
    if summary.missing_count or duplicates or summary.stale_unclosed_count:
        status = "warn"
    if invalid:
        status = "fail"

    report = DataQualityReport(
        symbol_id=symbol_id,
        sync_job_id=sync_job_id,
        data_type=CANDLE_DATA_TYPE,
        timeframe=timeframe.value,
        range_start=start,
        range_end=end,
        status=status,
        total_rows=summary.total_rows,
        expected_rows=summary.expected_rows,
        missing_count=summary.missing_count,
        duplicate_count=duplicates,
        invalid_count=invalid,
        unclosed_count=summary.unclosed_count,
        gaps=[
            {"start": gap.start.isoformat(), "end": gap.end.isoformat(), "missing": gap.missing}
            for gap in summary.gaps[:MAX_STORED_GAPS]
        ],
        issues=_issue_records(rejected, unparsed_rows, summary.stale_unclosed),
    )
    session.add(report)
    session.flush()
    return report
