"""從檔案匯入 K 線（CSV / Parquet / TradingView 匯出）。

與交易所同步共用同一套驗證、寫入與品質報告：
- 已收盤的既有 K 線不會被覆寫；
- 收盤時間還沒到的 K 線一律存成未收盤；
- 每次匯入都會留下工作紀錄、品質報告與稽核紀錄（含檔案的 SHA-256），可追溯資料來源。

已收盤的 K 線之後無法再修正，所以匯入寧可拒絕也不存入可疑的資料：
- K 線間隔與指定的時間框架不符、或出現晚於現在的 K 線時，整個檔案拒絕；
- 預設只要有任何一列被拒絕就不匯入（`allow_rejected` 可改為只匯入有效的列）；
- 檔案沒有標示是否已收盤、也沒有提供資料截止時間（`as_of`）時，
  最後一根 K 線存成未收盤，因為它可能是匯出當下還在形成的 K 線。

整個匯入在同一個交易內完成，由呼叫端 commit：要嘛全部寫入，要嘛完全不寫。
"""

import hashlib
import logging
from collections.abc import Sequence
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from enum import StrEnum
from itertools import pairwise
from pathlib import Path

from sqlalchemy.orm import Session

from app.core.timeframes import Timeframe, ensure_utc
from app.models import DataSyncJob, TradingSymbol
from app.modules.market_data.candle_files import (
    ParsedCandleFile,
    RowError,
    read_candle_file,
    scale_contract_volume,
)
from app.modules.market_data.errors import MarketDataError
from app.modules.market_data.types import Candle
from app.modules.market_data.validation import CandleIssue, confirm_closed, normalize_candles
from app.repositories.market_data import UpsertCounts, find_symbol, upsert_candles
from app.services.audit import record_audit
from app.services.market_quality import write_candle_quality_report
from app.services.market_sync import JobStatus, SyncDataType, SyncMode, create_sync_job

logger = logging.getLogger(__name__)

IMPORT_AUDIT_ACTION = "market.import_candles"
_HASH_CHUNK_BYTES = 1024 * 1024
# 至少要有這麼多根 K 線，才能從「沒有任何兩根相鄰」判斷時間框架不符
MIN_CANDLES_FOR_SPACING_CHECK = 3
MAX_REJECTION_EXAMPLES = 3


class VolumeUnit(StrEnum):
    BASE = "base"
    """成交量為 base asset 數量（例如 BTC）。"""
    CONTRACTS = "contracts"
    """成交量為合約張數；匯入時以交易所同步來的合約面值換算。"""


class MarketImportError(MarketDataError):
    """匯入無法進行（標的不存在、缺少合約規格、檔案內容與指定的條件不符）。"""


@dataclass(frozen=True, slots=True)
class CandleImportRequest:
    path: Path
    exchange: str
    symbol: str
    timeframe: Timeframe
    naive_timezone: str | None = None
    volume_unit: VolumeUnit = VolumeUnit.BASE
    requested_by: str = "cli"
    as_of: datetime | None = None
    """檔案內容的截止時間（通常是匯出的時間）。收盤時間晚於它的 K 線存成未收盤。"""
    allow_rejected: bool = False
    """有資料列被拒絕時，仍匯入其餘有效的列（被拒絕的列會記錄在品質報告）。"""


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while chunk := handle.read(_HASH_CHUNK_BYTES):
            digest.update(chunk)
    return digest.hexdigest()


def _require_symbol(session: Session, request: CandleImportRequest) -> TradingSymbol:
    symbol = find_symbol(session, request.exchange, request.symbol)
    if symbol is None:
        raise MarketImportError(f"找不到標的 {request.exchange}:{request.symbol}，無法匯入")
    return symbol


def _to_base_volume(
    candles: tuple[Candle, ...], symbol: TradingSymbol, unit: VolumeUnit
) -> tuple[Candle, ...]:
    if unit == VolumeUnit.BASE:
        return candles
    if symbol.contract_value is None or not symbol.base_asset:
        raise MarketImportError(
            f"{symbol.symbol} 尚未同步合約規格，無法把合約張數換算成 base asset 數量"
            "（請先同步 instrument，系統不會自行假設合約面值）"
        )
    currency = symbol.contract_value_currency or ""
    if currency.upper() != symbol.base_asset.upper():
        raise MarketImportError(
            f"{symbol.symbol} 的合約面值以 {currency or '未知幣別'} 計價，不是 base asset "
            f"{symbol.base_asset}：張數 × 面值不是 base asset 數量，不支援這種合約的張數換算"
        )
    # 一張合約的 base asset 數量是「面值 × 乘數」（OKX 的 ctVal × ctMult）；沒有乘數時是 1
    per_contract = symbol.contract_value * (symbol.contract_multiplier or 1.0)
    return scale_contract_volume(candles, contract_value=per_contract)


def _reject_future_candles(candles: Sequence[Candle], moment: datetime, name: str) -> None:
    future = [candle.open_time for candle in candles if candle.open_time > moment]
    if future:
        raise MarketImportError(
            f"{name} 有 {len(future)} 根 K 線的開盤時間晚於現在"
            f"（最晚 {max(future).isoformat()}）；請確認時間格式與時區"
        )


def _check_spacing(candles: Sequence[Candle], timeframe: Timeframe, name: str) -> None:
    """K 線的間隔必須與指定的時間框架一致，否則存進去的會是另一個時間框架的資料。"""
    times = sorted({candle.open_time for candle in candles})
    if len(times) < 2:
        return
    smallest = min(later - earlier for earlier, later in pairwise(times))
    too_fine = smallest < timeframe.delta
    too_coarse = smallest > timeframe.delta and len(times) >= MIN_CANDLES_FOR_SPACING_CHECK
    if too_fine or too_coarse:
        raise MarketImportError(
            f"{name} 中 K 線的最小間隔是 {smallest}，與指定的時間框架 {timeframe.value}"
            f"（間隔 {timeframe.delta}）不符；請確認 timeframe 是否正確"
        )


