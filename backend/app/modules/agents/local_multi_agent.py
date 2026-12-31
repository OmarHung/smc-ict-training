"""Bounded role inputs for the local multi-agent pipeline."""

import json
from collections.abc import Mapping, Sequence
from typing import Any

from app.core.timeframes import Timeframe
from app.modules.agents.reports import (
    AgentReport,
    CriticPayload,
    Estimate,
    Interval,
    QuantitativePayload,
    RiskPayload,
)
from app.modules.agents.review_evidence import evidence_for_prompt
from app.modules.llm.types import ReviewEvidence
from app.modules.tool_gateway.catalog import entry_plan_id
from app.modules.tool_gateway.context import ReviewContext
from app.modules.tool_gateway.gateway import ToolGateway
from app.modules.tool_gateway.types import ToolResult

MAX_TOOL_BYTES = 1900
MAX_HANDOFF_BYTES = 780
_EVENT_TYPES = ["bos", "choch", "mss", "displacement", "swing"]


def _json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":")).replace("<", "\\u003c")


def _trim(value: Any, *, text: int, items: int) -> Any:
    if isinstance(value, str):
        return value if len(value) <= text else value[:text] + "…"
    if isinstance(value, list):
        return [_trim(item, text=text, items=items) for item in value[:items]]
    if isinstance(value, Mapping):
        return {key: _trim(item, text=text, items=items) for key, item in value.items()}
    return value


def handoff(reports: Sequence[AgentReport]) -> tuple[list[dict[str, Any]], tuple[str, ...]]:
    summaries = []
    visible = set()
    for report in reports:
        item: dict[str, Any] = {
            "role": report.role,
            "status": report.status,
            "summary": _trim(report.summary, text=180, items=1),
            "payload_excerpt": _trim(report.to_dict()["payload"], text=74, items=2),
        }
        if len(_json(item).encode()) > MAX_HANDOFF_BYTES:
            # Keep the leading typed fields that fit, without cutting any JSON.
            excerpt = item["payload_excerpt"]
            item["payload_excerpt"] = {}
            item["payload_omitted"] = True
            if len(_json(item).encode()) > MAX_HANDOFF_BYTES:
                item["summary"] = _trim(item["summary"], text=90, items=1)
            for name, data in excerpt.items():
                item["payload_excerpt"][name] = data
                if len(_json(item).encode()) > MAX_HANDOFF_BYTES:
                    del item["payload_excerpt"][name]
        encoded = _json(item)
        visible.update(ref for ref in report.payload.references() if ref and _json(ref) in encoded)
        summaries.append(item)
    return summaries, tuple(sorted(visible))


def supported_decision_handoff(
    reports: Sequence[AgentReport], gateway: ToolGateway
) -> tuple[list[dict[str, Any]], tuple[str, ...]]:
    """Pass cited market objections without repeating interpretations of checked rules."""
    market_tools = {"get_market_snapshot", "get_structure_events", "get_liquidity_events"}
    market_ids = {
        ref
        for call in gateway.records
        if call.tool in market_tools and call.result.is_ok
        for ref in (call.result.result_id, *call.result.evidence_refs)
    }
    summaries = []
    visible = set()
    for report in reports:
        item: dict[str, Any] = {"role": report.role, "status": report.status}
        payload = report.payload
        if isinstance(payload, CriticPayload):
            item["verdict"] = payload.verdict
            objections = []
            for objection in payload.objections:
                refs = [ref for ref in objection.evidence_ids if ref in market_ids][:2]
                if refs:
                    excerpt = {
                        "observation": _trim(objection.description, text=110, items=1),
                        "market_evidence_ids": refs,
                    }
                    objections.append(excerpt)
                    item["market_objections"] = objections
                    if len(_json(item).encode()) > MAX_HANDOFF_BYTES:
                        objections.pop()
                        break
                    visible.update(refs)
        elif isinstance(payload, RiskPayload):
            item["preview_assessment"] = payload.status
        summaries.append(item)
    return summaries, tuple(sorted(visible))


def _bounded(evidence: ReviewEvidence) -> ReviewEvidence:
    if len(evidence.content.encode()) <= MAX_TOOL_BYTES:
        return evidence
    payload = json.loads(evidence.content)
    data = payload["data"]
    if data is not None:
        payload["data"] = _trim(data, text=220, items=2)
    payload["projection"] = "excerpt; full result retained by the application"
    refs = tuple(ref for ref in evidence.refs if _json(ref) in _json(payload["data"]))
    payload["evidence_refs"] = list(refs)
    content = _json(payload)
    if len(content.encode()) <= MAX_TOOL_BYTES:
        return ReviewEvidence(evidence.result_id, content, refs)
    return ReviewEvidence(
        None,
        _json({"tool": payload["tool"], "status": "omitted_for_context", "result_id": None}),
    )


def role_tool_evidence(result: ToolResult) -> ReviewEvidence:
    return _bounded(evidence_for_prompt(result, bounded=True))


def advisory_critic_report(report: AgentReport) -> AgentReport:
    payload = report.payload
    if not isinstance(payload, CriticPayload):
        return report
    objections = [item.model_copy(update={"severity": "warning"}) for item in payload.objections]
    verdict = "caution" if objections or payload.verdict != "pass" else "pass"
    return report.model_copy(
        update={
            "payload": payload.model_copy(update={"objections": objections, "verdict": verdict})
        }
    )


