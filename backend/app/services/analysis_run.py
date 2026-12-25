"""SMC / ICT 分析的執行（在 worker 內以同步方式進行）。

一次分析 = 一段已收盤的 K 線 + 一份固定的設定。結果連同可追溯的資訊一起寫入：
規則版本、完整設定與識別碼、實際使用的 K 線範圍與根數、缺漏根數、輸入資料的雜湊。

結果只在整段分析成功後才 commit；中途失敗時不會留下任何一筆結果。
worker 被強制結束時，執行到一半的分析會停在 running；
`fail_interrupted_runs` 負責把它們如實標成失敗。
"""

import hashlib
import logging
import time
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.jobs import JobStatus
from app.core.timeframes import Timeframe, ensure_utc
from app.database.locks import LockNotAcquiredError, advisory_lock, uuid_lock_key
from app.models import AnalysisRun
from app.modules.smc.config import RULE_VERSION, SmcConfig
from app.modules.smc.config_io import config_from_dict
from app.modules.smc.engine import SmcEngine
from app.modules.smc.types import Bar
from app.repositories.analysis import closed_candle_count_stmt, iter_closed_bars
from app.repositories.analysis_rows import ResultWriter

logger = logging.getLogger(__name__)

MAX_ERROR_MESSAGE_LENGTH = 1000
INTERNAL_ERROR_MESSAGE = "內部錯誤，詳細內容請查看 worker 日誌"
INTERRUPTED_MESSAGE = "執行中斷：worker 在分析完成前停止，沒有留下任何結果。請重新執行這次分析"
# 每處理這麼多根 K 線檢查一次是否超過時間上限
DEADLINE_CHECK_EVERY = 500


class AnalysisError(Exception):
    """可以直接告訴使用者的分析錯誤（訊息不含內部細節）。"""


class AnalysisRunNotFoundError(LookupError):
    pass


class AnalysisAlreadyRunningError(RuntimeError):
    """同一次分析正由另一個執行者處理中。"""


def _utc_now() -> datetime:
    return datetime.now(UTC)


def create_analysis_run(
    session: Session,
    *,
    symbol_id: int,
    timeframe: Timeframe,
    config: SmcConfig,
    requested_by: str,
    range_start: datetime | None = None,
    range_end: datetime | None = None,
) -> AnalysisRun:
    """建立一次待執行的分析。設定在這裡就完整存下來，之後執行時用的就是這一份。"""
    start = ensure_utc(range_start) if range_start else None
    end = ensure_utc(range_end) if range_end else None
    if start and end and end <= start:
        raise ValueError("range_end 必須晚於 range_start")

    run = AnalysisRun(
        id=uuid.uuid4(),
        symbol_id=symbol_id,
        timeframe=timeframe.value,
        range_start=start,
        range_end=end,
        status=JobStatus.PENDING.value,
        rule_version=RULE_VERSION,
        config_fingerprint=config.fingerprint(),
        config=config.to_dict(),
        bars_processed=0,
        missing_bars=0,
        attempts=0,
        requested_by=requested_by,
    )
    session.add(run)
    session.flush()
    return run


@contextmanager
def _exclusive_run(session: Session, run_id: uuid.UUID) -> Iterator[None]:
    try:
        with advisory_lock(session, uuid_lock_key(run_id)):
            yield
    except LockNotAcquiredError as exc:
        raise AnalysisAlreadyRunningError(f"分析 {run_id} 正在執行中") from exc


def run_analysis(
    session: Session,
    run_id: uuid.UUID,
    *,
    max_bars: int,
    time_limit_seconds: float | None = None,
) -> AnalysisRun:
    """執行分析。失敗時把狀態與錯誤訊息寫回，再把例外往上拋。

    已經成功的分析不會重跑（訊息被重新投遞時直接回傳）；失敗的分析可以再執行一次。
    """
    run = session.get(AnalysisRun, run_id)
    if run is None:
        raise AnalysisRunNotFoundError(f"找不到分析 {run_id}")
    with _exclusive_run(session, run_id):
        session.refresh(run)  # 取得鎖之後再確認一次狀態
        if run.status == JobStatus.SUCCEEDED.value:
            return run
        return _run_locked(session, run, max_bars, time_limit_seconds)


def fail_interrupted_runs(session: Session) -> list[uuid.UUID]:
    """把「狀態是 running、卻沒有任何執行者」的分析標成失敗；回傳被標記的分析。

    執行中的分析持有以分析 ID 為鍵的 advisory lock。拿得到鎖，就代表沒有人在執行它——
    原本的執行者已經不在了（worker 被強制結束、容器重啟）。還在執行的分析不會被動到。
    """
    stmt = (
        select(AnalysisRun.id)
        .where(AnalysisRun.status == JobStatus.RUNNING.value)
        .order_by(AnalysisRun.created_at, AnalysisRun.id)
    )
    marked: list[uuid.UUID] = []
    for run_id in session.scalars(stmt).all():
        try:
            with advisory_lock(session, uuid_lock_key(run_id)):
                if _mark_interrupted(session, run_id):
                    marked.append(run_id)
        except LockNotAcquiredError:
            continue  # 有人正在執行
    return marked


