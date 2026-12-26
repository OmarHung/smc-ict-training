"""驗證 Agent 的報告。格式正確不代表內容可信：引用要存在，數字要與工具的結果相同。"""

import math
from collections.abc import Iterable, Mapping
from datetime import datetime
from typing import Any

from pydantic import ValidationError

from app.modules.agents.reports import (
    REPORTS,
    AgentReport,
    DecisionPayload,
    Estimate,
    QuantitativePayload,
    ReflectionPayload,
    RiskPayload,
)
from app.modules.tool_gateway.gateway import ToolGateway

RELATIVE_TOLERANCE = 1e-6
ABSOLUTE_TOLERANCE = 1e-9
MAX_PROBLEMS = 8
_NEEDS_EVIDENCE = frozenset({"observed", "rule_derived", "statistical"})
_ESTIMATE_NUMBERS = (
    "fill_probability",
    "tp_probability_given_fill",
    "sl_probability_given_fill",
    "timeout_probability_given_fill",
    "expected_net_r",
)


class ReportRejected(Exception):
    """報告沒有通過驗證。`problems` 會送回給 Agent，讓它有一次修正的機會。"""

    def __init__(self, code: str, problems: Iterable[str]) -> None:
        self.code = code
        self.problems = tuple(problems)[:MAX_PROBLEMS]
        super().__init__("；".join(self.problems))


def parse_report(role: str, text: str) -> AgentReport:
    try:
        return REPORTS[role].model_validate_json(text)
    except ValidationError as exc:
        problems = [
            f"{'.'.join(str(part) for part in item['loc']) or '(report)'}: {item['msg']}"
            for item in exc.errors(include_input=False)
        ]
        raise ReportRejected("invalid_schema", problems) from exc


def _numbers(value: Any) -> Iterable[float]:
    if isinstance(value, bool):
        return
    if isinstance(value, int | float):
        yield float(value)
    elif isinstance(value, Mapping):
        for item in value.values():
            yield from _numbers(item)
    elif isinstance(value, list | tuple):
        for item in value:
            yield from _numbers(item)


def _matches(value: float, allowed: Iterable[float]) -> bool:
    return any(
        math.isclose(value, item, rel_tol=RELATIVE_TOLERANCE, abs_tol=ABSOLUTE_TOLERANCE)
        for item in allowed
    )


def _estimate_problems(item: Estimate, gateway: ToolGateway) -> Iterable[str]:
    results = (
        gateway.result(item.statistics_result_id, "get_setup_statistics"),
        gateway.result(item.prediction_result_id, "predict_setup"),
    )
    allowed = [number for found in results if found for number in _numbers(found.data)]
    stated = {name: getattr(item, name) for name in _ESTIMATE_NUMBERS}
    if item.interval is not None:
        stated |= {"interval.low": item.interval.low, "interval.high": item.interval.high}
    if item.sample_count:
        stated["sample_count"] = float(item.sample_count)
    for name, value in stated.items():
        if value is not None and not _matches(value, allowed):
            yield f"{name} does not match any value in the referenced tool results"
    if item.calibration_status == "calibrated" and results[1] is None:
        yield "calibration_status is calibrated without a prediction result"


def _risk_problems(payload: RiskPayload, gateway: ToolGateway) -> Iterable[str]:
    preview = eligible_preview(gateway, payload.risk_preview_id, needs_eligible=False)
    allowed = [] if preview is None else list(_numbers(preview))
    for name in ("approved_preview_quantity", "max_estimated_loss"):
        value = getattr(payload, name)
        if value is not None and not _matches(value, allowed):
            yield f"{name} does not match the risk_preview result"
    if payload.status == "pass" and (preview is None or not preview["is_eligible"]):
        yield "status is pass but there is no eligible risk_preview result"


def _reflection_problems(payload: ReflectionPayload, gateway: ToolGateway) -> Iterable[str]:
    """遵守規則與否是程式記錄下來的事實，不由模型判斷；虧損本身不是違規。"""
    decision = _record_of(gateway, "get_original_decision")
    if decision is None or _record_of(gateway, "get_trade_outcome") is None:
        yield "read get_original_decision and get_trade_outcome before writing the reflection"
        return
    if payload.assessment == "rule_violation" and not decision["failed_checks"]:
        yield "assessment is rule_violation but every recorded check passed"


def _record_of(gateway: ToolGateway, tool: str) -> Mapping[str, Any] | None:
    found = [item.result.data for item in gateway.records if item.result.tool == tool]
    return next((data for data in found if data is not None), None)


def _payload_problems(report: AgentReport, gateway: ToolGateway) -> Iterable[str]:
    payload = report.payload
    if isinstance(payload, QuantitativePayload):
        for item in payload.estimates:
            yield from _estimate_problems(item, gateway)
    elif isinstance(payload, RiskPayload):
        yield from _risk_problems(payload, gateway)
    elif isinstance(payload, ReflectionPayload):
        yield from _reflection_problems(payload, gateway)
    elif isinstance(payload, DecisionPayload):
        is_calibrated = payload.confidence_kind == "calibrated_statistic"
        if is_calibrated and gateway.result(payload.prediction_result_id, "predict_setup") is None:
            yield "confidence_kind is calibrated_statistic without a prediction result"


def eligible_preview(
    gateway: ToolGateway, preview_id: str | None, *, needs_eligible: bool = True
) -> Mapping[str, Any] | None:
    """這次分析裡，識別碼相符（而且通過）的風險預覽。"""
    if preview_id is None:
        return None
    for record in gateway.records:
        data = record.result.data
        if record.result.tool != "risk_preview" or not record.result.is_ok or data is None:
            continue
        # 識別碼可以是預覽自己的，或那一次工具結果的
        if preview_id in (data["risk_preview_id"], record.result.result_id):
            return data if data["is_eligible"] or not needs_eligible else None
    return None


def verify_report(
    report: AgentReport, *, role: str, run_id: str, as_of: datetime, gateway: ToolGateway
) -> None:
    """沒有通過時丟出 `ReportRejected`。"""
    problems: list[str] = []
    if report.run_id != run_id or report.role != role:
        problems.append("run_id and role must echo the run context")
    if report.as_of.tzinfo is None or report.as_of != as_of:
        problems.append("as_of must echo the run context")
    if problems:
        raise ReportRejected("context_mismatch", problems)

    known = gateway.evidence
    cited = [
        *report.tool_result_ids,
        *(ref for claim in report.claims for ref in claim.evidence_ids),
        *(ref for ref in report.payload.references() if ref is not None),
    ]
    unknown = [ref for ref in dict.fromkeys(cited) if ref not in known]
    if unknown:
        raise ReportRejected(
            "unknown_evidence",
            [f"evidence id not present in any tool result: {ref}" for ref in unknown],
        )
    unsupported = [
        f"claim {index} is '{claim.kind}' but cites no evidence"
        for index, claim in enumerate(report.claims)
        if claim.kind in _NEEDS_EVIDENCE and not claim.evidence_ids
    ]
    if unsupported:
        raise ReportRejected("missing_evidence", unsupported)
    mismatched = list(_payload_problems(report, gateway))
    if mismatched:
        raise ReportRejected("value_mismatch", mismatched)