def structure_references(evidence: tuple[ReviewEvidence, ...]) -> dict[str, tuple[str, ...]]:
    fields = {
        "swing": "confirmed_swing_ids",
        "bos": "bos_ids",
        "choch": "choch_ids",
        "mss": "mss_ids",
        "displacement": "displacement_ids",
    }
    found: dict[str, list[str]] = {field: [] for field in fields.values()}
    found["dealing_range_id"] = []
    for item in evidence:
        payload = json.loads(item.content)
        data = payload.get("data") or {}
        for event in data.get("events", []):
            if (field := fields.get(event["type"])) and event["event_id"] in item.refs:
                found[field].append(event["event_id"])
        for row in data.get("timeframes", {}).values():
            if (dealing := row.get("dealing_range")) and dealing["event_id"] in item.refs:
                found["dealing_range_id"].append(dealing["event_id"])
    return {field: tuple(dict.fromkeys(ids)) for field, ids in found.items()}


def ground_role_numbers(
    report: AgentReport, evidence: tuple[ReviewEvidence, ...], setup_id: str, gateway: ToolGateway
) -> AgentReport:
    """Populate structured financial fields from successful inputs shown to the role."""
    results = {
        result.tool: result
        for item in evidence
        if (result := gateway.result(item.result_id)) is not None and result.data is not None
    }
    payload = report.payload
    if isinstance(payload, QuantitativePayload):
        statistics = results.get("get_setup_statistics")
        prediction = results.get("predict_setup")
        stats = (statistics.data or {}) if statistics else {}
        predicted = (prediction.data or {}) if prediction else {}
        if stats or predicted:
            interval = stats.get("expected_net_r_interval")
            estimates = [
                Estimate(
                    setup_id=setup_id,
                    model_version=predicted.get("model_version"),
                    statistics_result_id=statistics.result_id if statistics else None,
                    prediction_result_id=prediction.result_id if prediction else None,
                    sample_count=stats.get("sample_count", 0),
                    fill_probability=stats.get("fill_probability"),
                    tp_probability_given_fill=stats.get("tp_probability_given_fill"),
                    sl_probability_given_fill=None,
                    timeout_probability_given_fill=None,
                    expected_net_r=stats.get("expected_net_r"),
                    interval=Interval(low=interval["low"], high=interval["high"])
                    if interval
                    else None,
                    calibration_status="uncalibrated" if prediction else "unknown",
                )
            ]
            payload = payload.model_copy(update={"estimates": estimates})
    elif isinstance(payload, RiskPayload) and (risk := results.get("risk_preview")) is not None:
        data = risk.data or {}
        payload = payload.model_copy(
            update={
                "risk_preview_id": data.get("risk_preview_id"),
                "approved_preview_quantity": data.get("quantity"),
                "max_estimated_loss": data.get("max_estimated_loss"),
            }
        )
    return report.model_copy(update={"payload": payload})


def collect_role_evidence(
    role: str, context: ReviewContext, gateway: ToolGateway
) -> tuple[ReviewEvidence, ...]:
    setup = context.signal.setup
    symbol = setup.symbol
    trigger = setup.timeframe.value
    following = min(
        (
            Timeframe(name)
            for name in context.snapshot.timeframes
            if Timeframe(name).seconds > setup.timeframe.seconds
        ),
        key=lambda frame: frame.seconds,
        default=None,
    )
    timeframes = [trigger, *([following.value] if following is not None else [])]
    query = setup.definition.replace("_", " ")
    market = [
        ("get_market_snapshot", {"instrument": symbol, "timeframes": [frame], "lookback_bars": 2})
        for frame in timeframes
    ]
    structures = [
        (
            "get_structure_events",
            {"instrument": symbol, "timeframe": frame, "event_types": _EVENT_TYPES, "limit": 3},
        )
        for frame in timeframes
    ]
    liquidity = [
        (
            "get_liquidity_events",
            {
                "instrument": symbol,
                "timeframe": frame,
                "states": [state],
                "limit": limit,
            },
        )
        for frame, state, limit in (
            (trigger, "intact", 20),
            (trigger, "swept", 20),
            *(((following.value, "intact", 20),) if following is not None else ()),
        )
    ]
    statistics = (
        "get_setup_statistics",
        {"setup_type": setup.definition, "direction": setup.direction.value, "regime": "any"},
    )
    setups = ("get_setups", {"instrument": symbol, "states": ["valid"], "limit": 1})
    definition = ("get_setup_definitions", {"strategy_ids": [setup.definition]})
    knowledge = ("search_knowledge", {"query": query, "top_k": 1})
    memory = (
        "search_memory",
        {"query": query, "setup_type": setup.definition, "regime": "any", "top_k": 1},
    )
    risk = (
        "risk_preview",
        {"setup_id": setup.setup_id, "entry_plan_id": entry_plan_id(setup.setup_id)},
    )
    predictor = next(iter(sorted(context.predictors)), None)
    prediction = (
        [("predict_setup", {"setup_id": setup.setup_id, "registered_model_id": predictor})]
        if predictor is not None
        else []
    )
    calls = {
        "market_structure": [*market, *structures],
        "liquidity": liquidity,
        "ict_strategy": [setups, definition, knowledge],
        "quantitative": [statistics, *prediction],
        "reasoning": [*market, setups, statistics, memory],
        "critic": [*market, setups, statistics, knowledge],
        "risk": [risk, ("get_risk_policy", {})],
        "decision": [setups, risk],
    }
    return tuple(role_tool_evidence(gateway.call(role, name, args)) for name, args in calls[role])
