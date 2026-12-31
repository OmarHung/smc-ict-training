"""審查一個 Setup：以固定的順序執行 Agent。順序由程式決定，不是由 LLM 決定。

`multi_agent`：結構、流動性 → ICT 策略、量化 → 推理 → 反證 → 風險 → 決策。
`single_agent`：一個 Agent 使用同樣的工具，作為比較的對照——多個 Agent 比較貴，要證明它值得。

任何一個 Agent 失敗就停下來，結果是 ABSTAIN（等同不交易）。
"""

from collections.abc import Mapping
from dataclasses import dataclass, replace
from typing import Any

from app.modules.agents.gate import critic_verdict, judge
from app.modules.agents.local_multi_agent import collect_role_evidence
from app.modules.agents.prompts import PromptBundle
from app.modules.agents.reports import AgentReport
from app.modules.agents.review_evidence import (
    collect_review_evidence,
    ground_local_report,
    local_review_policy,
)
from app.modules.agents.runner import AgentRunner, AgentStep, RunLimits, RunMeter, StepStatus
from app.modules.agents.types import Outcome, Pipeline, RunState, Verdict
from app.modules.agents.verified_review import (
    critic_outcome,
    decision_brief,
    empty_history_report,
    market_outcome,
    trusted_statistics,
    verified_checks,
)
from app.modules.llm.provider import LLMProvider
from app.modules.llm.types import REVIEW_EVIDENCE_VERSION, Usage
from app.modules.tool_gateway.catalog import build_gateway
from app.modules.tool_gateway.context import ReviewContext
from app.modules.tool_gateway.types import ToolBudget, ToolCallRecord

# 一個 Agent 要做全部角色的事，額度比單一角色多
SINGLE_AGENT_BUDGET = ToolBudget(per_agent=16, per_run=16)
RULE_STAGE = frozenset({"setup_rules", "market_conditions", "risk_reward", "stop_loss"})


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
    evidence_version = getattr(provider, "review_evidence_version", None)
    with_evidence = pipeline is Pipeline.SINGLE_AGENT and bool(evidence_version)
    multi_context = (
        getattr(provider, "multi_agent_context", None) if pipeline is Pipeline.MULTI_AGENT else None
    )
    bounded_multi = multi_context in {
        "bounded-v2",
        "bounded-v3",
        "bounded-v4",
        "bounded-v5",
        "bounded-v6",
    }
    verified_multi = multi_context in {"bounded-v3", "bounded-v4", "bounded-v5", "bounded-v6"}
    if with_evidence:
        run_context["review_evidence"] = evidence_version
    if bounded_multi:
        run_context["multi_agent_context"] = multi_context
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

    default = SINGLE_AGENT_BUDGET if pipeline is Pipeline.SINGLE_AGENT else ToolBudget()
    gateway = build_gateway(context, run_id=run_id, budget=tool_budget or default)
    meter = RunMeter(used)
    evidence = collect_review_evidence(context, gateway) if with_evidence else ()
    policy = (
        local_review_policy(context, gateway)
        if with_evidence and evidence_version in ("snapshot-v3", REVIEW_EVIDENCE_VERSION)
        else None
    )
    reports: dict[str, AgentReport] = {}
    steps: list[AgentStep] = []
    states = [*record.states]
    verdict: Verdict | None = None
    prefetched_risk = ()
    for role, visible in _SEQUENCES[pipeline].items():
        state = _STATES.get(role, states[-1] if role == "decision" else RunState.ANALYZING)
        if states[-1] is not state:
            states.append(state)
        if prefetched_risk and role == "risk":
            role_evidence = prefetched_risk
        else:
            role_evidence = (
                collect_role_evidence(role, context, gateway) if bounded_multi else evidence
            )
        verified = None
        if verified_multi and role == "market_structure":
            verified = market_outcome(context, gateway, run_id)
        if verified_multi and role == "critic":
            prefetched_risk = collect_role_evidence("risk", context, gateway)
            policy = local_review_policy(context, gateway)
            run_context["verified_checks"] = verified_checks(gateway, policy)
            verified = critic_outcome(context, gateway, policy, run_id)
        if bounded_multi and role == "decision":
            policy = local_review_policy(context, gateway)
            if multi_context == "bounded-v6":
                brief = decision_brief(context, gateway, policy)
                run_context["decision_brief"] = brief
                if brief["proposal_support"] == "unavailable":
                    policy = replace(
                        policy,
                        blockers=(*policy.blockers, "unverified_candidate_plan"),
                        allowed_decisions=("WAIT", "REJECT"),
                    )
        if policy is not None:
            run_context["local_review_policy"] = {
                "allowed_decisions": list(policy.allowed_decisions),
                "blockers": list(policy.blockers),
            }
        statistics_source = (
            trusted_statistics(context, gateway)
            if multi_context in {"bounded-v5", "bounded-v6"} and role == "quantitative"
            else None
        )
        if statistics_source and all(
            item.result_id != statistics_source.result_id for item in role_evidence
        ):
            statistics_source = None
        runner = AgentRunner(
            provider,
            prompts,
            gateway,
            meter,
            run_id=run_id,
            as_of=context.as_of,
            run_context=run_context,
            review_evidence=role_evidence,
            local_decisions=(
                policy.allowed_decisions if policy and role in {"decision", "single_agent"} else ()
            ),
            bounded_context=bounded_multi,
            verified_review=verified_multi,
            statistics_source=statistics_source,
        )
        if verified is not None:
            steps.append(runner.record_verified(verified.report, error_code=verified.error_code))
            verdict = verified.verdict
            break
        history_gap = (
            empty_history_report(context, gateway, run_id, role_evidence)
            if multi_context in {"bounded-v4", "bounded-v5", "bounded-v6"}
            and role == "quantitative"
            else None
        )
        step = (
            runner.record_verified(history_gap)
            if history_gap is not None
            else runner.run(role, [reports[name] for name in visible if name in reports])
        )
        if (
            policy is not None
            and (bounded_multi or evidence_version == REVIEW_EVIDENCE_VERSION)
            and role in {"decision", "single_agent"}
            and step.status is not StepStatus.FAILED
            and step.report is not None
        ):
            step = replace(step, report=ground_local_report(step.report, policy))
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
        verdict = judge(
            steps[-1].report,  # type: ignore[arg-type]
            context.signal.setup,
            gateway,
            evidence_blockers=policy.blockers if policy else (),
        )
    is_abstained = verdict.outcome is Outcome.ABSTAIN
    states.append(RunState.ABSTAINED if is_abstained else RunState.DECIDED)
    return replace(
        record,
        verdict=verdict,
        states=tuple(states),
        steps=tuple(steps),
        tool_calls=gateway.records,
        usage=meter.usage,
        run_context=(
            {**run_context, "verified_numbers": policy.verified_numbers} if policy else run_context
        ),
    )
