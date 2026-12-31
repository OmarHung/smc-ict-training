"""LLM 審查工作：建立，以及它的各種錯誤。API 與 worker 共用，不載入 LLM 的 SDK。"""

import uuid
from collections.abc import Sequence
from dataclasses import dataclass, replace
from datetime import datetime
from typing import Any

from sqlalchemy.orm import Session

from app.adapters.llm.ollama_profile import ollama_profile
from app.core.config import Settings
from app.core.jobs import JobStatus
from app.models import ReviewSet
from app.modules.agents.types import EvidenceSource, Pipeline
from app.modules.backtesting.config import BacktestSpec
from app.modules.llm.provider import LLMNotConfiguredError, LLMProvider
from app.services.backtest_jobs import cost_problem
from app.services.job_runner import JobKind, fail_interrupted_jobs

RUN_REVIEW_TASK = "agents.review"
OFFLINE = "offline"
OFFLINE_MODEL = "offline-rules-1"
INTERRUPTED_MESSAGE = (
    "執行中斷：worker 在審查完成前停止。已經完成的 Setup 會保留；請重試，會從停下來的地方接著做"
)


class ReviewJobError(Exception):
    """可以直接告訴使用者的審查錯誤（訊息不含內部細節）。"""


class ReviewSetNotFoundError(LookupError):
    pass


class ReviewAlreadyRunningError(RuntimeError):
    """同一份審查正由另一個執行者執行中。"""


REVIEW_JOB = JobKind(
    model=ReviewSet,
    noun="LLM 審查",
    user_error=ReviewJobError,
    not_found=ReviewSetNotFoundError,
    already_running=ReviewAlreadyRunningError,
    interrupted_message=INTERRUPTED_MESSAGE,
)


@dataclass(frozen=True, slots=True)
class ProviderIdentity:
    """誰會回答。建立審查時就記下來；執行時的設定必須相同。"""

    provider: str
    model: str
    effort: str | None
    is_simulated: bool
    knowledge_cutoff: datetime | None
    profile: dict[str, str | int | bool | None] | None = None


def provider_identity(settings: Settings) -> ProviderIdentity:
    if settings.llm_provider == "disabled":
        raise ReviewJobError(
            "沒有啟用 LLM：請設定 LLM_PROVIDER（anthropic、ollama，或只供展示與測試的 offline）"
        )
    if settings.llm_provider == OFFLINE:
        return ProviderIdentity(OFFLINE, OFFLINE_MODEL, None, True, None)
    if settings.llm_provider == "ollama":
        try:
            profile = ollama_profile(settings)
        except LLMNotConfiguredError as exc:
            raise ReviewJobError(str(exc)) from exc
        return ProviderIdentity(
            settings.llm_provider,
            settings.llm_model,
            None,
            False,
            settings.llm_knowledge_cutoff,
            profile,
        )
    return ProviderIdentity(
        settings.llm_provider,
        settings.llm_model,
        settings.llm_effort,
        False,
        settings.llm_knowledge_cutoff,
    )


def provider_problem(record: Any, provider: LLMProvider, *, noun: str) -> str | None:
    """執行時的 LLM 與建立這個工作時記下的不同時，回傳原因。"""
    if (provider.name, provider.model) != (record.provider, record.model):
        return (
            f"這份{noun}使用 {record.provider} 的 {record.model}，但 worker 目前的設定是 "
            f"{provider.name} 的 {provider.model}；請改回原本的設定，或建立新的{noun}"
        )
    effort = getattr(provider, "effort", None)
    if effort != record.effort:
        return (
            f"這份{noun}的 effort 是 {record.effort}，但 worker 目前是 {effort}；"
            f"請改回原本的設定，或建立新的{noun}"
        )
    if provider.name == "ollama" and getattr(provider, "profile", None) != record.provider_profile:
        return f"這份{noun}的 Ollama 模型或推理設定已改變，請改回原本的設定，或建立新的{noun}"
    return None


def create_review_set(
    session: Session,
    *,
    name: str,
    spec: BacktestSpec,
    pipeline: Pipeline,
    identity: ProviderIdentity,
    max_setups: int,
    max_total_tokens: int,
    requested_by: str,
    disabled_sources: Sequence[EvidenceSource] = (),
) -> ReviewSet:
    """`ValueError` 的訊息可以直接告訴使用者。"""
    if spec.llm_reviews:
        raise ValueError("要審查的設定不可以包含 llm_reviews：先審查，再由回測引用審查的結果")
    problem = cost_problem(spec)
    if problem:
        raise ValueError(problem)
    record = ReviewSet(
        id=uuid.uuid4(),
        status=JobStatus.PENDING.value,
        name=name,
        spec=spec.to_dict(),
        spec_fingerprint=spec.fingerprint(),
        pipeline=pipeline.value,
        disabled_sources=sorted({source.value for source in disabled_sources}),
        provider=identity.provider,
        model=identity.model,
        effort=identity.effort,
        provider_profile=identity.profile,
        is_simulated=identity.is_simulated,
        knowledge_cutoff=identity.knowledge_cutoff,
        max_setups=max_setups,
        max_total_tokens=max_total_tokens,
        attempts=0,
        input_tokens=0,
        output_tokens=0,
        cache_read_tokens=0,
        cache_write_tokens=0,
        requested_by=requested_by,
    )
    session.add(record)
    session.flush()
    return record


def replay_problem(spec: BacktestSpec, record: ReviewSet) -> str | None:
    """不能使用時回傳原因。API 建立回測時與 worker 執行時都會檢查。"""
    if record.status != JobStatus.SUCCEEDED.value:
        return f"審查 {record.id} 還沒有成功完成（目前是 {record.status}）"
    if replace(spec, llm_reviews=()).fingerprint() != record.spec_fingerprint:
        return (
            f"審查 {record.id} 是針對另一份設定做的：除了 llm_reviews 之外，"
            "回測的設定必須與審查完全相同"
        )
    return None


def fail_interrupted_reviews(session: Session) -> list[uuid.UUID]:
    return fail_interrupted_jobs(session, REVIEW_JOB)
