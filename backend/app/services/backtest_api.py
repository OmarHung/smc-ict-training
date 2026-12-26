"""Backtest API 的應用層流程（async）。只做查詢、建立與派送回測，不在 API 行程內回測。"""

import uuid
from collections.abc import Sequence
from typing import Any, get_args

from fastapi import status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import AppError, NotFoundError
from app.core.jobs import JobStatus
from app.core.timeframes import Timeframe
from app.models import (
    BacktestJob,
    BacktestResult,
    BacktestTrade,
    DatasetVersion,
    ModelRecord,
    ReviewSet,
)
from app.modules.backtesting.config import (
    BACKTEST_VERSION,
    MAX_AI_FILTERS,
    MAX_LLM_REVIEWS,
    MAX_PARTIAL_TARGETS,
    MIN_TRADES_FOR_STATISTICS,
    AccountConfig,
    BacktestSpec,
    EntryOrderType,
    ExecutionConfig,
    ManagementConfig,
    current_versions,
)
from app.modules.backtesting.spec_io import spec_from_dict
from app.modules.datasets.recipe import MAX_DEFINITIONS, MAX_SYMBOLS
from app.modules.decision.engine import DecisionRules
from app.modules.decision.modes import DecisionMode
from app.modules.labels.types import FillRule
from app.modules.risk_management.limits import RiskLimits
from app.modules.setups.definition_io import builtin_definitions
from app.repositories.backtests import (
    TradeFilter,
    active_job_count_stmt,
    equity_stmt,
    jobs_stmt,
    metrics_stmt,
    result_stmt,
    results_stmt,
    trade_count_stmt,
    trade_stmt,
    trades_stmt,
)
from app.repositories.market_data import symbol_stmt
from app.schemas.backtest import (
    BacktestDetailOut,
    BacktestJobOut,
    BacktestOptionsOut,
    BacktestRequest,
    BacktestResultOut,
    BacktestResultSummaryOut,
    BacktestTradeDetailOut,
    BacktestTradeOut,
    DefinitionOptionOut,
    EquityPointOut,
    GroupMetricOut,
)
from app.services.audit import record_audit
from app.services.backtest_jobs import RUN_BACKTEST_TASK, create_backtest_job
from app.services.backtest_model_rules import model_problem
from app.services.job_dispatch import JobDispatcher, dispatch_all
from app.services.job_runner import reopen_if_stopped
from app.services.review_jobs import replay_problem

REQUEST_AUDIT_ACTION = "backtest.job.request"
RETRY_AUDIT_ACTION = "backtest.job.retry"
UNPROCESSABLE = status.HTTP_422_UNPROCESSABLE_CONTENT
JOB_DESCRIPTION = "回測"
# 分組績效的維度（與 `modules/backtesting/report.py` 的 DIMENSIONS 相同，加上整體）。
# 寫在這裡是為了不讓 API 行程為了這份清單載入數值運算的套件。
DIMENSIONS = (
    "overall",
    "direction",
    "symbol",
    "definition",
    "session",
    "trend",
    "volatility",
    "month",
    "exit_reason",
)
# 這些狀態的工作才顯示階段：執行中是目前的階段，失敗是失敗當下的階段
_STAGE_SHOWN = frozenset({JobStatus.RUNNING.value, JobStatus.FAILED.value})
_TRADE_FIELDS = tuple(BacktestTradeOut.model_fields)
_METRIC_FIELDS = tuple(GroupMetricOut.model_fields)


# ---- 輸出 ----
def _decision_mode(result: BacktestResult) -> DecisionMode:
    if result.is_baseline:
        return DecisionMode.RULE_BASED
    return DecisionMode.LLM_HYBRID if result.review_set_id else DecisionMode.ML_ASSISTED


def _summary_fields(result: BacktestResult) -> dict[str, Any]:
    return {
        "id": result.id,
        "variant": result.variant,
        "label": result.label,
        "is_baseline": result.is_baseline,
        "model_id": result.model_id,
        "threshold": result.threshold,
        "decision_mode": _decision_mode(result).value,
        "review_set_id": result.review_set_id,
        "costs_included": True,  # 沒有不扣成本的回測：建立時就會拒絕
        "trade_count": result.trade_count,
        "is_small_sample": result.trade_count < MIN_TRADES_FOR_STATISTICS,
        "net_profit": result.net_profit,
        "total_return_pct": result.total_return_pct,
        "max_drawdown_pct": result.max_drawdown_pct,
        "win_rate": result.win_rate,
        "profit_factor": result.profit_factor,
        "average_r": result.average_r,
        "sharpe": result.sharpe,
        "verdict": result.verdict,
        "out_of_sample_from": result.out_of_sample_from,
        "in_sample_trades": result.in_sample_trades,
        "checksum": result.checksum,
    }


