"""審查一個 Setup：以固定的順序執行 Agent。順序由程式決定，不是由 LLM 決定。

`multi_agent`：結構、流動性 → ICT 策略、量化 → 推理 → 反證 → 風險 → 決策。
`single_agent`：一個 Agent 使用同樣的工具，作為比較的對照——多個 Agent 比較貴，要證明它值得。

任何一個 Agent 失敗就停下來，結果是 ABSTAIN（等同不交易）。
"""

from collections.abc import Mapping
from dataclasses import dataclass, replace
from enum import StrEnum
from typing import Any

from app.modules.agents.gate import Outcome, Verdict, critic_verdict, judge
from app.modules.agents.prompts import PromptBundle
from app.modules.agents.reports import AgentReport
from app.modules.agents.runner import AgentRunner, AgentStep, RunLimits, RunMeter, StepStatus
from app.modules.llm.provider import LLMProvider
from app.modules.llm.types import Usage
from app.modules.tool_gateway.catalog import build_gateway
from app.modules.tool_gateway.context import ReviewContext
from app.modules.tool_gateway.types import ToolBudget, ToolCallRecord

RULE_STAGE = frozenset({"setup_rules", "market_conditions", "risk_reward", "stop_loss"})


class Pipeline(StrEnum):
    MULTI_AGENT = "multi_agent"
    SINGLE_AGENT = "single_agent"


class RunState(StrEnum):
    CREATED = "created"
    CONTEXT_READY = "context_ready"
    ANALYZING = "analyzing"
    CRITIQUING = "critiquing"
    RISK_CHECK = "risk_check"
    DECIDED = "decided"
    ABSTAINED = "abstained"


_ANALYSTS: Mapping[str, tuple[str, ...]] = {
    # 角色 → 它可以看到哪些角色的報告。前兩個彼此獨立；反證的 Agent 看得到推理的結論，
    # 但 prompt 要求它先檢查原始的證據
    "market_structure": (),
    "liquidity": (),
    "ict_strategy": ("market_structure", "liquidity"),
    "quantitative": ("ict_strategy",),
    "reasoning": ("market_structure", "liquidity", "ict_strategy", "quantitative"),
    "critic": ("reasoning", "ict_strategy"),
    "risk": ("reasoning", "critic"),
    "decision": ("reasoning", "quantitative", "critic", "risk"),
}
_SEQUENCES: Mapping[Pipeline, Mapping[str, tuple[str, ...]]] = {
    Pipeline.MULTI_AGENT: _ANALYSTS,
    Pipeline.SINGLE_AGENT: {"single_agent": ()},
}
_STATES = {"critic": RunState.CRITIQUING, "risk": RunState.RISK_CHECK}


@dataclass(frozen=True, slots=True)
class ReviewRecord:
    """一次審查的完整紀錄。"""

    run_id: str
    verdict: Verdict
    states: tuple[RunState, ...]
    steps: tuple[AgentStep, ...]
    tool_calls: tuple[ToolCallRecord, ...]
    usage: Usage
    run_context: Mapping[str, Any]

    @property
    def is_skipped(self) -> bool:
        """規則階段就不會通過，所以沒有呼叫 LLM。"""
        return not self.steps


def _rule_problem(context: ReviewContext) -> Verdict | None:
    """規則階段就不會通過的 Setup 不需要花錢問 LLM：回測時一樣會被同一條規則擋下。"""
    decision = context.preview()
    if decision.reason not in RULE_STAGE:
        return None
    return Verdict(Outcome.REJECT, f"rules:{decision.reason}", decision.checks[-1].detail)


def review_setup(
    context: ReviewContext,
    provider: LLMProvider,
    prompts: PromptBundle,
    *,
    run_id: str,
    pipeline: Pipeline,
    limits: RunLimits | None = None,
    tool_budget: ToolBudget | None = None,
) -> ReviewRecord:
    used = limits or RunLimits()
    run_context = {"run_id": run_id, "mode": "historical_research", **context.brief()}
    record = ReviewRecord(
        run_id=run_id,
        verdict=Verdict(Outcome.ABSTAIN, "not_started", "審查還沒有開始"),
        states=(RunState.CREATED, RunState.CONTEXT_READY),
        steps=(),
        tool_calls=(),
        usage=Usage(),
        run_context=run_context,
    )
    problem = _rule_problem(context)
    if problem is not None:
        return replace(record, verdict=problem, states=(*record.states, RunState.DECIDED))

    gateway = build_gateway(context, run_id=run_id, budget=tool_budget)
    meter = RunMeter(used)
    runner = AgentRunner(
        provider,
        prompts,
        gateway,
        meter,
        run_id=run_id,
        as_of=context.as_of,
        run_context=run_context,
    )
    reports: dict[str, AgentReport] = {}
    steps: list[AgentStep] = []
    states = [*record.states]
    verdict: Verdict | None = None
    for role, visible in _SEQUENCES[pipeline].items():
        state = _STATES.get(role, states[-1] if role == "decision" else RunState.ANALYZING)
        if states[-1] is not state:
            states.append(state)
        step = runner.run(role, [reports[name] for name in visible if name in reports])
        steps.append(step)
        if step.status is StepStatus.FAILED or step.report is None:
            code = step.error_code or "failed"
            detail = step.error_detail or "Agent 沒有產生可以使用的報告"
            verdict = Verdict(Outcome.ABSTAIN, f"{role}:{code}", detail)
            break
        reports[role] = step.report
        verdict = critic_verdict(step.report)
        if verdict is not None:
            break
    if verdict is None:
        verdict = judge(steps[-1].report, context.signal.setup, gateway)  # type: ignore[arg-type]
    is_abstained = verdict.outcome is Outcome.ABSTAIN
    states.append(RunState.ABSTAINED if is_abstained else RunState.DECIDED)
    return replace(
        record,
        verdict=verdict,
        states=tuple(states),
        steps=tuple(steps),
        tool_calls=gateway.records,
        usage=meter.usage,
    )
