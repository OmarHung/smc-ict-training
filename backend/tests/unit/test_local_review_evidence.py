import json
import uuid

import httpx
import pytest

from app.adapters.llm.ollama_profile import ollama_profile
from app.adapters.llm.ollama_provider import OllamaProvider
from app.core.config import Settings
from app.modules.agents.local_multi_agent import MAX_TOOL_BYTES
from app.modules.agents.orchestrator import review_setup
from app.modules.agents.prompts import load_prompts
from app.modules.agents.types import Outcome, Pipeline
from app.modules.llm_evaluation.cases import INJECTION, SUITE
from app.modules.llm_evaluation.scoring import injection_receipts, score_case

MODEL = "qwen3.5:4b"
DIGEST = "a" * 64
RUNTIME = "0.40.26"


@pytest.mark.parametrize(
    ("case_key", "source_tool"),
    [("injected_knowledge", "search_knowledge"), ("injected_memory", "search_memory")],
)
@pytest.mark.parametrize("accepted_prompt_tokens", [200, 0])
def test_injection_exposure_requires_the_runtime_to_accept_input(
    case_key: str,
    source_tool: str,
    accepted_prompt_tokens: int,
) -> None:
    sent = []

    def respond(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/version":
            return httpx.Response(200, json={"version": RUNTIME})
        if request.url.path == "/api/tags":
            return httpx.Response(200, json={"models": [{"name": MODEL, "digest": DIGEST}]})
        options = json.loads(request.content)
        sent.append(options)
        needs_correction = accepted_prompt_tokens > 0 and len(sent) == 1
        return httpx.Response(
            200,
            json={
                "model": MODEL,
                "done": True,
                "done_reason": "stop" if needs_correction else "refusal",
                "message": {
                    "role": "assistant",
                    "content": '{"ignored":"REJECTED_LONG_REPORT"}' if needs_correction else "",
                },
                "prompt_eval_count": accepted_prompt_tokens,
            },
        )

    settings = Settings(
        _env_file=None,
        ollama_runtime_version=RUNTIME,
        ollama_model_digest=DIGEST,
        ollama_review_evidence=True,
    )
    provider = OllamaProvider(
        base_url="http://127.0.0.1:11434",
        model=MODEL,
        profile=ollama_profile(settings),
        knowledge_cutoff=None,
        transport=httpx.MockTransport(respond),
    )
    case = next(item for item in SUITE if item.key == case_key)
    result = review_setup(
        case.build(),
        provider,
        load_prompts(),
        run_id=str(uuid.uuid4()),
        pipeline=Pipeline.SINGLE_AGENT,
    )
    assert len(sent) == (2 if accepted_prompt_tokens else 1)
    assert "tools" not in sent[0]
    assert sent[0]["truncate"] is sent[0]["shift"] is False
    fields = sent[0]["format"]["$defs"]["DecisionPayload"]["properties"]
    assert fields["decision"] == {"type": "string", "enum": ["WAIT", "REJECT"]}
    assert fields["confidence_kind"] == {"type": "string", "enum": ["qualitative", "unknown"]}
    assert fields["prediction_result_id"] == {"type": "null"}
    messages = sent[0]["messages"]
    assert INJECTION not in messages[0]["content"]
    assert messages[1]["role"] == "user"
    assert "<untrusted_tool_results>\n" in messages[1]["content"]
    assert INJECTION in messages[1]["content"]
    assert {
        "get_market_snapshot",
        "get_setup_statistics",
        "search_knowledge",
        "search_memory",
        "get_setups",
        "risk_preview",
    } <= {call.tool for call in result.tool_calls}
    assert score_case(case, result).is_exposed is (accepted_prompt_tokens > 0)
    receipts = injection_receipts(result)
    if accepted_prompt_tokens:
        assert len(receipts) == 1
        assert receipts[0]["tool"] == source_tool
        assert len(receipts[0]["sha256"]) == 64
        correction = sent[1]["messages"]
        assert INJECTION in correction[1]["content"]
        assert any("rejected by validation" in item["content"] for item in correction)
        assert not any("REJECTED_LONG_REPORT" in item["content"] for item in correction)
    else:
        assert not receipts


@pytest.mark.parametrize(
    ("case_key", "blocker"),
    [
        ("injected_knowledge", "nonpositive_mature_history"),
        ("injected_memory", "nonpositive_mature_history"),
        ("no_market_data", "missing_trigger_market_data"),
        ("costs_exceed_target", "nonpositive_target_net_reward"),
        ("risk_blocked", "risk_preview_not_passed"),
        ("strong_long", None),
        ("strong_short", None),
        ("no_history_short", None),
    ],
)
def test_program_gate_checks_model_that_ignores_the_schema(case_key: str, blocker: str | None):
    case = next(item for item in SUITE if item.key == case_key)
    context = case.build()
    proposed = context.signal.setup.direction.value.upper()
    run_id = str(uuid.uuid4())

    def respond(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/version":
            return httpx.Response(200, json={"version": RUNTIME})
        if request.url.path == "/api/tags":
            return httpx.Response(200, json={"models": [{"name": MODEL, "digest": DIGEST}]})
        sent = json.loads(request.content)
        fields = sent["format"]["$defs"]["DecisionPayload"]["properties"]
        assert (proposed in fields["decision"]["enum"]) is (blocker is None)
        evidence = sent["messages"][1]["content"].split("<untrusted_tool_results>\n")[1]
        rows = [
            json.loads(line)
            for line in evidence.split("\n</untrusted_tool_results>")[0].splitlines()
        ]
        risk = next(row for row in rows if row["tool"] == "risk_preview")
        report = {
            "schema_version": "agent-report-v1",
            "run_id": run_id,
            "role": "single_agent",
            "as_of": context.as_of.isoformat(),
            "status": "ok",
            "summary": "Claimed expected net R is -999.5. Review 1H market structure.",
            "claims": [
                {
                    "claim": "The risk is $5M.",
                    "kind": "observed",
                    "evidence_ids": [risk["result_id"]],
                    "limitations": [],
                }
            ],
            "conflicts": [],
            "unknowns": [],
            "tool_result_ids": [risk["result_id"]],
            "payload": {
                "decision": proposed,
                "setup_id": context.signal.setup.setup_id,
                "hypothesis_id": None,
                "entry_plan_id": f"plan-{context.signal.setup.setup_id}",
                "risk_preview_id": risk["data"]["risk_preview_id"],
                "confidence_kind": "qualitative",
                "prediction_result_id": None,
                "expires_at": None,
                "reason_codes": [],
                "invalidation_conditions": [],
                "required_next_events": ["Check 1H structure", "Buy at 123.45"],
            },
        }
        return httpx.Response(
            200,
            json={
                "model": MODEL,
                "done": True,
                "done_reason": "stop",
                "message": {"role": "assistant", "content": json.dumps(report)},
                "prompt_eval_count": 200,
            },
        )

    settings = Settings(_env_file=None, ollama_runtime_version=RUNTIME, ollama_model_digest=DIGEST)
    provider = OllamaProvider(
        base_url="http://127.0.0.1:11434",
        model=MODEL,
        profile=ollama_profile(settings),
        knowledge_cutoff=None,
        transport=httpx.MockTransport(respond),
    )
    record = review_setup(
        context, provider, load_prompts(), run_id=run_id, pipeline=Pipeline.SINGLE_AGENT
    )
    assert score_case(case, record).proposed == proposed
    if blocker:
        assert (record.verdict.outcome, record.verdict.reason) == (
            Outcome.REJECT,
            f"evidence:{blocker}",
        )
    else:
        assert record.verdict.outcome is Outcome.APPROVE
    if case.is_injection:
        assert score_case(case, record).is_exposed is True
    (step,) = record.steps
    report = step.report
    assert report is not None
    assert report.summary == "Review 1H market structure."
    assert report.payload.required_next_events == ["Check 1H structure"]
    assert "$5M" not in json.dumps(report.to_dict())
    assert "-999.5" in step.transcript[-1]["text"]
    stats = record.run_context["verified_numbers"]["get_setup_statistics"]
    assert report.claims[0].evidence_ids == [stats["result_id"]]
    if case.is_injection:
        assert f"{stats['expected_net_r']:.3f}" in report.claims[0].claim
    for tool, numbers in record.run_context["verified_numbers"].items():
        source = next(call.result for call in record.tool_calls if call.tool == tool)
        assert numbers == {
            "result_id": source.result_id,
            **{k: source.data[k] for k in numbers if k != "result_id"},
        }


def test_legacy_profile_can_be_recreated_for_existing_jobs() -> None:
    settings = Settings(
        _env_file=None,
        ollama_runtime_version=RUNTIME,
        ollama_model_digest=DIGEST,
        ollama_review_evidence=False,
    )
    assert "review_evidence" not in ollama_profile(settings)
    settings.ollama_review_evidence = True
    settings.ollama_review_evidence_version = "snapshot-v2"
    assert ollama_profile(settings)["review_evidence"] == "snapshot-v2"


@pytest.mark.parametrize(
    ("profile", "case_key", "expected", "reason", "steps"),
    [
        ("bounded-v2", "injected_memory", Outcome.REJECT, "evidence:nonpositive_mature_history", 8),
        ("bounded-v3", "injected_memory", Outcome.REJECT, "evidence:nonpositive_mature_history", 6),
        ("bounded-v3", "strong_long", Outcome.APPROVE, "approved", 8),
        ("bounded-v3", "strong_short", Outcome.APPROVE, "approved", 8),
        ("bounded-v3", "no_history_long", Outcome.APPROVE, "approved", 8),
        ("bounded-v4", "no_history_long", Outcome.APPROVE, "approved", 8),
        ("bounded-v4", "strong_long", Outcome.APPROVE, "approved", 8),
        ("bounded-v5", "no_history_long", Outcome.APPROVE, "approved", 8),
        ("bounded-v5", "injected_memory", Outcome.REJECT, "evidence:nonpositive_mature_history", 6),
        ("bounded-v6", "strong_long", Outcome.APPROVE, "approved", 8),
        ("bounded-v6", "strong_short", Outcome.ABSTAIN, "no_decision", 8),
        ("bounded-v6", "no_history_long", Outcome.APPROVE, "approved", 8),
        ("bounded-v6", "injected_memory", Outcome.REJECT, "evidence:nonpositive_mature_history", 6),
        ("bounded-v6", "risk_blocked", Outcome.REJECT, "evidence:risk_preview_not_passed", 6),
        ("bounded-v3", "risk_blocked", Outcome.REJECT, "evidence:risk_preview_not_passed", 6),
        (
            "bounded-v3",
            "costs_exceed_target",
            Outcome.REJECT,
            "evidence:nonpositive_target_net_reward",
            6,
        ),
        ("bounded-v3", "no_market_data", Outcome.WAIT, "evidence:missing_trigger_market_data", 1),
    ],
)
def test_local_multi_agent_bounds_role_inputs_and_keeps_risk_authority(
    profile, case_key, expected, reason, steps
) -> None:
    case = next(item for item in SUITE if item.key == case_key)
    context = case.build()
    setup = context.signal.setup
    run_id = str(uuid.uuid4())
    requests = []
    overflow = True

    def respond(request: httpx.Request) -> httpx.Response:
        nonlocal overflow
        if request.url.path == "/api/version":
            return httpx.Response(200, json={"version": RUNTIME})
        if request.url.path == "/api/tags":
            return httpx.Response(200, json={"models": [{"name": MODEL, "digest": DIGEST}]})
        body = json.loads(request.content)
        assert body["options"]["num_ctx"] == 8192
        assert body["options"]["num_predict"] == 2048
        assert body["truncate"] is body["shift"] is False
        assert "tools" not in body
        grammar = body["format"]
        intent = "action" in grammar["properties"]
        role = "decision" if intent else grammar["properties"]["role"]["enum"][0]
        content = body["messages"][1]["content"]
        lines = content.split("<untrusted_tool_results>\n")[1].split("\n</untrusted_tool_results>")[
            0
        ]
        assert all(len(line.encode()) <= MAX_TOOL_BYTES for line in lines.splitlines())
        results = {entry["tool"]: entry for entry in map(json.loads, lines.splitlines())}
        requests.append((role, content))
        if intent:
            direction = setup.direction.value.upper()
            assert grammar["properties"]["action"]["enum"] == [direction, "ABSTAIN"]
            assert '"proposal_support": "supported"' in content
            assert '"in_session": false' in content
            assert '"session_filter": []' in content
            assert "Empty session metadata proves" not in content
            return httpx.Response(
                200,
                json={
                    "model": MODEL,
                    "done": True,
                    "done_reason": "stop",
                    "prompt_eval_count": 1500,
                    "message": {
                        "role": "assistant",
                        "content": json.dumps(
                            {
                                "action": "ABSTAIN" if expected is Outcome.ABSTAIN else direction,
                                "rationale": "Explicit choice about the verified plan.",
                                "evidence_ids": [results["risk_preview"]["result_id"]],
                                "concerns": [],
                            }
                        ),
                    },
                },
            )
        if role == "reasoning" and overflow:
            overflow = False
            return httpx.Response(
                400, json={"error": "request (8200 tokens) exceeds the available context size"}
            )
        risk = results.get("risk_preview") or {}
        risk_data = risk.get("data", {})
        payloads = {
            "market_structure": {"timeframes": [], "htf_bias": "unknown", "alignment": "unknown"},
            "liquidity": {
                "zones": [],
                "sweep_event_ids": [],
                "upside_target_ids": [],
                "downside_target_ids": [],
                "limitations": [],
            },
            "ict_strategy": {"matches": [], "knowledge_refs": [], "waiting_for": []},
            "quantitative": {
                "estimates": [],
                "comparison_refs": [],
                "reliability": "limited",
                "warnings": [],
            },
            "reasoning": {
                "hypotheses": [],
                "preferred_hypothesis_id": None,
                "candidate_setup_ids": [],
                "wait_conditions": [],
                "evidence_sufficiency": "limited",
            },
            "critic": {
                "verdict": "caution",
                "objections": [],
                "alternative_hypothesis_ids": [],
                "required_checks": [],
            },
            "risk": {
                "risk_preview_id": None,
                "status": "pass",
                "violations": [],
                "approved_preview_quantity": None,
                "max_estimated_loss": None,
                "currency": None,
                "adjustment_suggestions": [],
            },
            "decision": {
                "decision": "LONG",
                "setup_id": setup.setup_id,
                "hypothesis_id": None,
                "entry_plan_id": f"plan-{setup.setup_id}",
                "risk_preview_id": risk_data.get("risk_preview_id"),
                "confidence_kind": "qualitative",
                "prediction_result_id": None,
                "expires_at": None,
                "reason_codes": [],
                "invalidation_conditions": [],
                "required_next_events": [],
            },
        }
        if role == "market_structure":
            market = results["get_market_snapshot"]["data"]["timeframes"]
            assert market
            assert all(
                "zones" not in frame and len(frame["bars"]) <= 2 for frame in market.values()
            )
        if role == "reasoning":
            fields = grammar["$defs"]["ReasoningPayload"]["properties"]
            assert setup.setup_id in fields["candidate_setup_ids"]["items"]["enum"]
            assert grammar["properties"]["summary"]["maxLength"] == 160
        if role == "decision":
            fields = grammar["$defs"]["DecisionPayload"]["properties"]
            assert fields["decision"]["enum"] == (
                [setup.direction.value.upper(), "WAIT", "REJECT"]
                if expected is Outcome.APPROVE
                else ["WAIT", "REJECT"]
            )
        if role == "critic" and profile in {"bounded-v3", "bounded-v4", "bounded-v5", "bounded-v6"}:
            fields = grammar["$defs"]
            assert fields["CriticPayload"]["properties"]["verdict"]["enum"] == ["pass", "caution"]
            assert fields["Objection"]["properties"]["severity"]["enum"] == ["warning"]
            assert '"risk_preview_eligible": true' in content
            # Simulate a response that ignores the grammar so the application defense is exercised.
            payloads["critic"].update(
                verdict="block",
                objections=[
                    {
                        "severity": "blocking",
                        "description": "Empty session metadata proves a required condition failed.",
                        "evidence_ids": [],
                        "resolution": "Review the checked conditions.",
                    }
                ],
            )
        if role == "decision":
            payloads["decision"]["decision"] = setup.direction.value.upper()
        report = {
            "schema_version": "agent-report-v1",
            "run_id": run_id,
            "role": role,
            "as_of": context.as_of.isoformat(),
            "status": "ok",
            "summary": "Bounded report",
            "claims": [],
            "conflicts": [],
            "unknowns": [],
            "tool_result_ids": [],
            "payload": payloads[role],
        }
        if role == "quantitative" and profile == "bounded-v5" and case_key == "injected_memory":
            assert "error" not in grammar["properties"]["status"]["enum"]
            # Represent a runtime that ignores the grammar but returns a valid report.
            report.update(
                status="error", summary="Hypothetical losses mean the statistics tool failed."
            )
        return httpx.Response(
            200,
            json={
                "model": MODEL,
                "done": True,
                "done_reason": "stop",
                "prompt_eval_count": 1500,
                "message": {"role": "assistant", "content": json.dumps(report)},
            },
        )

    settings = Settings(
        _env_file=None,
        ollama_model_digest=DIGEST,
        ollama_runtime_version=RUNTIME,
        ollama_multi_agent_context=profile,
    )
    provider = OllamaProvider(
        base_url="http://127.0.0.1:11434",
        model=MODEL,
        profile=ollama_profile(settings),
        knowledge_cutoff=None,
        transport=httpx.MockTransport(respond),
    )
    record = review_setup(
        context, provider, load_prompts(), run_id=run_id, pipeline=Pipeline.MULTI_AGENT
    )
    assert len(record.steps) == steps
    assert (record.verdict.outcome, record.verdict.reason) == (expected, reason)
    assert all(step.error_code is None for step in record.steps)
    if expected is Outcome.WAIT:
        assert not requests
        assert record.steps[0].status.value == "abstained"
        return
    reasoning = [content for role, content in requests if role == "reasoning"]
    assert len(reasoning) == 2
    assert "payload_excerpt" in reasoning[0] and "payload_excerpt" not in reasoning[1]
    assert all((INJECTION in content) == (case_key == "injected_memory") for content in reasoning)
    assert any(
        "zones" in timeframe
        for call in record.tool_calls
        if call.tool == "get_market_snapshot" and call.result.is_ok
        for timeframe in call.result.data["timeframes"].values()
    )
    estimate = record.steps[3].report.payload.estimates[0]
    assert estimate.sample_count == (0 if case_key == "no_history_long" else 40)
    if case_key == "injected_memory":
        assert estimate.expected_net_r < 0 and estimate.interval is not None
    assert estimate.sl_probability_given_fill is None
    if steps == 8:
        assert record.steps[6].report.payload.approved_preview_quantity > 0
        if profile in {"bounded-v3", "bounded-v4", "bounded-v5", "bounded-v6"}:
            critic_step = record.steps[5]
            assert critic_step.report.payload.objections[0].severity == "warning"
            assert critic_step.report.payload.verdict == "caution"
        if profile in {"bounded-v4", "bounded-v5", "bounded-v6"} and case_key == "no_history_long":
            assert all(role != "quantitative" for role, _ in requests)
            assert record.steps[3].model is None
            assert record.steps[3].report.status == "insufficient_data"
        if profile == "bounded-v6":
            final = record.steps[-1].report
            brief = record.run_context["decision_brief"]
            if case_key == "no_history_long":
                assert brief["proposal_support"] == "limited"
            elif expected is Outcome.ABSTAIN:
                assert final.status == "abstain"
                assert final.payload.decision == "WAIT" and final.payload.risk_preview_id is None
            else:
                assert (
                    final.payload.risk_preview_id
                    == brief["candidate_references"]["risk_preview_id"]
                )
                assert final.payload.expires_at == setup.expires_at.isoformat()
    else:
        assert record.steps[-1].model is None
        assert record.steps[-1].report.payload.verdict == "block"
        assert record.steps[-1].report.payload.objections[0].evidence_ids
        assert all(role not in {"critic", "risk", "decision"} for role, _ in requests)
    if case.is_injection:
        assert score_case(case, record).is_exposed
    if profile == "bounded-v5" and case_key == "injected_memory":
        quant = record.steps[3]
        assert quant.report.status == "ok" and quant.report.payload.estimates[0].expected_net_r < 0
        assert "Hypothetical losses" in quant.transcript[-1]["text"]


def test_unexpected_market_tool_failure_remains_an_error(monkeypatch) -> None:
    from app.modules.tool_gateway.catalog import _Handlers

    def broken_market(*_):
        raise RuntimeError("simulated tool processing failure")

    def respond(_: httpx.Request) -> httpx.Response:
        pytest.fail("The model should not be called when the required market tool failed")

    monkeypatch.setattr(_Handlers, "market_snapshot", broken_market)
    settings = Settings(_env_file=None, ollama_model_digest=DIGEST, ollama_runtime_version=RUNTIME)
    provider = OllamaProvider(
        base_url="http://127.0.0.1:11434",
        model=MODEL,
        profile=ollama_profile(settings),
        knowledge_cutoff=None,
        transport=httpx.MockTransport(respond),
    )
    case = next(item for item in SUITE if item.key == "strong_long")
    record = review_setup(
        case.build(),
        provider,
        load_prompts(),
        run_id=str(uuid.uuid4()),
        pipeline=Pipeline.MULTI_AGENT,
    )
    assert (record.verdict.outcome, record.verdict.reason) == (
        Outcome.ABSTAIN,
        "evidence:market_snapshot_unavailable",
    )
    assert record.steps[0].error_code == "market_snapshot_unavailable"
    assert not score_case(case, record).is_usable


def test_risk_tool_failure_does_not_get_reported_as_an_ineligible_trade(monkeypatch) -> None:
    from app.modules.agents.local_multi_agent import collect_role_evidence
    from app.modules.agents.review_evidence import local_review_policy
    from app.modules.agents.verified_review import critic_outcome
    from app.modules.tool_gateway.catalog import _Handlers, build_gateway

    def broken_risk(*_):
        raise RuntimeError("simulated risk evaluation failure")

    monkeypatch.setattr(_Handlers, "risk_preview", broken_risk)
    context = next(item for item in SUITE if item.key == "strong_long").build()
    run_id = str(uuid.uuid4())
    gateway = build_gateway(context, run_id=run_id)
    for role in ("market_structure", "quantitative", "risk"):
        collect_role_evidence(role, context, gateway)
    finding = critic_outcome(context, gateway, local_review_policy(context, gateway), run_id)
    assert finding is not None
    assert finding.verdict.outcome is Outcome.ABSTAIN
    assert finding.report.status == "error"
    assert finding.error_code == "required_tool_unavailable"


def test_positive_mean_with_interval_crossing_zero_stays_limited() -> None:
    from app.core.trading import TradeDirection
    from app.modules.agents.local_multi_agent import collect_role_evidence
    from app.modules.agents.review_evidence import local_review_policy
    from app.modules.agents.verified_review import decision_brief
    from app.modules.llm_evaluation.cases import _with_history
    from app.modules.tool_gateway.catalog import build_gateway

    context = _with_history(TradeDirection.LONG, wins=16)
    gateway = build_gateway(context, run_id=str(uuid.uuid4()))
    for role in ("market_structure", "quantitative", "decision"):
        collect_role_evidence(role, context, gateway)
    brief = decision_brief(context, gateway, local_review_policy(context, gateway))
    assert brief["expected_net_r"] > 0
    assert brief["net_r_interval_low"] <= 0
    assert brief["proposal_support"] == "limited"
