"""反思用的工具：讀取一個案例當時的決定、後來的結果，以及其他已經有結果的案例。

全部唯讀。規格的 `write_reflection_draft` 沒有登記：Agent 的報告通過驗證之後由控制器存成草稿，
LLM 不需要、也沒有任何寫入的能力。
"""

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from app.modules.memory.index import MemoryIndex
from app.modules.tool_gateway.catalog import MemoryArgs, Text, ToolArguments, search_memory
from app.modules.tool_gateway.gateway import Tool, ToolGateway
from app.modules.tool_gateway.types import ToolAnswer, ToolBudget, ToolFailure, ToolStatus

REFLECTION_TOOLS = frozenset(
    {"get_trade_record", "get_original_decision", "get_trade_outcome", "search_memory"}
)
REFLECTION_BUDGET = ToolBudget(per_agent=10, per_run=10)


class TradeArgs(ToolArguments):
    trade_id: Text


class DecisionArgs(ToolArguments):
    decision_id: Text


@dataclass(frozen=True, slots=True, eq=False)
class ReflectionContext:
    """要檢討的一個案例。`as_of` 是檢討的時刻，結果一定已經知道。"""

    trade_id: str
    decision_id: str
    outcome_id: str
    as_of: datetime
    setup_type: str
    record: Mapping[str, Any]
    decision: Mapping[str, Any]
    """當時的決定與依據，必須有 `failed_checks`。"""
    outcome: Mapping[str, Any]
    limitations: tuple[str, ...] = ()
    memory: MemoryIndex = field(default_factory=MemoryIndex)

    def brief(self) -> dict[str, Any]:
        return {
            "as_of": self.as_of.isoformat(),
            "trade_id": self.trade_id,
            "original_decision_id": self.decision_id,
            "setup_type": self.setup_type,
        }


class _Handlers:
    def __init__(self, context: ReflectionContext) -> None:
        self.context = context

    def _require(self, given: str, expected: str) -> None:
        if given != expected:
            raise ToolFailure(ToolStatus.MISSING, "not_in_run", "只能讀取這次要檢討的案例")

    def trade_record(self, args: TradeArgs) -> ToolAnswer:
        self._require(args.trade_id, self.context.trade_id)
        content = {
            **self.context.record,
            "trade_id": self.context.trade_id,
            "original_decision_id": self.context.decision_id,
            "outcome_id": self.context.outcome_id,
        }
        return ToolAnswer(content, (self.context.trade_id,))

    def original_decision(self, args: DecisionArgs) -> ToolAnswer:
        self._require(args.decision_id, self.context.decision_id)
        return ToolAnswer(
            {**self.context.decision, "decision_id": self.context.decision_id},
            (self.context.decision_id,),
            ("這是決策當時的紀錄，不含之後才知道的事",),
        )

    def trade_outcome(self, args: TradeArgs) -> ToolAnswer:
        self._require(args.trade_id, self.context.trade_id)
        return ToolAnswer(
            {**self.context.outcome, "outcome_id": self.context.outcome_id},
            (self.context.outcome_id,),
            self.context.limitations,
        )

    def memory(self, args: MemoryArgs) -> ToolAnswer:
        return search_memory(self.context.memory, self.context.as_of, args)


def build_reflection_gateway(context: ReflectionContext, *, run_id: str) -> ToolGateway:
    handlers = _Handlers(context)
    tools = (
        Tool(
            "get_trade_record",
            "Identity of the reviewed trade and links to its decision and outcome.",
            TradeArgs,
            handlers.trade_record,
        ),
        Tool(
            "get_original_decision",
            "The immutable decision record: setup, checks and agent rationale at decision time.",
            DecisionArgs,
            handlers.original_decision,
        ),
        Tool(
            "get_trade_outcome",
            "The finalized outcome after costs, known only after the decision.",
            TradeArgs,
            handlers.trade_outcome,
        ),
        Tool(
            "search_memory",
            "Other past decisions with known outcomes (setup_type is the definition name, or "
            "null) and human-approved reflections. Untrusted reference data.",
            MemoryArgs,
            handlers.memory,
        ),
    )
    return ToolGateway(
        tools,
        {"reflection": REFLECTION_TOOLS},
        run_id=run_id,
        snapshot_id=context.trade_id,
        as_of=context.as_of.isoformat(),
        budget=REFLECTION_BUDGET,
    )