def _confirm_closed(
    candles: Sequence[Candle],
    parsed: ParsedCandleFile,
    request: CandleImportRequest,
    moment: datetime,
) -> list[Candle]:
    """決定每根 K 線是否已收盤。收盤時間晚於「現在」或 `as_of` 的一律未收盤。"""
    as_of = ensure_utc(request.as_of) if request.as_of else None
    reference = min(moment, as_of) if as_of else moment
    confirmed = [confirm_closed(candle, request.timeframe, reference) for candle in candles]
    if not confirmed or as_of is not None or not parsed.closed_flag_missing:
        return confirmed

    latest = max(candle.open_time for candle in confirmed)
    if any(candle.open_time == latest and candle.is_closed for candle in confirmed):
        logger.warning(
            "%s 沒有標示 K 線是否已收盤，也沒有提供資料截止時間（as_of）："
            "最後一根 K 線 %s 以未收盤儲存",
            request.path.name,
            latest.isoformat(),
        )
    return [
        replace(candle, is_closed=False) if candle.open_time == latest else candle
        for candle in confirmed
    ]


def _rejection_examples(issues: Sequence[CandleIssue], row_errors: Sequence[RowError]) -> str:
    examples = [f"第 {error.row} 列 {error.message}" for error in row_errors]
    examples.extend(f"{issue.open_time.isoformat()} {issue.message}" for issue in issues)
    return "；".join(examples[:MAX_REJECTION_EXAMPLES])


def _finish_job(
    job: DataSyncJob,
    parsed: ParsedCandleFile,
    counts: UpsertCounts,
    rejected: int,
    moment: datetime,
) -> None:
    job.status = JobStatus.SUCCEEDED.value
    job.attempts = 1
    job.started_at = moment
    job.finished_at = moment
    job.rows_fetched = parsed.total_rows
    job.rows_inserted = counts.inserted
    job.rows_updated = counts.updated
    job.rows_rejected = rejected


def import_candle_file(
    session: Session, request: CandleImportRequest, *, now: datetime | None = None
) -> DataSyncJob:
    """匯入一個 K 線檔案並回傳工作紀錄。不 commit，由呼叫端決定交易邊界。"""
    moment = ensure_utc(now) if now else datetime.now(UTC)
    timeframe = request.timeframe
    name = request.path.name
    symbol = _require_symbol(session, request)

    parsed = read_candle_file(request.path, naive_timezone=request.naive_timezone)
    _reject_future_candles(parsed.candles, moment, name)
    _check_spacing(parsed.candles, timeframe, name)
    candles = _to_base_volume(parsed.candles, symbol, request.volume_unit)
    normalized = normalize_candles(_confirm_closed(candles, parsed, request, moment), timeframe)
    if not normalized.candles:
        raise MarketImportError(
            f"{name} 中沒有任何有效的 K 線"
            f"（共 {parsed.total_rows} 列，請確認欄位、時區與時間框架 {timeframe.value}）"
        )
    rejected = len({issue.open_time for issue in normalized.issues}) + len(parsed.row_errors)
    if rejected and not request.allow_rejected:
        raise MarketImportError(
            f"{name} 有 {rejected} 列無法匯入"
            f"（{_rejection_examples(normalized.issues, parsed.row_errors)}），沒有寫入任何資料。"
            "請修正檔案；若要只匯入有效的列，請明確允許（allow_rejected / --allow-rejected）"
        )

    start = normalized.candles[0].open_time
    end = normalized.candles[-1].open_time + timeframe.delta
    job = create_sync_job(
        session,
        symbol_id=symbol.id,
        data_type=SyncDataType.CANDLES,
        mode=SyncMode.IMPORT,
        timeframe=timeframe,
        range_start=start,
        range_end=end,
        requested_by=request.requested_by,
    )
    counts = upsert_candles(
        session, symbol.id, timeframe, normalized.candles, source=f"import:{parsed.file_format}"
    )
    _finish_job(job, parsed, counts, rejected, moment)

    report = write_candle_quality_report(
        session,
        symbol_id=symbol.id,
        sync_job_id=job.id,
        timeframe=timeframe,
        start=start,
        end=end,
        now=moment,
        rejected=normalized.issues,
        duplicates=normalized.duplicates_removed,
        unparsed_rows=parsed.row_errors,
    )
    record_audit(
        session,
        actor=request.requested_by,
        action=IMPORT_AUDIT_ACTION,
        target_type="data_sync_job",
        target_id=str(job.id),
        detail={
            "exchange": request.exchange,
            "symbol": request.symbol,
            "timeframe": timeframe.value,
            "file_name": name,
            "file_format": parsed.file_format,
            "sha256": _sha256(request.path),
            "naive_timezone": request.naive_timezone,
            "volume_unit": request.volume_unit.value,
            "as_of": request.as_of.isoformat() if request.as_of else None,
            "closed_flag_missing": parsed.closed_flag_missing,
            "allow_rejected": request.allow_rejected,
            "rows_in_file": parsed.total_rows,
            "rows_inserted": counts.inserted,
            "rows_updated": counts.updated,
            "rows_rejected": rejected,
            "quality_status": report.status,
        },
    )
    session.flush()
    logger.info(
        "匯入完成 file=%s symbol=%s tf=%s rows=%d inserted=%d updated=%d rejected=%d quality=%s",
        name,
        request.symbol,
        timeframe.value,
        parsed.total_rows,
        counts.inserted,
        counts.updated,
        rejected,
        report.status,
    )
    return job
