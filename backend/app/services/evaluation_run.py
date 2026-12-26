"""LLM 評估的執行（在 worker 內以同步方式進行）。

每做完一題就 commit：呼叫 LLM 要花錢，重試從停下來的地方接著做。題庫、prompt 或工具的版本
在兩次執行之間變過就不接著做，成績不會混到不同條件下的回答。
"""

import time
import uuid
from collections.abc import Iterator
from dataclasses import asdict, dataclass, field, replace
from typing import Any

from sqlalchemy.orm import Session

from app.core.jsonable import json_safe, storable
from app.models import LlmEvaluation
from app.modules.agents.orchestrator import ReviewRecord, review_setup
from app.modules.agents.prompts import PromptBundle, load_prompts
from app.modules.agents.runner import BUDGET_EXCEEDED, RunLimits
from app.modules.agents.types import Pipeline
from app.modules.llm.provider import LLMError, LLMProvider
from app.modules.llm.types import TokenPrices
from app.modules.llm_evaluation.cases import SUITE, EvalCase
from app.modules.llm_evaluation.scoring import score_case, suite_digest, summarize
from app.modules.tool_gateway.catalog import CATALOG_VERSION
from app.services.evaluation_jobs import EVALUATION_JOB, EvaluationJobError
from app.services.job_runner import run_job
from app.services.llm_usage import add_usage, update_cost, usage_of
from app.services.review_jobs import provider_problem

STOPPED_MESSAGE = "評估超過時間上限，先停下來。做完的題目會保留；請重試，會從停下來的地方接著做"


@dataclass(frozen=True, slots=True)
class EvaluationOptions:
    time_limit_seconds: float | None = None
    limits: RunLimits = field(default_factory=RunLimits)
    prices: TokenPrices | None = None


def run_evaluation(
    session: Session,
    evaluation_id: uuid.UUID,
    *,
    provider: LLMProvider,
    options: EvaluationOptions,
    stop_errors: tuple[type[Exception], ...] = (),
) -> LlmEvaluation:
    """執行一份評估。失敗時把狀態與錯誤訊息寫回，再把例外往上拋。"""

    def execute(record: LlmEvaluation, started: float) -> None:
        try:
            _execute(session, record, provider, options, started)
        except stop_errors as exc:
            raise EvaluationJobError(STOPPED_MESSAGE) from exc
        except LLMError as exc:
            raise EvaluationJobError(f"{exc}。做完的題目會保留，修正之後可以重試") from exc

    return run_job(session, EVALUATION_JOB, evaluation_id, execute)


def _pin_versions(record: LlmEvaluation, prompts: PromptBundle) -> None:
    current = {
        "suite_digest": suite_digest(),
        "prompt_digest": prompts.digest,
        "tool_version": CATALOG_VERSION,
    }
    for column, value in current.items():
        if getattr(record, column) not in (None, value):
            raise EvaluationJobError(
                "題庫、prompt 或工具在建立這份評估之後改變了，不能接著做；請建立新的評估"
            )
        setattr(record, column, value)


def _pending(record: LlmEvaluation) -> Iterator[tuple[EvalCase, int]]:
    """還沒做的題目。先把每一題都做一次再做第二次：預算不夠時，涵蓋的題目比較多。"""
    done = {(item["case"], item["repeat"]) for item in record.results}
    for repeat in range(1, record.repeats + 1):
        for case in SUITE:
            if (case.key, repeat) not in done:
                yield case, repeat


def _result(case: EvalCase, repeat: int, review: ReviewRecord) -> dict[str, Any]:
    content = {
        "case": case.key,
        "title": case.title,
        "expected": case.expected.value,
        "repeat": repeat,
        **asdict(score_case(case, review)),
        "outcome": review.verdict.outcome.value,
        "reason": review.verdict.reason,
        "total_tokens": review.usage.total_tokens,
        "duration_ms": sum(step.duration_ms for step in review.steps),
        "steps": [
            {
                "role": step.role,
                "status": step.status.value,
                "summary": step.report.summary if step.report else None,
                "error_code": step.error_code,
                "error_detail": step.error_detail,
                "transcript": step.transcript,
            }
            for step in review.steps
        ],
        "tool_calls": [
            {
                "role": call.role,
                "tool": call.tool,
                "status": call.result.status.value,
                "arguments": call.arguments,
            }
            for call in review.tool_calls
        ],
    }
    return storable(json_safe(content))


def _stopped_by_budget(review: ReviewRecord) -> bool:
    return any(step.error_code == BUDGET_EXCEEDED for step in review.steps)


def _execute(
    session: Session,
    record: LlmEvaluation,
    provider: LLMProvider,
    options: EvaluationOptions,
    started: float,
) -> None:
    problem = provider_problem(record, provider, noun="評估")
    if problem:
        raise EvaluationJobError(problem)
    prompts = load_prompts()
    _pin_versions(record, prompts)
    session.commit()
    limit = options.time_limit_seconds
    for case, repeat in list(_pending(record)):
        if limit is not None and time.monotonic() - started >= limit:
            raise EvaluationJobError(STOPPED_MESSAGE)
        remaining = record.max_total_tokens - usage_of(record).total_tokens
        if remaining <= 0:
            break
        review = review_setup(
            case.build(),
            provider,
            prompts,
            run_id=str(uuid.uuid4()),
            pipeline=Pipeline(record.pipeline),
            limits=replace(
                options.limits,
                max_tokens_per_run=min(remaining, options.limits.max_tokens_per_run),
            ),
        )
        add_usage(record, review.usage)
        update_cost(record, options.prices)
        # 做到一半用完整份的預算：是預算不夠，不是答錯。不計分，結論會是 incomplete
        is_exhausted = usage_of(record).total_tokens >= record.max_total_tokens
        if not (is_exhausted and _stopped_by_budget(review)):
            record.results = [*record.results, _result(case, repeat, review)]
        session.commit()
    record.summary = summarize(record.results, len(SUITE) * record.repeats)
