"""SMC / ICT 分析的執行（在 worker 內以同步方式進行）。

一次分析 = 一段已收盤的 K 線 + 一份固定的設定。結果連同可追溯的資訊一起寫入：
規則版本、完整設定與識別碼、實際使用的 K 線範圍與根數、缺漏根數、輸入資料的雜湊。

執行的流程（同時只有一個執行者、成功才 commit、失敗與中斷如實標記）見 `job_runner.py`。
"""

import hashlib
import logging
import time
import uuid
from datetime import datetime

from sqlalchemy.orm import Session

from app.core.jobs import JobStatus
from app.core.timeframes import Timeframe, ensure_utc
from app.models import AnalysisRun
from app.modules.smc.config import RULE_VERSION, SmcConfig
from app.modules.smc.config_io import config_from_dict
from app.modules.smc.engine import SmcEngine
from app.modules.smc.types import Bar
from app.repositories.analysis import bar_signature, closed_candle_count_stmt, iter_closed_bars
from app.repositories.analysis_rows import ResultWriter
from app.services.job_runner import JobKind, fail_interrupted_jobs, run_job

logger = logging.getLogger(__name__)

INTERRUPTED_MESSAGE = "執行中斷：worker 在分析完成前停止，沒有留下任何結果。請重新執行這次分析"
# 每處理這麼多根 K 線檢查一次是否超過時間上限
DEADLINE_CHECK_EVERY = 500


class AnalysisError(Exception):
    """可以直接告訴使用者的分析錯誤（訊息不含內部細節）。"""


class AnalysisRunNotFoundError(LookupError):
    pass


class AnalysisAlreadyRunningError(RuntimeError):
    """同一次分析正由另一個執行者處理中。"""


STOPPED_BY_WORKER_MESSAGE = (
    "分析超過時間上限，已被 worker 停止，沒有留下任何結果。請縮小時間範圍後重新執行"
)

ANALYSIS_JOB = JobKind(
    model=AnalysisRun,
    noun="分析",
    user_error=AnalysisError,
    not_found=AnalysisRunNotFoundError,
    already_running=AnalysisAlreadyRunningError,
    interrupted_message=INTERRUPTED_MESSAGE,
)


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


def run_analysis(
    session: Session,
    run_id: uuid.UUID,
    *,
    max_bars: int,
    time_limit_seconds: float | None = None,
    stop_errors: tuple[type[Exception], ...] = (),
) -> AnalysisRun:
    """執行分析。失敗時把狀態與錯誤訊息寫回，再把例外往上拋。

    已經結束的分析（成功或失敗）不會因為又收到一則訊息就重跑；失敗的分析要先由使用者
    要求重試（改回 pending）才會再執行。
    `stop_errors`：執行環境用來表示「時間到了」的例外（例如 Celery 的軟性時間上限）。
    分析自己的時間檢查只在逐根處理時進行；卡在其他地方而被執行環境停下來時，
    同樣留下清楚的失敗訊息，而不是停在 running。
    """

    def execute(run: AnalysisRun, started: float) -> None:
        try:
            _execute(session, run, max_bars, started, time_limit_seconds)
        except stop_errors as exc:
            raise AnalysisError(STOPPED_BY_WORKER_MESSAGE) from exc

    return run_job(session, ANALYSIS_JOB, run_id, execute)


def fail_interrupted_runs(session: Session) -> list[uuid.UUID]:
    """把「狀態是 running、卻沒有任何執行者」的分析標成失敗；回傳被標記的分析。"""
    return fail_interrupted_jobs(session, ANALYSIS_JOB)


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
        digest.update(bar_signature(bar))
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
    logger.info(
        "分析結果 run=%s tf=%s bars=%d missing=%d fingerprint=%s",
        run.id,
        run.timeframe,
        run.bars_processed,
        run.missing_bars,
        run.config_fingerprint,
    )