def _job_fields(job: BacktestJob) -> dict[str, Any]:
    return {
        "id": job.id,
        "status": job.status,
        "stage": job.stage if job.status in _STAGE_SHOWN else None,
        "name": job.name,
        "exchange": job.exchange,
        "symbols": list(job.symbols),
        "range_start": job.range_start,
        "range_end": job.range_end,
        "spec_fingerprint": job.spec_fingerprint,
        "backtest_version": job.backtest_version,
        "attempts": job.attempts or 0,
        "error_message": job.error_message,
        "requested_by": job.requested_by,
        "created_at": job.created_at,
        "started_at": job.started_at,
        "finished_at": job.finished_at,
    }


def _job_out(job: BacktestJob, results: Sequence[BacktestResult]) -> BacktestJobOut:
    summaries = [BacktestResultSummaryOut(**_summary_fields(result)) for result in results]
    return BacktestJobOut(**_job_fields(job), results=summaries)


def _detail_out(job: BacktestJob, results: Sequence[BacktestResult]) -> BacktestDetailOut:
    return BacktestDetailOut(
        **_job_fields(job),
        spec=job.spec,
        source_data=job.source_data,
        source_data_version=job.source_data_version,
        warnings=list(job.warnings or []),
        results=[
            BacktestResultOut(
                **_summary_fields(result), metrics=result.metrics, comparison=result.comparison
            )
            for result in results
        ],
    )


# ---- 建立 ----
def _parse_spec(request: BacktestRequest) -> BacktestSpec:
    try:
        return spec_from_dict(request.spec)
    except ValueError as exc:
        raise AppError("VALIDATION_ERROR", str(exc), status_code=UNPROCESSABLE) from exc


async def require_symbols(db: AsyncSession, spec: BacktestSpec) -> None:
    for name in spec.symbols:
        if await db.scalar(symbol_stmt(spec.exchange, name)) is None:
            raise AppError(
                "SYMBOL_NOT_FOUND",
                f"找不到標的 {name}（交易所 {spec.exchange}）",
                status_code=UNPROCESSABLE,
            )


async def require_models(db: AsyncSession, spec: BacktestSpec) -> None:
    """要用來過濾的模型：必須存在，而且可以用在這次回測的設定上。

    建立時就檢查，讓不能用的模型馬上被拒絕；worker 執行時還會再檢查一次（期間模型可能被刪除，
    而且那時才會載入模型檔）。
    """
    for item in spec.ai_filters:
        model = await db.get(ModelRecord, uuid.UUID(item.model_id))
        if model is None:
            raise AppError(
                "MODEL_NOT_FOUND", f"找不到模型 {item.model_id}", status_code=UNPROCESSABLE
            )
        version = await db.get(DatasetVersion, model.dataset_version_id)
        problem = model_problem(spec, item, model, version)
        if problem:
            raise AppError("MODEL_NOT_USABLE", problem, status_code=UNPROCESSABLE)


async def require_reviews(db: AsyncSession, spec: BacktestSpec) -> None:
    """要引用的 LLM 審查必須存在、已經完成，而且是針對同一份設定做的。"""
    for item in spec.llm_reviews:
        record = await db.get(ReviewSet, uuid.UUID(item.review_set_id))
        if record is None:
            raise AppError(
                "REVIEW_SET_NOT_FOUND",
                f"找不到審查 {item.review_set_id}",
                status_code=UNPROCESSABLE,
            )
        problem = replay_problem(spec, record)
        if problem:
            raise AppError("REVIEW_SET_NOT_USABLE", problem, status_code=UNPROCESSABLE)


async def _require_capacity(db: AsyncSession, max_active_jobs: int) -> None:
    """等待中與執行中的回測太多時不再收新的：每個回測可能要跑很久，worker 同時只能跑幾個，
    排太多會把其他背景工作（同步、分析、訓練）一起卡住。

    這是防止不小心（或有問題的腳本）塞滿佇列的上限，不是精確的配額：同時送出的請求可能各自
    通過檢查，多出幾個。
    """
    active = await db.scalar(active_job_count_stmt()) or 0
    if active >= max_active_jobs:
        raise AppError(
            "TOO_MANY_ACTIVE_BACKTESTS",
            f"等待中與執行中的回測已經有 {active} 個（上限 {max_active_jobs} 個）："
            "請等它們完成再建立新的回測",
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
        )


