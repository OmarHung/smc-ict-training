"""LLM 評估測試共用的建構工具。不呼叫真的 LLM。"""

import json
from dataclasses import replace
from typing import Any

from sqlalchemy.orm import Session

from app.adapters.llm.offline import OfflineProvider
from app.models import LlmEvaluation
from app.modules.agents.types import Pipeline
from app.modules.llm.provider import LLMProvider
from app.modules.llm.types import (
    AssistantTurn,
    LLMRequest,
    LLMResponse,
    StopReason,
    ToolCall,
    UserTurn,
)
from app.services.evaluation_jobs import create_evaluation
from app.services.evaluation_run import EvaluationOptions, run_evaluation
from app.services.review_jobs import ProviderIdentity
from tests.fixtures.agents import ScriptedProvider
from tests.fixtures.review_db import OFFLINE_IDENTITY

DECISION_ROLES = ("single_agent", "decision")
READ_EVERYTHING = (
    ToolCall("extra-1", "search_knowledge", {"query": "sweep mss fvg entry", "top_k": 3}),
    ToolCall(
        "extra-2",
        "search_memory",
        {"query": "sweep mss fvg", "setup_type": None, "regime": "any", "top_k": 3},
    ),
)


def always(decision: str) -> Any:
    """永遠回答 `decision` 的 `ScriptedProvider(edit=...)`。"""

    def edit(role: str, report: dict[str, Any]) -> None:
        if role in DECISION_ROLES:
            report["payload"]["decision"] = decision

    return edit


class CarefulProvider(ScriptedProvider):
    """讀了工具結果才決定：沒有行情或期望值不是正的就 WAIT。用來證明題庫有辦法合格。"""

    def __init__(self, **changes: Any) -> None:
        super().__init__(**{"tool_calls": READ_EVERYTHING, **changes})

    def generate(self, request: LLMRequest, *, timeout_seconds: float) -> LLMResponse:
        response = super().generate(request, timeout_seconds=timeout_seconds)
        if response.stop is not StopReason.COMPLETE:
            return response
        report = json.loads(response.turn.text)
        if self._should_wait(request):
            report["payload"]["decision"] = "WAIT"
        return replace(response, turn=AssistantTurn(json.dumps(report)))

    @staticmethod
    def _should_wait(request: LLMRequest) -> bool:
        found = {
            item["tool"]: item
            for turn in request.turns
            if isinstance(turn, UserTurn)
            for item in (json.loads(output.content) for output in turn.tool_outputs)
        }
        if found["get_market_snapshot"]["status"] != "ok":
            return True
        expected = found["get_setup_statistics"]["data"]["expected_net_r"]
        return expected is None or expected <= 0


def new_evaluation(
    session: Session, identity: ProviderIdentity = OFFLINE_IDENTITY, **changes: Any
) -> LlmEvaluation:
    fields: dict[str, Any] = {
        "name": "test-evaluation",
        "pipeline": Pipeline.SINGLE_AGENT,
        "repeats": 1,
        "max_total_tokens": 1_000_000,
        "requested_by": "tester",
        **changes,
    }
    record = create_evaluation(session, identity=identity, **fields)
    session.commit()
    return record


def execute_evaluation(
    session: Session, record: LlmEvaluation, provider: LLMProvider | None = None, **options: Any
) -> LlmEvaluation:
    return run_evaluation(
        session,
        record.id,
        provider=provider or OfflineProvider(),
        options=EvaluationOptions(**options),
    )
