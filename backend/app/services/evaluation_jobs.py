"""LLM 評估工作：建立，以及它的各種錯誤。API 與 worker 共用，不載入 LLM 的 SDK。"""

import uuid

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.jobs import JobStatus
from app.models import LlmEvaluation
from app.modules.agents.types import Pipeline
from app.modules.llm_evaluation.cases import SUITE_VERSION
from app.modules.llm_evaluation.scoring import suite_digest
from app.services.job_runner import JobKind, fail_interrupted_jobs
from app.services.review_jobs import ProviderIdentity

RUN_EVALUATION_TASK = "agents.evaluate"
MAX_REPEATS = 5


class EvaluationJobError(Exception):
    """可以直接告訴使用者的評估錯誤（訊息不含內部細節）。"""


class EvaluationNotFoundError(LookupError):
    pass


class EvaluationAlreadyRunningError(RuntimeError):
    """同一份評估正由另一個執行者執行中。"""


EVALUATION_JOB = JobKind(
    model=LlmEvaluation,
    noun="LLM 評估",
    user_error=EvaluationJobError,
    not_found=EvaluationNotFoundError,
    already_running=EvaluationAlreadyRunningError,
    interrupted_message=(
        "執行中斷：worker 在評估完成前停止。做完的題目會保留；請重試，會從停下來的地方接著做"
    ),
)


def active_evaluations(session: Session) -> int:
    active = (JobStatus.PENDING.value, JobStatus.RUNNING.value)
    stmt = select(func.count()).select_from(LlmEvaluation).where(LlmEvaluation.status.in_(active))
    return session.scalar(stmt) or 0


def create_evaluation(
    session: Session,
    *,
    name: str,
    pipeline: Pipeline,
    repeats: int,
    max_total_tokens: int,
    identity: ProviderIdentity,
    requested_by: str,
) -> LlmEvaluation:
    record = LlmEvaluation(
        id=uuid.uuid4(),
        name=name,
        pipeline=pipeline.value,
        repeats=repeats,
        max_total_tokens=max_total_tokens,
        provider=identity.provider,
        model=identity.model,
        effort=identity.effort,
        provider_profile=identity.profile,
        is_simulated=identity.is_simulated,
        suite_version=SUITE_VERSION,
        suite_digest=suite_digest(),
        results=[],
        status=JobStatus.PENDING.value,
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


def fail_interrupted_evaluations(session: Session) -> list[uuid.UUID]:
    return fail_interrupted_jobs(session, EVALUATION_JOB)