async def request_backtest(
    db: AsyncSession,
    request: BacktestRequest,
    *,
    actor: str,
    request_ip: str | None,
    dispatch: JobDispatcher,
    max_active_jobs: int,
) -> BacktestJobOut:
    """驗證 → 建立回測工作並寫入稽核紀錄（同一個交易）→ 派送給 worker。"""
    spec = _parse_spec(request)
    await require_symbols(db, spec)
    await require_models(db, spec)
    await require_reviews(db, spec)
    await _require_capacity(db, max_active_jobs)
    try:
        job = await db.run_sync(
            lambda session: create_backtest_job(
                session, name=request.name, spec=spec, requested_by=actor
            )
        )
    except ValueError as exc:
        raise AppError("VALIDATION_ERROR", str(exc), status_code=UNPROCESSABLE) from exc
    record_audit(
        db,
        actor=actor,
        action=REQUEST_AUDIT_ACTION,
        target_type="backtest_job",
        target_id=str(job.id),
        request_ip=request_ip,
        detail={
            "name": job.name,
            "exchange": job.exchange,
            "symbols": list(job.symbols),
            "start": spec.start.isoformat(),
            "end": spec.end.isoformat(),
            "definitions": [definition.name for definition in spec.definitions],
            "ai_models": [item.model_id for item in spec.ai_filters],
            "llm_reviews": [item.review_set_id for item in spec.llm_reviews],
            "spec_fingerprint": job.spec_fingerprint,
        },
    )
    await db.commit()  # worker 必須看得到工作紀錄才能派送

    await dispatch_all(db, [job], RUN_BACKTEST_TASK, dispatch, description=JOB_DESCRIPTION)
    return _job_out(job, [])


async def retry_backtest(
    db: AsyncSession,
    job_id: uuid.UUID,
    *,
    actor: str,
    request_ip: str | None,
    dispatch: JobDispatcher,
    max_active_jobs: int,
) -> BacktestJobOut:
    """把沒有完成的回測再交給 worker 一次。

    - failed：改回 pending、清掉錯誤訊息，再派送。
    - running 但沒有執行者（worker 在中途停止、還沒重啟）：同樣改回 pending 再派送。
    - pending，或真的還在執行中：只重新派送，狀態交給 worker 決定（同一個工作同時只會有
      一個執行者；多送的訊息不會造成重複執行）。
    - succeeded：結果已經存下來，不會重跑；要換設定或資料，請建立新的回測。
    """
    job = await db.scalar(select(BacktestJob).where(BacktestJob.id == job_id).with_for_update())
    if job is None:
        raise NotFoundError(f"找不到回測 {job_id}")
    if job.status == JobStatus.SUCCEEDED.value:
        raise AppError(
            "BACKTEST_ALREADY_SUCCEEDED",
            f"回測 {job_id} 已經完成，結果已經存下來；要換設定或資料，請建立新的回測",
            status_code=status.HTTP_409_CONFLICT,
        )
    if job.status == JobStatus.FAILED.value:
        # 失敗的工作重新執行會多一個等待中的工作；等待中 / 執行中的只是重新派送，不受上限限制
        await _require_capacity(db, max_active_jobs)
    audit_detail = await reopen_if_stopped(db, job)
    record_audit(
        db,
        actor=actor,
        action=RETRY_AUDIT_ACTION,
        target_type="backtest_job",
        target_id=str(job.id),
        request_ip=request_ip,
        detail=audit_detail,
    )
    await db.commit()

    await dispatch_all(db, [job], RUN_BACKTEST_TASK, dispatch, description=JOB_DESCRIPTION)
    return _job_out(job, [])


# ---- 查詢 ----
async def list_jobs(
    db: AsyncSession, *, job_status: JobStatus | None, limit: int
) -> list[BacktestJobOut]:
    stmt = jobs_stmt().limit(limit)
    if job_status:
        stmt = stmt.where(BacktestJob.status == job_status.value)
    jobs = list(await db.scalars(stmt))
    by_job: dict[uuid.UUID, list[BacktestResult]] = {job.id: [] for job in jobs}
    if jobs:
        for result in await db.scalars(results_stmt(list(by_job))):
            by_job[result.job_id].append(result)
    return [_job_out(job, by_job[job.id]) for job in jobs]


async def get_job(db: AsyncSession, job_id: uuid.UUID) -> BacktestDetailOut:
    job = await db.scalar(jobs_stmt(with_detail=True).where(BacktestJob.id == job_id))
    if job is None:
        raise NotFoundError(f"找不到回測 {job_id}")
    results = list(await db.scalars(results_stmt([job.id], with_detail=True)))
    return _detail_out(job, results)


