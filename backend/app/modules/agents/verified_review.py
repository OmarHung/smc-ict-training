"""Application outcomes for findings that do not require a model judgment."""

import math
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from app.modules.agents.local_multi_agent import ground_role_numbers
from app.modules.agents.reports import (
    AgentReport,
    Claim,
    CriticPayload,
    CriticReport,
    DecisionPayload,
    DecisionReport,
    MarketStructurePayload,
    MarketStructureReport,
    Objection,
    QuantitativePayload,
    QuantitativeReport,
    SupportedDecisionIntent,
)
from app.modules.agents.review_evidence import LocalReviewPolicy
from app.modules.agents.types import Outcome, Verdict
from app.modules.llm.types import ReviewEvidence
from app.modules.tool_gateway.catalog import entry_plan_id
from app.modules.tool_gateway.context import ReviewContext
from app.modules.tool_gateway.gateway import ToolGateway
from app.modules.tool_gateway.types import ToolResult, ToolStatus


@dataclass(frozen=True, slots=True)
class VerifiedOutcome:
    report: AgentReport
    verdict: Verdict
    error_code: str | None = None


_DEFECTS = {
    "risk_preview_not_passed": "風險預覽未通過。",
    "nonpositive_target_net_reward": "目標扣除成本後的淨報酬不為正。",
    "nonpositive_mature_history": "成熟且符合候選條件的歷史樣本平均淨 R 不為正。",
}


def _envelope(context: ReviewContext, run_id: str) -> dict[str, Any]:
    return {
        "schema_version": "agent-report-v1",
        "run_id": run_id,
        "as_of": context.as_of,
        "claims": [],
        "conflicts": [],
    }


def market_outcome(
    context: ReviewContext, gateway: ToolGateway, run_id: str
) -> VerifiedOutcome | None:
    trigger = context.signal.setup.timeframe.value
    result = next(
        (
            call.result
            for call in gateway.records
            if call.role == "market_structure"
            and call.tool == "get_market_snapshot"
            and call.arguments.get("timeframes") == [trigger]
        ),
        None,
    )
    if result is not None and result.is_ok:
        frame = (result.data or {}).get("timeframes", {}).get(trigger)
        if frame and frame.get("bars"):
            return None
        expected_gap = frame is not None
    else:
        expected_gap = (
            result is not None
            and result.status is ToolStatus.MISSING
            and (result.error or {}).get("code") == "timeframe_missing"
        )
    code = "missing_trigger_market_data" if expected_gap else "market_snapshot_unavailable"
    detail = f"{trigger} 觸發週期缺少已收盤行情。" if expected_gap else "無法驗證觸發週期行情。"
    report = MarketStructureReport(
        **_envelope(context, run_id),
        role="market_structure",
        status="insufficient_data" if expected_gap else "error",
        summary=detail,
        unknowns=[detail],
        tool_result_ids=[result.result_id] if result and result.is_ok else [],
        payload=MarketStructurePayload(timeframes=[], htf_bias="unknown", alignment="unknown"),
    )
    outcome = Outcome.WAIT if expected_gap else Outcome.ABSTAIN
    return VerifiedOutcome(
        report, Verdict(outcome, f"evidence:{code}", detail), None if expected_gap else code
    )


def _latest(gateway: ToolGateway, tool: str) -> ToolResult | None:
    return next((call.result for call in reversed(gateway.records) if call.tool == tool), None)


def trusted_statistics(context: ReviewContext, gateway: ToolGateway) -> ToolResult | None:
    """Match the statistics to the candidate, leaving configured predictors to their own checks."""
    result = _latest(gateway, "get_setup_statistics")
    if context.predictors or result is None or not result.is_ok or result.data is None:
        return None
    stats = result.data
    setup = context.signal.setup
    if (
        stats.get("setup_type") == setup.definition
        and stats.get("direction") == setup.direction.value
    ):
        return result
    return None


