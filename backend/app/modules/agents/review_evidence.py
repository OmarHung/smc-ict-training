"""Gather bounded, point-in-time evidence for a local single-agent review."""

import json
import re
from dataclasses import dataclass
from typing import Any

from app.core.timeframes import Timeframe
from app.modules.agents.reports import AgentReport, Claim, DecisionPayload
from app.modules.llm.types import ReviewEvidence
from app.modules.tool_gateway.catalog import SINGLE_AGENT, entry_plan_id
from app.modules.tool_gateway.context import ReviewContext
from app.modules.tool_gateway.gateway import ToolGateway
from app.modules.tool_gateway.types import ToolResult

TEXT_LIMIT = 900
_TIMEFRAME_TEXT = re.compile(
    r"(?<![A-Za-z0-9_.$£€¥])(?:"
    + "|".join(re.escape(frame.value) for frame in Timeframe)
    + r")(?![A-Za-z0-9_])"
)
_NUMBER_TEXT = re.compile(r"(?<![A-Za-z0-9_])\d")
_SENTENCE_BOUNDARY = re.compile(r"(?<=[.!?])\s+|(?<=[。！？])|[\r\n]+")


@dataclass(frozen=True, slots=True)
class LocalReviewPolicy:
    allowed_decisions: tuple[str, ...]
    blockers: tuple[str, ...]
    verified_numbers: dict[str, Any]


def local_review_policy(context: ReviewContext, gateway: ToolGateway) -> LocalReviewPolicy:
    """Give trade authority only to candidate-specific, deterministic gateway results."""
    setup = context.signal.setup
    results = {
        call.tool: call.result
        for call in gateway.records
        if call.tool in {"risk_preview", "get_setup_statistics"} and call.result.is_ok
    }
    risk = results.get("risk_preview")
    statistics = results.get("get_setup_statistics")
    risk_data = (risk.data or {}) if risk else {}
    history = (statistics.data or {}) if statistics else {}
    trigger = setup.timeframe.value
    has_market_data = any(
        call.tool == "get_market_snapshot"
        and call.result.is_ok
        and (call.result.data or {}).get("timeframes", {}).get(trigger, {}).get("bars")
        for call in gateway.records
    )
    net_reward_risk = risk_data.get("net_reward_risk")
    expected_net_r = history.get("expected_net_r")
    blockers = []
    if not has_market_data:
        blockers.append("missing_trigger_market_data")
    if risk_data.get("is_eligible") is not True or risk_data.get("setup_id") != setup.setup_id:
        blockers.append("risk_preview_not_passed")
    elif net_reward_risk is None or net_reward_risk <= 0:
        blockers.append("nonpositive_target_net_reward")
    if (
        history.get("setup_type") != setup.definition
        or history.get("direction") != setup.direction.value
    ):
        blockers.append("missing_candidate_statistics")
    elif history["is_small_sample"] is False and (expected_net_r is None or expected_net_r <= 0):
        blockers.append("nonpositive_mature_history")
    numbers = {
        result.tool: {
            "result_id": result.result_id,
            **{name: result.data[name] for name in fields},
        }
        for result, fields in (
            (risk, ("quantity", "max_estimated_loss", "net_reward_risk", "break_even_win_rate")),
            (
                statistics,
                (
                    "sample_count",
                    "filled_count",
                    "fill_probability",
                    "tp_probability_given_fill",
                    "expected_net_r",
                    "expected_net_r_interval",
                ),
            ),
        )
        if result and result.data is not None
    }
    allowed = ("WAIT", "REJECT")
    if not blockers:
        allowed = (setup.direction.value.upper(), *allowed)
    return LocalReviewPolicy(allowed, tuple(blockers), numbers)


def _has_number(text: str) -> bool:
    # Timeframe labels and identifier suffixes are not quantitative claims.
    return bool(_NUMBER_TEXT.search(_TIMEFRAME_TEXT.sub("", text)))


def _qualitative(items: list[str]) -> list[str]:
    return [item for item in items if not _has_number(item)]


def _verified_claims(numbers: dict[str, Any]) -> list[Claim]:
    claims = []
    if stats := numbers.get("get_setup_statistics"):
        text = f"歷史樣本 {stats['sample_count']} 筆，其中 {stats['filled_count']} 筆成交。"
        if stats["expected_net_r"] is not None:
            text += f"成交樣本的平均淨 R 約為 {stats['expected_net_r']:.3f}。"
        claims.append(
            Claim(
                claim=text,
                kind="statistical",
                evidence_ids=[stats["result_id"]],
                limitations=["歷史樣本是假設性交易。"],
            )
        )
    if (risk := numbers.get("risk_preview")) and risk["net_reward_risk"] is not None:
        claims.append(
            Claim(
                claim=f"扣成本後的目標報酬風險比約為 {risk['net_reward_risk']:.3f}。",
                kind="rule_derived",
                evidence_ids=[risk["result_id"]],
                limitations=["依本次風險預覽與其成本假設計算。"],
            )
        )
    return claims