def _mark_interrupted(session: Session, run_id: uuid.UUID) -> bool:
    run = session.get(AnalysisRun, run_id)
    if run is None:
        return False
    session.refresh(run)  # 取得鎖之後再確認一次狀態
    if run.status != JobStatus.RUNNING.value:
        return False
    run.status = JobStatus.FAILED.value
    run.finished_at = _utc_now()
    run.error_message = INTERRUPTED_MESSAGE
    session.commit()
    logger.warning("分析 %s 在上次執行時中斷，已標記為失敗", run_id)
    return True


def _run_locked(
    session: Session, run: AnalysisRun, max_bars: int, time_limit_seconds: float | None
) -> AnalysisRun:
    started = time.monotonic()
    run.status = JobStatus.RUNNING.value
    run.attempts += 1
    run.started_at = _utc_now()
    run.finished_at = None
    run.error_message = None
    session.commit()

    try:
        _execute(session, run, max_bars, started, time_limit_seconds)
    except Exception as exc:
        session.rollback()  # 捨棄這次分析已送出但尚未 commit 的所有結果
        _mark_failed(session, run, exc)
        raise

    run.status = JobStatus.SUCCEEDED.value
    run.finished_at = _utc_now()
    session.commit()
    logger.info(
        "分析完成 run=%s tf=%s bars=%d missing=%d fingerprint=%s",
        run.id,
        run.timeframe,
        run.bars_processed,
        run.missing_bars,
        run.config_fingerprint,
    )
    return run


def _mark_failed(session: Session, run: AnalysisRun, exc: Exception) -> None:
    """寫進分析紀錄的錯誤訊息可以透過 API 讀到，所以非預期的例外只留類別名稱。"""
    if isinstance(exc, AnalysisError):
        logger.warning("分析失敗 run=%s：%s", run.id, exc)
        message = str(exc)[:MAX_ERROR_MESSAGE_LENGTH]
    else:
        logger.error("分析失敗 run=%s（非預期的錯誤）", run.id, exc_info=exc)
        message = f"{type(exc).__name__}：{INTERNAL_ERROR_MESSAGE}"
    run.status = JobStatus.FAILED.value
    run.finished_at = _utc_now()
    run.error_message = message
    session.commit()


def _restore_config(run: AnalysisRun) -> SmcConfig:
    try:
        config = config_from_dict(run.config)
    except ValueError as exc:
        raise AnalysisError(f"這次分析儲存的設定無法使用：{exc}") from exc
    if config.fingerprint() != run.config_fingerprint:
        # 設定在建立之後被改過或損毀：結果就不再是這個識別碼所代表的那一套定義
        raise AnalysisError("這次分析儲存的設定與它的識別碼不符，無法確定原本使用的定義")
    return config


def _check_deadline(started: float, limit: float | None) -> None:
    if limit is not None and time.monotonic() - started >= limit:
        raise AnalysisError(
            f"分析超過時間上限（{limit:g} 秒）已停止，沒有留下任何結果。請縮小時間範圍後重新執行"
        )


def _check_bar(bar: Bar, timeframe: Timeframe) -> None:
    """K 線的收盤時間必須等於開盤時間加上時間框架；不符代表儲存的資料有問題。"""
    if bar.close_time - bar.open_time != timeframe.delta:
        raise AnalysisError(
            f"K 線 {bar.open_time.isoformat()} 的收盤時間與時間框架 {timeframe.value} 不符，"
            "無法分析；請檢查這段市場資料"
        )


def _bar_signature(bar: Bar) -> bytes:
    values = (bar.open, bar.high, bar.low, bar.close, bar.volume)
    return f"{bar.open_time.isoformat()}|{'|'.join(repr(value) for value in values)}\n".encode()


def _execute(
    session: Session,
    run: AnalysisRun,
    max_bars: int,
    started: float,
    time_limit_seconds: float | None,
) -> None:
    config = _restore_config(run)
    timeframe = Timeframe(run.timeframe)
    start, end = run.range_start, run.range_end

    available = session.scalar(closed_candle_count_stmt(run.symbol_id, timeframe, start, end)) or 0
    if available == 0:
        raise AnalysisError("指定的範圍內沒有已收盤的 K 線，請先同步市場資料")
    if available > max_bars:
        raise AnalysisError(
            f"範圍內有 {available} 根 K 線，超過單次分析的上限 {max_bars} 根，請縮小時間範圍"
        )

    engine = SmcEngine(config)
    writer = ResultWriter(session, run.id, config)
    digest = hashlib.sha256()
    first: Bar | None = None
    previous: Bar | None = None
    missing = 0
    bars = iter_closed_bars(session, run.symbol_id, timeframe, start=start, end=end)
    for index, bar in enumerate(bars):
        if index % DEADLINE_CHECK_EVERY == 0:
            _check_deadline(started, time_limit_seconds)
        _check_bar(bar, timeframe)
        if previous is None:
            first = bar
        else:
            missing += (bar.open_time - previous.close_time) // timeframe.delta
        digest.update(_bar_signature(bar))
        writer.add_events(engine.on_bar(bar))
        previous = bar
    if first is None or previous is None:
        raise AnalysisError("指定的範圍內沒有已收盤的 K 線，請先同步市場資料")

    writer.add_final_state(engine.zones(), engine.liquidity_levels())
    writer.flush()

    run.bars_processed = engine.bars_processed
    run.first_bar_time = first.open_time
    run.last_bar_time = previous.open_time
    run.analysed_until = previous.close_time
    run.missing_bars = missing
    run.input_checksum = digest.hexdigest()
    run.result_counts = writer.counts
    run.summary = engine.summary().to_dict()