def quantitative_availability(report: AgentReport, statistics: ToolResult) -> AgentReport:
    """A valid, successful statistics result remains available even when performance is poor."""
    payload = report.payload
    if report.status != "error" or not isinstance(payload, QuantitativePayload):
        return report
    summary = "已取得並核對候選 Setup 的成熟統計。數據表現與可靠度請見工具引用。"
    return report.model_copy(
        update={
            "status": "ok",
            "summary": summary,
            "claims": [],
            "conflicts": [],
            "unknowns": [],
            "tool_result_ids": [statistics.result_id],
            "payload": payload.model_copy(
                update={
                    "reliability": "limited",
                    "warnings": ["統計為歷史假設性結果。"],
                }
            ),
        }
    )


def empty_history_report(
    context: ReviewContext,
    gateway: ToolGateway,
    run_id: str,
    evidence: tuple[ReviewEvidence, ...],
) -> AgentReport | None:
    result = trusted_statistics(context, gateway)
    setup = context.signal.setup
    if result is None or result.data is None:
        return None
    stats = result.data
    if stats.get("sample_count") != 0 or stats.get("filled_count") != 0:
        return None
    summary = "查無符合候選 Setup 的成熟歷史樣本。"
    report = QuantitativeReport(
        **_envelope(context, run_id),
        role="quantitative",
        status="insufficient_data",
        summary=summary,
        unknowns=["歷史成交比例、勝率與平均淨 R 無法估計。"],
        tool_result_ids=[result.result_id],
        payload=QuantitativePayload(
            estimates=[], comparison_refs=[], reliability="insufficient", warnings=[summary]
        ),
    )
    if setup.setup_id in gateway.evidence:
        return ground_role_numbers(report, evidence, setup.setup_id, gateway)
    return report


def verified_checks(gateway: ToolGateway, policy: LocalReviewPolicy) -> dict[str, Any]:
    preview = _latest(gateway, "risk_preview")
    data = (preview.data or {}) if preview and preview.is_ok else {}
    return {
        "risk_preview_eligible": data.get("is_eligible"),
        "risk_preview_reason": data.get("reason"),
        "evaluated_rules": {item["name"]: item["passed"] for item in data.get("checks", [])},
        "blockers": list(policy.blockers),
        **policy.verified_numbers,
    }


def _positive(value: Any) -> bool:
    return type(value) in (int, float) and math.isfinite(value) and value > 0


def decision_brief(
    context: ReviewContext, gateway: ToolGateway, policy: LocalReviewPolicy
) -> dict[str, Any]:
    """Separate active rules and validated statistical support from analyst opinions."""
    setup = context.signal.setup
    definition = next(
        (item for item in context.spec.definitions if item.name == setup.definition), None
    )
    setup_result = _latest(gateway, "get_setups")
    risk = _latest(gateway, "risk_preview")
    statistics = _latest(gateway, "get_setup_statistics")
    candidates = (
        (setup_result.data or {}).get("setups", []) if setup_result and setup_result.is_ok else []
    )
    candidate = next((row for row in candidates if row["setup_id"] == setup.setup_id), {})
    risk_data = (risk.data or {}) if risk and risk.is_ok else {}
    stats = (statistics.data or {}) if statistics and statistics.is_ok else {}
    interval = stats.get("expected_net_r_interval") or {}
    plan_id = entry_plan_id(setup.setup_id)
    usable_plan = (
        definition is not None
        and bool(candidate)
        and candidate["status"] == "valid"
        and candidate["invalidated_at"] is None
        and context.as_of < setup.expires_at
        and candidate.get("entry_plan", {}).get("entry_plan_id") == plan_id
        and risk_data.get("is_eligible") is True
        and risk_data.get("setup_id") == setup.setup_id
        and bool(risk_data.get("risk_preview_id"))
        and not policy.blockers
    )
    positive_history = (
        stats.get("setup_type") == setup.definition
        and stats.get("direction") == setup.direction.value
        and stats.get("is_small_sample") is False
        and stats.get("costs_included") is True
        and _positive(stats.get("expected_net_r"))
        and _positive(interval.get("low"))
        and _positive(risk_data.get("net_reward_risk"))
    )
    condition_results = candidate.get("conditions", {})
    return {
        "proposal_support": (
            "supported"
            if usable_plan and positive_history
            else "limited"
            if usable_plan
            else "unavailable"
        ),
        "setup_direction": setup.direction.value.upper(),
        "required_conditions": {
            name: condition_results.get(name)
            for name in (definition.required if definition else ())
        },
        "optional_conditions": {
            name: condition_results.get(name)
            for name in (definition.optional if definition else ())
        },
        "session_filter": context.spec.decision.filters.to_dict()["sessions"],
        "setup_htf_bias": candidate.get("htf_bias"),
        "historical_sample_simulated": stats.get("is_hypothetical"),
        "filled_count": stats.get("filled_count"),
        "expected_net_r": stats.get("expected_net_r"),
        "net_r_interval_low": interval.get("low"),
        "statistics_result_id": statistics.result_id if stats and statistics else None,
        "candidate_references": (
            {
                "setup_id": setup.setup_id,
                "entry_plan_id": plan_id,
                "risk_preview_id": risk_data["risk_preview_id"],
                "expires_at": setup.expires_at.isoformat(),
            }
            if usable_plan
            else {}
        ),
    }