def ground_local_report(report: AgentReport, policy: LocalReviewPolicy) -> AgentReport:
    """Keep qualitative model text and render cited numbers from the gateway."""
    payload = report.payload
    if not isinstance(payload, DecisionPayload):
        return report
    claims = [
        claim.model_copy(update={"limitations": _qualitative(claim.limitations)})
        for claim in report.claims
        if claim.kind != "statistical" and not _has_number(claim.claim)
    ]
    verified = _verified_claims(policy.verified_numbers)
    summary = " ".join(_qualitative(_SENTENCE_BOUNDARY.split(report.summary))).strip()
    refs = dict.fromkeys(
        [*(ref for claim in verified for ref in claim.evidence_ids), *report.tool_result_ids]
    )
    return report.model_copy(
        update={
            "summary": summary or "量化依據見本份報告的工具引用。",
            "claims": [*verified, *claims[: 30 - len(verified)]],
            "tool_result_ids": list(refs)[:60],
            "conflicts": _qualitative(report.conflicts),
            "unknowns": _qualitative(report.unknowns),
            "payload": payload.model_copy(
                update={
                    name: _qualitative(getattr(payload, name))
                    for name in ("reason_codes", "invalidation_conditions", "required_next_events")
                }
            ),
        }
    )


def _excerpt(record: dict[str, Any], field: str) -> None:
    value = record.get(field)
    if isinstance(value, str) and len(value) > TEXT_LIMIT:
        record[field] = value[:TEXT_LIMIT]
        record[f"{field}_truncated"] = True


def evidence_for_prompt(result: ToolResult, *, bounded: bool = False) -> ReviewEvidence:
    payload = result.to_dict()
    data = payload["data"]
    refs = result.evidence_refs
    if data is not None and result.tool == "get_market_snapshot":
        fields = ("last_close", "last_close_time", "atr", "summary", "dealing_range", "bars")
        data["timeframes"] = {
            name: {field: row[field] for field in fields}
            for name, row in data["timeframes"].items()
        }
        refs = (
            tuple(
                row["dealing_range"]["event_id"]
                for row in data["timeframes"].values()
                if row["dealing_range"] is not None
            )
            if bounded
            else ()
        )
        payload["projection"] = "summary and recent closed bars, zones omitted"
    elif bounded and data is not None and result.tool == "get_liquidity_events":
        levels = data["levels"]
        data["levels"] = [
            row
            for side in ("BSL", "SSL")
            for row in [item for item in levels if item["side"] == side][:2]
        ]
        refs = tuple(row["event_id"] for row in data["levels"])
        payload["projection"] = "up to two levels per side"
    elif data is not None and result.tool == "search_knowledge":
        data["chunks"] = [dict(row) for row in data["chunks"]]
        for row in data["chunks"]:
            _excerpt(row, "content")
    elif data is not None and result.tool == "search_memory":
        data["episodes"] = [dict(row) for row in data["episodes"]]
        allowed = []
        for item in data["episodes"]:
            if item.get("memory_id"):
                allowed.append(item["memory_id"])
            reflections = item["reflections"]
            item["reflections"] = [dict(row) for row in reflections[-1:]]
            if len(reflections) > 1:
                item["earlier_reflections_omitted"] = len(reflections) - 1
            for row in item["reflections"]:
                _excerpt(row, "text")
                proposals = row.get("research_proposals", [])
                row["research_proposals"] = []
                if proposals:
                    row["research_proposals_omitted"] = len(proposals)
                if row.get("reflection_id"):
                    allowed.append(row["reflection_id"])
        refs = tuple(allowed)
    result_id = result.result_id if result.is_ok else None
    payload["result_id"] = result_id
    payload["evidence_refs"] = list(refs)
    # Escape delimiters in retrieved text before it is added to the user message.
    text = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return ReviewEvidence(result_id, text.replace("<", "\\u003c"), refs)


def collect_review_evidence(
    context: ReviewContext,
    gateway: ToolGateway,
) -> tuple[ReviewEvidence, ...]:
    setup = context.signal.setup
    symbol = setup.symbol
    query = setup.definition.replace("_", " ")
    following = sorted(
        (
            Timeframe(name)
            for name in context.snapshot.timeframes
            if Timeframe(name).seconds > setup.timeframe.seconds
        ),
        key=lambda timeframe: timeframe.seconds,
    )
    timeframes = [setup.timeframe, *following[:1]]
    calls = [
        ("get_setups", {"instrument": symbol, "states": ["valid"], "limit": 1}),
        (
            "risk_preview",
            {"setup_id": setup.setup_id, "entry_plan_id": entry_plan_id(setup.setup_id)},
        ),
        (
            "get_setup_statistics",
            {
                "setup_type": setup.definition,
                "direction": setup.direction.value,
                "regime": "any",
            },
        ),
        *(
            (
                "get_market_snapshot",
                {
                    "instrument": symbol,
                    "timeframes": [timeframe.value],
                    "lookback_bars": 2,
                },
            )
            for timeframe in timeframes
        ),
        ("search_knowledge", {"query": query, "top_k": 1}),
        (
            "search_memory",
            {"query": query, "setup_type": setup.definition, "regime": "any", "top_k": 1},
        ),
    ]
    return tuple(
        evidence_for_prompt(gateway.call(SINGLE_AGENT, name, args)) for name, args in calls
    )
