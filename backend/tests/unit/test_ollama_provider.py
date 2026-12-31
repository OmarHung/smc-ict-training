import json
from dataclasses import replace
from types import SimpleNamespace
from typing import Any

import httpx
import pytest

from app.adapters.llm.ollama_profile import ollama_profile
from app.adapters.llm.ollama_provider import OllamaProvider
from app.adapters.llm.registry import create_llm_provider
from app.core.config import Settings
from app.modules.llm.provider import LLMError, LLMNotConfiguredError
from app.modules.llm.types import LLMRequest, StopReason, ToolOutput, ToolSpec, Usage, UserTurn
from app.services.review_jobs import ReviewJobError, provider_identity, provider_problem
from app.workers.review_tasks import token_prices

MODEL = "qwen3.5:4b"
DIGEST = "ab" * 32
VERSION = "0.40.26"
SCHEMA = {"type": "object"}
TOOL = ToolSpec("risk_preview", "read risk", SCHEMA)
REQUEST = LLMRequest("system", (UserTurn("review"),), (TOOL,), SCHEMA)


def _settings(**changes: Any) -> Settings:
    defaults = {
        "llm_provider": "ollama",
        "llm_model": MODEL,
        "ollama_runtime_version": VERSION,
        "ollama_model_digest": DIGEST,
    }
    return Settings(_env_file=None, **(defaults | changes))  # type: ignore[call-arg]


def _answer(content: dict[str, Any], reason: str = "stop") -> httpx.Response:
    return httpx.Response(
        200,
        json={
            "model": MODEL,
            "done": True,
            "done_reason": reason,
            "message": {"role": "assistant", "content": "", **content},
            "prompt_eval_count": 42,
            "eval_count": 12,
        },
    )


