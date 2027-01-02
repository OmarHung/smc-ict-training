"""離線 provider：不是 LLM，是一組寫死的規則，用來測試與展示整條審查流程。

它走的路與真正的 LLM 完全相同（呼叫工具、產生報告、接受驗證），所以可以在沒有金鑰、沒有網路的
環境證明流程正確。**它的結論不代表任何 LLM 的能力**：唯一的判斷是「Setup 的方向與大週期相反
就反對」。使用它的審查會標示 `is_simulated`。
"""

import json
import re
from collections.abc import Callable, Mapping
from typing import Any

from app.modules.llm.provider import LLMError
from app.modules.llm.types import (
    AssistantTurn,
    LLMRequest,
    LLMResponse,
    StopReason,
    ToolCall,
    UserTurn,
)

PROVIDER_NAME = "offline"
MODEL_NAME = "offline-rules-1"
NOTICE = "離線 provider 的固定規則，不是 LLM 的判斷"
_CONTEXT = re.compile(r"<run_context>\n(.*?)\n</run_context>", re.DOTALL)
_OPPOSED = {"long": "bearish", "short": "bullish"}
_SETUP_STATES = ["valid", "rejected", "excluded"]
Data = Mapping[str, Mapping[str, Any]]
"""工具名稱 → 那一次成功的工具結果。"""


def _plan(role: str, context: Mapping[str, Any]) -> list[tuple[str, dict[str, Any]]]:
    if role == "reflection":
        return _reflection_plan(context)
    instrument, frames = context["instrument"], context["timeframes"]
    setup, definition = context["candidate_setup_id"], context["candidate_definition"]
    snapshot = (
        "get_market_snapshot",
        {"instrument": instrument, "timeframes": frames, "lookback_bars": 5},
    )
    structure = (
        "get_structure_events",
        {
            "instrument": instrument,
            "timeframe": frames[0],
            "event_types": ["bos", "choch", "mss", "displacement", "swing"],
            "limit": 10,
        },
    )
    liquidity = (
        "get_liquidity_events",
        {
            "instrument": instrument,
            "timeframe": frames[0],
            "states": ["intact", "swept"],
            "limit": 10,
        },
    )
    setups = ("get_setups", {"instrument": instrument, "states": _SETUP_STATES, "limit": 1})
    knowledge = ("search_knowledge", {"query": definition.replace("_", " "), "top_k": 3})
    statistics = (
        "get_setup_statistics",
        {"setup_type": definition, "direction": "any", "regime": "any"},
    )
    preview = ("risk_preview", {"setup_id": setup, "entry_plan_id": f"plan-{setup}"})
    plans = {
        "market_structure": [snapshot, structure],
        "liquidity": [liquidity],
        "ict_strategy": [
            ("get_setup_definitions", {"strategy_ids": [definition]}),
            setups,
            knowledge,
        ],
        "quantitative": [statistics],
        "reasoning": [setups, statistics],
        "critic": [setups],
        "risk": [("get_risk_policy", {}), preview],
        "decision": [setups, preview],
        "single_agent": [snapshot, setups, statistics, preview],
    }
    return plans[role]


def _reflection_plan(context: Mapping[str, Any]) -> list[tuple[str, dict[str, Any]]]:
    trade = {"trade_id": context["trade_id"]}
    return [
        ("get_trade_record", trade),
        ("get_original_decision", {"decision_id": context["original_decision_id"]}),
        ("get_trade_outcome", trade),
        (
            "search_memory",
            {
                "query": context["setup_type"],
                "setup_type": context["setup_type"],
                "regime": "any",
                "top_k": 3,
            },
        ),
    ]


def _candidate(data: Data) -> Mapping[str, Any]:
    found = data.get("get_setups")
    return found["data"]["setups"][0] if found and found["data"]["setups"] else {}


def _is_opposed(context: Mapping[str, Any], data: Data) -> bool:
    return _candidate(data).get("htf_bias") == _OPPOSED[context["candidate_direction"]]