async def _require_result(db: AsyncSession, job_id: uuid.UUID, variant: str) -> BacktestResult:
    """某個策略的結果。回測還沒有成功時回報 409；沒有這個策略時回報 404。"""
    job_status = await db.scalar(select(BacktestJob.status).where(BacktestJob.id == job_id))
    if job_status is None:
        raise NotFoundError(f"找不到回測 {job_id}")
    if job_status != JobStatus.SUCCEEDED.value:
        raise AppError(
            "BACKTEST_NOT_READY",
            f"回測 {job_id} 的狀態是 {job_status}，還沒有結果",
            status_code=status.HTTP_409_CONFLICT,
        )
    result = await db.scalar(result_stmt(job_id, variant))
    if result is None:
        raise NotFoundError(f"回測 {job_id} 沒有名為 {variant[:64]} 的策略")
    return result


def _trade_out(trade: BacktestTrade) -> BacktestTradeOut:
    return BacktestTradeOut(**{name: getattr(trade, name) for name in _TRADE_FIELDS})


async def list_trades(
    db: AsyncSession,
    job_id: uuid.UUID,
    variant: str,
    filters: TradeFilter,
    *,
    limit: int,
    offset: int,
) -> tuple[list[BacktestTradeOut], int]:
    result = await _require_result(db, job_id, variant)
    total = await db.scalar(trade_count_stmt(result.id, filters)) or 0
    rows = await db.scalars(trades_stmt(result.id, filters).limit(limit).offset(offset))
    return [_trade_out(trade) for trade in rows], total


async def get_trade(
    db: AsyncSession, job_id: uuid.UUID, variant: str, sequence: int
) -> BacktestTradeDetailOut:
    result = await _require_result(db, job_id, variant)
    trade = await db.scalar(trade_stmt(result.id, sequence))
    if trade is None:
        raise NotFoundError(f"回測 {job_id} 的 {variant[:64]} 沒有第 {sequence} 筆交易")
    fields = {name: getattr(trade, name) for name in _TRADE_FIELDS}
    return BacktestTradeDetailOut(**fields, setup=trade.setup, fills=trade.fills)


async def get_equity(db: AsyncSession, job_id: uuid.UUID, variant: str) -> list[EquityPointOut]:
    result = await _require_result(db, job_id, variant)
    return [
        EquityPointOut(
            time=point.time,
            balance=point.balance,
            equity=point.equity,
            equity_low=point.equity_low,
            drawdown_pct=point.drawdown_pct,
        )
        for point in await db.scalars(equity_stmt(result.id))
    ]


async def get_metrics(
    db: AsyncSession, job_id: uuid.UUID, variant: str, dimension: str | None
) -> list[GroupMetricOut]:
    result = await _require_result(db, job_id, variant)
    return [
        GroupMetricOut(**{name: getattr(row, name) for name in _METRIC_FIELDS})
        for row in await db.scalars(metrics_stmt(result.id, dimension))
    ]


# ---- 可以選的設定 ----
def backtest_options() -> BacktestOptionsOut:
    """建立回測時可以選的內容（內建的 Setup 定義、撮合方式）與各段設定的預設值。"""
    definitions = [
        DefinitionOptionOut(
            name=name,
            model=definition.model,
            timeframe=definition.timeframe.value,
            bias_timeframes=[timeframe.value for timeframe in definition.bias_timeframes],
        )
        for name, definition in sorted(builtin_definitions().items())
    ]
    return BacktestOptionsOut(
        backtest_version=BACKTEST_VERSION,
        versions=current_versions(),
        definitions=definitions,
        execution_timeframes=[timeframe.value for timeframe in Timeframe],
        entry_orders=[order.value for order in EntryOrderType],
        fill_rules=list(get_args(FillRule)),
        defaults={
            "execution": ExecutionConfig().to_dict(),
            "management": ManagementConfig().to_dict(),
            "account": AccountConfig().to_dict(),
            "risk": RiskLimits().to_dict(),
            "decision": DecisionRules().to_dict(),
        },
        limits={
            "max_symbols": MAX_SYMBOLS,
            "max_definitions": MAX_DEFINITIONS,
            "max_ai_filters": MAX_AI_FILTERS,
            "max_llm_reviews": MAX_LLM_REVIEWS,
            "max_partial_targets": MAX_PARTIAL_TARGETS,
        },
        dimensions=list(DIMENSIONS),
    )