def _provider(chat, *, digests: list[str] | None = None, tool_rounds: int = 1) -> OllamaProvider:
    checks = iter(digests) if digests is not None else None

    def respond(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/version":
            return httpx.Response(200, json={"version": VERSION})
        if request.url.path == "/api/tags":
            digest = DIGEST if checks is None else next(checks)
            return httpx.Response(200, json={"models": [{"name": MODEL, "digest": digest}]})
        assert request.url.path == "/api/chat"
        return chat(request)

    return OllamaProvider(
        base_url="http://localhost:11434",
        model=MODEL,
        profile=ollama_profile(_settings(ollama_tool_rounds=tool_rounds)),
        knowledge_cutoff=None,
        transport=httpx.MockTransport(respond),
    )


def test_tool_calls_then_structured_reply() -> None:
    requests = []
    original = [
        {"function": {"name": TOOL.name, "arguments": {"setup_id": value}}}
        for value in ("first", "second")
    ]

    def chat(request: httpx.Request) -> httpx.Response:
        requests.append(json.loads(request.content))
        if len(requests) == 1:
            return _answer({"tool_calls": original, "thinking": "private"})
        if len(requests) == 2:
            return _answer({"content": "READY"})
        return _answer({"content": '{"result":"wait"}'})

    adapter = _provider(chat, tool_rounds=2)
    first = adapter.generate(REQUEST, timeout_seconds=5)
    assert first.stop is StopReason.TOOL_USE
    assert first.usage == Usage(42, 12)
    one, two = first.turn.tool_calls
    assert one.call_id != two.call_id
    assert one.arguments == {"setup_id": "first"}
    outputs = UserTurn(
        tool_outputs=(ToolOutput(two.call_id, "two"), ToolOutput(one.call_id, "one"))
    )
    after = replace(REQUEST, turns=(*REQUEST.turns, first.turn, outputs))
    last = adapter.generate(after, timeout_seconds=5)
    assert last.stop is StopReason.COMPLETE
    assert last.turn.text == '{"result":"wait"}'
    assert first.turn.text == ""
    assert "format" not in requests[0]
    assert requests[2]["format"] == SCHEMA
    assert "tools" not in requests[2]
    assert last.usage == Usage(84, 24)
    assert requests[0]["think"] is False
    assert requests[0]["options"]["num_predict"] == 2048
    assert requests[0]["tools"][0]["function"]["parameters"] == SCHEMA
    assert requests[1]["messages"][-3]["tool_calls"] == original
    assert [(m["tool_name"], m["content"]) for m in requests[1]["messages"][-2:]] == [
        (TOOL.name, "one"),
        (TOOL.name, "two"),
    ]


@pytest.mark.parametrize(
    ("reason", "stop"),
    [
        ("length", StopReason.MAX_TOKENS),
        ("refusal", StopReason.REFUSAL),
        ("other", StopReason.OTHER),
    ],
)
def test_incomplete_reply_never_returns_tools(reason: str, stop: StopReason) -> None:
    raw = {"tool_calls": [{"function": {"name": TOOL.name, "arguments": {}}}]}
    reply = _provider(lambda _: _answer(raw, reason)).generate(REQUEST, timeout_seconds=1)
    assert reply.stop is stop
    assert reply.turn.tool_calls == ()


@pytest.mark.parametrize(
    ("make_response", "code"),
    [
        (lambda: httpx.Response(200, content=b"{"), "invalid_response"),
        (lambda: httpx.Response(404, json={"error": "model not found"}), "model_not_found"),
        (lambda: httpx.Response(500, json={"error": "CUDA out of memory"}), "oom"),
        (
            lambda: httpx.Response(
                400, json={"error": "the prompt is longer than the context length"}
            ),
            "context_limit",
        ),
        (lambda: httpx.Response(503), "rate_limited"),
    ],
)
def test_provider_errors_are_mapped(make_response, code: str) -> None:
    with pytest.raises(LLMError) as error:
        _provider(lambda _: make_response()).generate(REQUEST, timeout_seconds=1)
    assert error.value.code == code


def test_timeout_is_mapped() -> None:
    def time_out(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("private request context", request=request)

    with pytest.raises(LLMError) as error:
        _provider(time_out).generate(REQUEST, timeout_seconds=1)
    assert error.value.code == "timeout"
    assert "private" not in str(error.value)


@pytest.mark.parametrize("digests", [["cd" * 32], [DIGEST, "cd" * 32]])
def test_changed_model_is_fatal_before_or_during_call(digests: list[str]) -> None:
    calls = []

    def chat(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        return _answer({"content": "{}"})

    with pytest.raises(LLMError) as error:
        _provider(chat, digests=digests).generate(REQUEST, timeout_seconds=1)
    assert error.value.code == "profile_changed"
    assert error.value.is_fatal
    assert len(calls) == len(digests) - 1


def test_identity_matches_factory_without_network_and_pins_local_profile() -> None:
    settings = _settings()
    identity = provider_identity(settings)
    record = SimpleNamespace(
        provider=identity.provider,
        model=identity.model,
        effort=identity.effort,
        provider_profile=identity.profile,
    )
    assert not identity.is_simulated
    assert provider_problem(record, create_llm_provider(settings), noun="審查") is None
    changed = create_llm_provider(_settings(ollama_context_tokens=4096))
    assert "已改變" in (provider_problem(record, changed, noun="審查") or "")
    assert token_prices(settings.model_copy(update={"llm_price_input": 10})) is None


def test_configuration_requires_known_digest() -> None:
    settings = _settings(ollama_model_digest=None)
    with pytest.raises(ReviewJobError, match="OLLAMA_MODEL_DIGEST"):
        provider_identity(settings)
    with pytest.raises(LLMNotConfiguredError, match="OLLAMA_MODEL_DIGEST"):
        create_llm_provider(settings)


def test_grammar_locks_server_supplied_report_context() -> None:
    schema = {
        "type": "object",
        "properties": {
            "run_id": {"type": "string"},
            "claims": {"type": "array"},
            "tool_result_ids": {"type": "array"},
        },
        "$defs": {
            "Claim": {"properties": {"evidence_ids": {"type": "array"}}},
            "DecisionPayload": {"properties": {"risk_preview_id": {"type": ["string", "null"]}}},
        },
    }
    request = replace(
        REQUEST,
        tools=(),
        response_schema=schema,
        report_context={"run_id": "record-1"},
        tool_result_ids=("tool-record-01",),
        evidence_ids=("tool-record-01", "risk-001"),
    )

    def chat(call: httpx.Request) -> httpx.Response:
        body = json.loads(call.content)
        grammar = body["format"]
        assert grammar["properties"]["run_id"]["enum"] == ["record-1"]
        refs = grammar["$defs"]["Claim"]["properties"]["evidence_ids"]
        assert refs["items"]["enum"] == ["tool-record-01"]
        assert grammar["properties"]["tool_result_ids"] == refs
        risk_ref = grammar["$defs"]["DecisionPayload"]["properties"]["risk_preview_id"]
        assert risk_ref["anyOf"][0]["enum"] == ["tool-record-01", "risk-001"]
        assert schema["properties"]["run_id"] == {"type": "string"}
        return _answer({"content": '{"run_id":"record-1"}'})

    assert _provider(chat).generate(request, timeout_seconds=1).stop is StopReason.COMPLETE


def test_ollama_context_keeps_evidence_and_reserves_output() -> None:
    def chat(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        assert body["truncate"] is False
        assert body["shift"] is False
        response = _answer({"content": "{}"})
        return httpx.Response(200, json={**response.json(), "prompt_eval_count": 8190})

    with pytest.raises(LLMError) as error:
        _provider(chat).generate(replace(REQUEST, tools=()), timeout_seconds=1)
    assert error.value.code == "context_limit"


def test_ollama_context_overflow_is_a_case_failure() -> None:
    def chat(_: httpx.Request) -> httpx.Response:
        return httpx.Response(
            400,
            json={
                "error": "request (9351 tokens) exceeds the available context size (8192 tokens)"
            },
        )

    with pytest.raises(LLMError) as error:
        _provider(chat).generate(REQUEST, timeout_seconds=1)
    assert error.value.code == "context_limit"
    assert not error.value.is_fatal