def _events(data: Data, kind: str) -> list[str]:
    found = data.get("get_structure_events")
    events = found["data"]["events"] if found else []
    return [item["event_id"] for item in events if item["type"] == kind]


def _structure(context: Mapping[str, Any], data: Data) -> dict[str, Any]:
    timeframes = data["get_market_snapshot"]["data"]["timeframes"]
    biases = {name: item["summary"]["bias"] or "unknown" for name, item in timeframes.items()}
    first = context["timeframes"][0]
    rows = [
        {
            "timeframe": name,
            "bias": bias,
            "structure": "unknown",
            "confirmed_swing_ids": _events(data, "swing") if name == first else [],
            "bos_ids": _events(data, "bos") if name == first else [],
            "choch_ids": _events(data, "choch") if name == first else [],
            "mss_ids": _events(data, "mss") if name == first else [],
            "dealing_range_id": (timeframes[name]["dealing_range"] or {}).get("event_id"),
            "displacement_ids": _events(data, "displacement") if name == first else [],
            "invalidations": [],
        }
        for name, bias in biases.items()
    ]
    distinct = set(biases.values())
    alignment = "unknown" if "unknown" in distinct else "aligned" if len(distinct) == 1 else "mixed"
    return {
        "timeframes": rows,
        "htf_bias": biases[context["timeframes"][-1]],
        "alignment": alignment,
    }


def _liquidity(context: Mapping[str, Any], data: Data) -> dict[str, Any]:
    levels = data["get_liquidity_events"]["data"]["levels"]
    states = {"intact": "active", "swept": "swept"}
    intact = [item for item in levels if item["state"] == "intact"]
    return {
        "zones": [
            {
                "zone_id": item["event_id"],
                "type": item["side"],
                "state": states[item["state"]],
                "distance_atr": item["distance_atr"],
            }
            for item in levels
        ],
        "sweep_event_ids": [item["event_id"] for item in levels if item["state"] == "swept"],
        "upside_target_ids": [item["event_id"] for item in intact if item["side"] == "BSL"],
        "downside_target_ids": [item["event_id"] for item in intact if item["side"] == "SSL"],
        "limitations": [NOTICE],
    }


def _strategy(context: Mapping[str, Any], data: Data) -> dict[str, Any]:
    setup = _candidate(data)
    knowledge = data.get("search_knowledge")
    chunks = knowledge["data"]["chunks"] if knowledge else []
    return {
        "matches": [
            {
                "setup_id": setup["setup_id"],
                "definition_version": setup["definition_version"],
                "direction": setup["direction"],
                "state": "confirmed" if setup["status"] == "valid" else "rejected",
                "conditions": [
                    {
                        "name": name,
                        "result": "met" if is_met else "not_met",
                        "evidence_ids": [setup["setup_id"]],
                    }
                    for name, is_met in sorted(setup["conditions"].items())
                ],
                "missing_conditions": setup["failed_required"],
                "exclusions": setup["hit_exclusions"],
            }
        ],
        "knowledge_refs": [item["chunk_id"] for item in chunks],
        "waiting_for": [],
    }


def _quantitative(context: Mapping[str, Any], data: Data) -> dict[str, Any]:
    found = data["get_setup_statistics"]
    values = found["data"]
    interval = values["expected_net_r_interval"]
    return {
        "estimates": [
            {
                "setup_id": context["candidate_setup_id"],
                "model_version": None,
                "statistics_result_id": found["result_id"],
                "prediction_result_id": None,
                "sample_count": values["sample_count"],
                "fill_probability": values["fill_probability"],
                "tp_probability_given_fill": values["tp_probability_given_fill"],
                "sl_probability_given_fill": None,
                "timeout_probability_given_fill": None,
                "expected_net_r": values["expected_net_r"],
                "interval": (
                    {"low": interval["low"], "high": interval["high"]} if interval else None
                ),
                "calibration_status": "unknown",
            }
        ],
        "comparison_refs": [],
        "reliability": "insufficient" if values["is_small_sample"] else "limited",
        "warnings": [NOTICE],
    }