def supported_decision_report(
    intent: SupportedDecisionIntent,
    brief: dict[str, Any],
    *,
    run_id: str,
    as_of: datetime,
) -> DecisionReport:
    """Bind the model's explicit choice to the verified plan without changing that choice."""
    proposes = intent.action != "ABSTAIN"
    refs = brief["candidate_references"]
    return DecisionReport(
        schema_version="agent-report-v1",
        role="decision",
        run_id=run_id,
        as_of=as_of,
        status="ok" if proposes else "abstain",
        summary=intent.rationale,
        claims=[
            Claim(
                claim=intent.rationale,
                kind="inference",
                evidence_ids=intent.evidence_ids,
                limitations=[],
            )
        ],
        conflicts=intent.concerns,
        unknowns=[],
        tool_result_ids=[],
        payload=DecisionPayload(
            decision=intent.action if proposes else "WAIT",
            setup_id=refs["setup_id"],
            hypothesis_id=None,
            entry_plan_id=refs["entry_plan_id"] if proposes else None,
            risk_preview_id=refs["risk_preview_id"] if proposes else None,
            confidence_kind="qualitative",
            prediction_result_id=None,
            expires_at=refs["expires_at"] if proposes else None,
            reason_codes=[
                "supported_conditional_proposal" if proposes else "discretionary_abstention"
            ],
            invalidation_conditions=[],
            required_next_events=intent.concerns if not proposes else [],
        ),
    )


def critic_outcome(
    context: ReviewContext, gateway: ToolGateway, policy: LocalReviewPolicy, run_id: str
) -> VerifiedOutcome | None:
    risk = _latest(gateway, "risk_preview")
    stats = _latest(gateway, "get_setup_statistics")
    if (
        not (
            risk
            and risk.is_ok
            and (risk.data or {}).get("setup_id") == context.signal.setup.setup_id
        )
        or not (stats and stats.is_ok)
        or any(code not in _DEFECTS for code in policy.blockers)
    ):
        detail = "無法驗證候選的風險預覽或歷史統計。"
        report = CriticReport(
            **_envelope(context, run_id),
            role="critic",
            status="error",
            summary=detail,
            unknowns=[detail],
            tool_result_ids=[],
            payload=CriticPayload(
                verdict="caution", objections=[], alternative_hypothesis_ids=[], required_checks=[]
            ),
        )
        return VerifiedOutcome(
            report,
            Verdict(Outcome.ABSTAIN, "evidence:required_tool_unavailable", detail),
            "required_tool_unavailable",
        )
    if not policy.blockers:
        return None
    objections = [
        Objection(
            severity="blocking",
            description=_DEFECTS[code],
            evidence_ids=[
                stats.result_id if code == "nonpositive_mature_history" else risk.result_id
            ],
            resolution="重新檢查最新的可用行情、風險預覽與成熟樣本。",
        )
        for code in policy.blockers
    ]
    detail = " ".join(item.description for item in objections)
    report = CriticReport(
        **_envelope(context, run_id),
        role="critic",
        status="ok",
        summary=detail,
        unknowns=[],
        tool_result_ids=list(
            dict.fromkeys(ref for item in objections for ref in item.evidence_ids)
        ),
        payload=CriticPayload(
            verdict="block",
            objections=objections,
            alternative_hypothesis_ids=[],
            required_checks=[],
        ),
    )
    return VerifiedOutcome(
        report, Verdict(Outcome.REJECT, f"evidence:{policy.blockers[0]}", detail)
    )
