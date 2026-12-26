"""反思的執行（在 worker 內以同步方式進行）。

讀取案例當時的決定與後來的結果，請 Reflection Agent 寫一份檢討。通過驗證的報告存成草稿，
等人工核准；失敗、拒答、資料不足或超出預算時不會有草稿，但用掉的 token 與對話照樣記下來。
"""

import uuid
from collections.abc import Mapping
from dataclasses import dataclass, field, replace
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.jsonable import storable
from app.models import AgentStepRecord, MemoryEpisode, MemoryReflection
from app.modules.agents.prompts import load_prompts
from app.modules.agents.reflection import ReflectionRecord, reflect
from app.modules.agents.reports import REFLECTION
from app.modules.agents.runner import RunLimits, StepStatus
from app.modules.llm.provider import LLMError, LLMProvider
from app.modules.llm.types import TokenPrices, Usage
from app.modules.tool_gateway.reflection import ReflectionContext
from app.services.job_runner import run_job
from app.services.memory import DRAFT, PAPER, load_memory, memory_key
from app.services.reflection_jobs import REFLECTION_JOB, ReflectionJobError
from app.services.review_jobs import provider_problem

STOPPED_MESSAGE = "反思超過時間上限，沒有產生草稿。請重試"
# 決策當時的理由：分析與反對意見，以及最後的結論
_RATIONALE_ROLES = ("reasoning", "critic", "decision", "single_agent")


@dataclass(frozen=True, slots=True)
class ReflectionOptions:
    limits: RunLimits = field(default_factory=RunLimits)
    prices: TokenPrices | None = None


def run_reflection(
    session: Session,
    reflection_id: uuid.UUID,
    *,
    provider: LLMProvider,
    options: ReflectionOptions,
    stop_errors: tuple[type[Exception], ...] = (),
) -> MemoryReflection:
    """執行一份反思。失敗時把狀態與錯誤訊息寫回，再把例外往上拋。"""

    def execute(record: MemoryReflection, _: float) -> None:
        try:
            _execute(session, record, provider, options)
        except stop_errors as exc:
            raise ReflectionJobError(STOPPED_MESSAGE) from exc
        except LLMError as exc:
            raise ReflectionJobError(f"{exc}。修正之後可以重試") from exc

    return run_job(session, REFLECTION_JOB, reflection_id, execute)


# ---- 輸入 ----
def _rationale(session: Session, episode: MemoryEpisode) -> list[dict[str, Any]]:
    """審查當時每個主要 Agent 的報告。模擬交易由規則決定，沒有這一部分。"""
    if episode.agent_run_id is None:
        return []
    steps = session.scalars(
        select(AgentStepRecord)
        .where(
            AgentStepRecord.run_id == episode.agent_run_id,
            AgentStepRecord.role.in_(_RATIONALE_ROLES),
        )
        .order_by(AgentStepRecord.position)
    )
    return [
        {"role": step.role, "status": step.status, **_brief_report(step.report)} for step in steps
    ]


def _brief_report(report: Mapping[str, Any] | None) -> dict[str, Any]:
    if report is None:
        return {}
    return {name: report[name] for name in ("summary", "unknowns", "payload")}


def _limitations(episode: MemoryEpisode) -> tuple[str, ...]:
    found = ["單一案例：不能證明一個規則有效或無效"]
    if episode.is_hypothetical:
        found.append("這是假設照計畫下單的結果，不是實際成交")
    if episode.origin == PAPER:
        found.append("模擬交易沒有記錄 MFE / MAE")
    if episode.net_r is None:
        found.append("沒有成交，或沒有可以計算的淨 R")
    return tuple(found)


def reflection_context(session: Session, record: MemoryReflection) -> ReflectionContext:
    episode = session.get_one(MemoryEpisode, record.episode_id)
    return ReflectionContext(
        trade_id=memory_key(episode.id),
        decision_id=f"decision-{episode.id}",
        outcome_id=f"outcome-{episode.id}",
        as_of=record.created_at,
        setup_type=episode.definition,
        record={
            "origin": episode.origin,
            "instrument": episode.symbol,
            "setup_type": episode.definition,
            "definition_version": episode.definition_version,
            "timeframe": episode.timeframe,
            "direction": episode.direction,
            "is_hypothetical": episode.is_hypothetical,
            "versions": episode.versions,
        },
        decision={
            **episode.original,
            "decision": episode.decision,
            "decision_reason": episode.decision_reason,
            "decision_at": episode.decision_at,
            "trend": episode.trend,
            "volatility": episode.volatility,
            "sessions": episode.sessions,
            "agent_rationale": _rationale(session, episode),
        },
        outcome={
            **episode.result,
            "outcome": episode.outcome,
            "known_at": episode.available_at,
            "net_r": episode.net_r,
        },
        limitations=_limitations(episode),
        memory=load_memory(
            session,
            cutoff=record.created_at,
            include_simulated=record.is_simulated,
            exclude_setup=episode.setup_id,
        ),
    )


# ---- 執行 ----
def _used(record: MemoryReflection) -> Usage:
    return Usage(
        record.input_tokens,
        record.output_tokens,
        record.cache_read_tokens,
        record.cache_write_tokens,
    )


def _limits(record: MemoryReflection, limits: RunLimits) -> RunLimits:
    """重試時只能用剩下的 token。"""
    remaining = record.max_total_tokens - _used(record).total_tokens
    if remaining <= 0:
        raise ReflectionJobError("這份反思的 token 預算已經用完；請建立新的反思並提高上限")
    return replace(limits, max_tokens_per_run=min(remaining, limits.max_tokens_per_run))


def _keep_trace(
    record: MemoryReflection, found: ReflectionRecord, prices: TokenPrices | None
) -> None:
    usage = _used(record) + found.step.usage
    record.input_tokens = usage.input_tokens
    record.output_tokens = usage.output_tokens
    record.cache_read_tokens = usage.cache_read_tokens
    record.cache_write_tokens = usage.cache_write_tokens
    if prices is not None and not record.is_simulated:
        record.estimated_cost_usd = prices.cost(usage)
    record.prompt_digest = found.step.prompt_digest
    record.transcript = storable(found.step.transcript)
    record.tool_calls = [
        {
            "sequence": call.sequence,
            "tool": storable(call.tool),
            "arguments": storable(call.arguments),
            "result": storable(call.result.to_dict()),
            "latency_ms": call.latency_ms,
        }
        for call in found.tool_calls
    ]


def _execute(
    session: Session,
    record: MemoryReflection,
    provider: LLMProvider,
    options: ReflectionOptions,
) -> None:
    problem = provider_problem(record, provider, noun="反思")
    if problem:
        raise ReflectionJobError(problem)
    limits = _limits(record, options.limits)
    context = reflection_context(session, record)
    session.commit()  # 等 LLM 回答的期間不佔著交易
    found = reflect(
        context, provider, load_prompts((REFLECTION,)), run_id=str(uuid.uuid4()), limits=limits
    )
    _keep_trace(record, found, options.prices)
    session.commit()  # 之後判定失敗會 rollback：花掉的 token 不可以跟著不見
    step = found.step
    if step.status is StepStatus.OK and step.report is not None:
        record.report = storable(step.report.to_dict())
        record.review_status = DRAFT
        return
    if step.report is not None:  # 報告有效，但 Agent 自己不下結論
        raise ReflectionJobError(f"Agent 認為資料不足，沒有草稿：{storable(step.report.summary)}")
    raise ReflectionJobError(f"沒有可用的報告（{step.error_code}）：{storable(step.error_detail)}")