def _reasoning(context: Mapping[str, Any], data: Data) -> dict[str, Any]:
    setup, is_opposed = context["candidate_setup_id"], _is_opposed(context, data)

    def hypothesis(name: str, direction: str, thesis: str, supports: bool) -> dict[str, Any]:
        return {
            "hypothesis_id": name,
            "direction": direction,
            "thesis": thesis,
            "support_ids": [setup] if supports else [],
            "counter_ids": [] if supports else [setup],
            "testable_conditions": ["價格先到停利或先到停損"],
            "invalidation_event_ids": [],
            "invalidation_conditions": ["價格越過停損"],
            "horizon": "Setup 的有效期限",
        }

    return {
        "hypotheses": [
            hypothesis(
                "h-setup", context["candidate_direction"], "Setup 的方向延續", not is_opposed
            ),
            hypothesis("h-wait", "neutral", "沒有足夠的優勢，等待", is_opposed),
        ],
        "preferred_hypothesis_id": "h-wait" if is_opposed else "h-setup",
        "candidate_setup_ids": [setup],
        "wait_conditions": ["大週期方向與 Setup 相反"] if is_opposed else [],
        "evidence_sufficiency": "limited",
    }


def _critic(context: Mapping[str, Any], data: Data) -> dict[str, Any]:
    is_opposed = _is_opposed(context, data)
    objection = {
        "severity": "blocking",
        "description": "大週期方向與 Setup 相反",
        "evidence_ids": [context["candidate_setup_id"]],
        "resolution": "等待大週期方向改變",
    }
    return {
        "verdict": "block" if is_opposed else "pass",
        "objections": [objection] if is_opposed else [],
        "alternative_hypothesis_ids": [],
        "required_checks": [],
    }


def _risk(context: Mapping[str, Any], data: Data) -> dict[str, Any]:
    preview = data["risk_preview"]["data"]
    failed = [item for item in preview["checks"] if not item["passed"]]
    return {
        "risk_preview_id": preview["risk_preview_id"],
        "status": "pass" if preview["is_eligible"] else "fail",
        "violations": [
            {"code": item["name"], "message": item["detail"], "blocking": True} for item in failed
        ],
        "approved_preview_quantity": preview["quantity"],
        "max_estimated_loss": preview["max_estimated_loss"],
        "currency": None,
        "adjustment_suggestions": [],
    }


def _decision(context: Mapping[str, Any], data: Data) -> dict[str, Any]:
    setup, preview = context["candidate_setup_id"], data["risk_preview"]["data"]
    is_trade = preview["is_eligible"] and not _is_opposed(context, data)
    side = "LONG" if context["candidate_direction"] == "long" else "SHORT"
    return {
        "decision": side if is_trade else "WAIT",
        "setup_id": setup,
        "hypothesis_id": "h-setup" if is_trade else "h-wait",
        "entry_plan_id": _candidate(data)["entry_plan"]["entry_plan_id"],
        "risk_preview_id": preview["risk_preview_id"],
        "confidence_kind": "unknown",
        "prediction_result_id": None,
        "expires_at": preview["expires_at"],
        "reason_codes": ["OFFLINE_RULE"],
        "invalidation_conditions": ["價格越過停損"],
        "required_next_events": [],
    }


def _reflection(context: Mapping[str, Any], data: Data) -> dict[str, Any]:
    decision, outcome = data["get_original_decision"]["data"], data["get_trade_outcome"]["data"]
    return {
        "trade_id": context["trade_id"],
        "original_decision_id": decision["decision_id"],
        "outcome_id": outcome["outcome_id"],
        "assessment": "rule_violation" if decision["failed_checks"] else "compliant",
        "original_hypothesis_status": "inconclusive",
        "observed_outcome_refs": [outcome["outcome_id"]],
        "possible_explanations": [
            {
                "text": "單一案例無法區分運氣與判斷",
                "evidence_ids": [outcome["outcome_id"]],
                "uncertainty": NOTICE,
            }
        ],
        "research_proposals": [],
        "reflection_draft_id": None,
    }


_PAYLOADS: Mapping[str, Callable[[Mapping[str, Any], Data], dict[str, Any]]] = {
    "market_structure": _structure,
    "liquidity": _liquidity,
    "ict_strategy": _strategy,
    "quantitative": _quantitative,
    "reasoning": _reasoning,
    "critic": _critic,
    "risk": _risk,
    "decision": _decision,
    "single_agent": _decision,
    "reflection": _reflection,
}


def _research_draft(context: Mapping[str, Any]) -> dict[str, Any]:
    """固定的一份草案：格式正確、內容寫死，只用來走過流程。"""
    return {
        "title": "離線示範：收盤靠近區間頂端",
        "hypothesis": "4H 外部 BOS 帶 Displacement 時，收盤越靠近區間頂端，之後越容易延續。",
        "mechanism": f"{NOTICE}；這段文字只用來示範格式。",
        "rejection_criteria": "命中率沒有比不符合條件的同一種型態高，就不成立。",
        "pattern": "bos_displacement",
        "timeframe": "4H",
        "variants": [[{"feature": "range_position", "op": "gte", "value": 0.8}]],
        "evidence_ids": [context["past_results"][0]["id"]],
    }


def _results(request: LLMRequest) -> list[Mapping[str, Any]]:
    return [
        json.loads(output.content)
        for turn in request.turns
        if isinstance(turn, UserTurn)
        for output in turn.tool_outputs
    ]


def _run_context(request: LLMRequest) -> Mapping[str, Any]:
    opening = request.turns[0]
    found = _CONTEXT.search(opening.text) if isinstance(opening, UserTurn) else None
    if found is None:
        raise ValueError("離線 provider 只能用在 Agent 審查的對話")
    return json.loads(found.group(1))


class OfflineProvider:
    name = PROVIDER_NAME
    model = MODEL_NAME
    is_simulated = True
    knowledge_cutoff = None

    def generate(self, request: LLMRequest, *, timeout_seconds: float) -> LLMResponse:
        context = _run_context(request)
        if context["role"] == "research":
            text = json.dumps(_research_draft(context), ensure_ascii=False)
            return LLMResponse(StopReason.COMPLETE, AssistantTurn(text), MODEL_NAME)
        results = _results(request)
        if not results:
            calls = tuple(
                ToolCall(f"call-{index}", name, arguments)
                for index, (name, arguments) in enumerate(_plan(context["role"], context))
            )
            return LLMResponse(StopReason.TOOL_USE, AssistantTurn("", calls), MODEL_NAME)
        try:
            report = self._report(context, results)
        except (KeyError, IndexError) as exc:
            # 需要的工具沒有成功的結果：規則沒有辦法回答，不可以自己編
            raise LLMError("離線規則需要的工具結果不完整", code="missing_data") from exc
        text = json.dumps(report, ensure_ascii=False)
        return LLMResponse(StopReason.COMPLETE, AssistantTurn(text), MODEL_NAME)

    @staticmethod
    def _report(context: Mapping[str, Any], results: list[Mapping[str, Any]]) -> dict[str, Any]:
        data = {item["tool"]: item for item in results if item["status"] == "ok"}
        return {
            "schema_version": "agent-report-v1",
            "run_id": context["run_id"],
            "role": context["role"],
            "as_of": context["as_of"],
            "status": "ok",
            "summary": NOTICE,
            "claims": [],
            "conflicts": [],
            "unknowns": [],
            "tool_result_ids": [item["result_id"] for item in data.values()],
            "payload": _PAYLOADS[context["role"]](context, data),
        }
