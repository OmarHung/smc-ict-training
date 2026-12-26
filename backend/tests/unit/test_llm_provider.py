"""LLM 的介面、嚴格 schema，以及 Anthropic adapter（用假的傳輸層，不會真的連線）。"""

import json
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any, Literal

import anthropic
import httpx2
import pytest
from pydantic import BaseModel, ConfigDict, SecretStr, ValidationError

from app.adapters.llm.anthropic_provider import AnthropicProvider, build_params
from app.adapters.llm.offline import OfflineProvider
from app.adapters.llm.registry import create_llm_provider
from app.core.config import Settings
from app.modules.agents.reports import REPORTS
from app.modules.llm.provider import LLMError, LLMNotConfiguredError
from app.modules.llm.schema import strict_schema
from app.modules.llm.types import (
    LLMRequest,
    StopReason,
    TokenPrices,
    ToolOutput,
    ToolSpec,
    Usage,
    UserTurn,
)

KEY = "sk-test-not-a-real-key"
SCHEMA = {
    "type": "object",
    "properties": {"a": {"type": "string"}},
    "required": ["a"],
    "additionalProperties": False,
}
REQUEST = LLMRequest(
    system="規則",
    turns=(UserTurn("開始"),),
    tools=(ToolSpec("lookup", "查詢", SCHEMA),),
    response_schema=SCHEMA,
)


def message(stop: str, *content: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": "msg_1",
        "type": "message",
        "role": "assistant",
        "model": "claude-opus-5-6",
        "content": list(content),
        "stop_reason": stop,
        "stop_sequence": None,
        "usage": {
            "input_tokens": 10,
            "output_tokens": 5,
            "cache_read_input_tokens": 3,
            "cache_creation_input_tokens": 2,
        },
    }


def provider(reply: Callable[[httpx2.Request], httpx2.Response]) -> AnthropicProvider:
    client = anthropic.Anthropic(
        api_key=KEY,
        max_retries=0,
        http_client=anthropic.DefaultHttpxClient(transport=httpx2.MockTransport(reply)),
    )
    return AnthropicProvider(
        api_key=KEY, model="claude-opus-5-6", effort="low", knowledge_cutoff=None, client=client
    )


def generate(stop: str, *content: dict[str, Any]) -> Any:
    made = provider(lambda _: httpx2.Response(200, json=message(stop, *content)))
    return made.generate(REQUEST, timeout_seconds=5)


# ---- 請求 ----
def test_request_only_uses_parameters_the_model_accepts() -> None:
    sent: list[dict[str, Any]] = []

    def reply(request: httpx2.Request) -> httpx2.Response:
        sent.append(json.loads(request.content))
        return httpx2.Response(200, json=message("end_turn", {"type": "text", "text": "{}"}))

    provider(reply).generate(REQUEST, timeout_seconds=5)

    body = sent[0]
    assert set(body) == {"model", "max_tokens", "system", "messages", "output_config", "tools"}
    assert body["output_config"] == {
        "effort": "low",
        "format": {"type": "json_schema", "schema": SCHEMA},
    }
    assert body["tools"][0]["strict"] is True


def test_the_assistant_turn_is_sent_back_unchanged() -> None:
    blocks = (
        {"type": "thinking", "thinking": "", "signature": "sig"},
        {"type": "tool_use", "id": "t1", "name": "lookup", "input": {"a": "1"}},
    )
    first = generate("tool_use", *blocks)
    assert first.stop is StopReason.TOOL_USE
    assert first.turn.tool_calls[0].arguments == {"a": "1"}

    sent: list[dict[str, Any]] = []

    def reply(request: httpx2.Request) -> httpx2.Response:
        sent.append(json.loads(request.content))
        return httpx2.Response(200, json=message("end_turn", {"type": "text", "text": "{}"}))

    outputs = UserTurn("補充", (ToolOutput("t1", "結果", is_error=True),))
    request = LLMRequest("規則", (UserTurn("開始"), first.turn, outputs))
    provider(reply).generate(request, timeout_seconds=5)

    assistant, user = sent[0]["messages"][1:]
    for expected, actual in zip(blocks, assistant["content"], strict=True):
        assert expected.items() <= actual.items()
    assert [item["type"] for item in user["content"]] == ["tool_result", "text"]
    assert user["content"][0]["is_error"] is True


# ---- 回應 ----
def test_structured_output_is_the_last_text_block() -> None:
    text = ({"type": "text", "text": "說明"}, {"type": "text", "text": '{"a":"1"}'})
    response = generate("end_turn", *text)
    assert response.turn.text == '{"a":"1"}'
    assert response.usage == Usage(10, 5, 3, 2)
    assert response.usage.total_tokens == 20


@pytest.mark.parametrize(
    ("stop", "expected"),
    [
        ("max_tokens", StopReason.MAX_TOKENS),
        ("refusal", StopReason.REFUSAL),
        ("schema_enforcement_failed", StopReason.INVALID_OUTPUT),
        ("something_new", StopReason.OTHER),
    ],
)
def test_abnormal_stops_never_expose_tool_calls(stop: str, expected: StopReason) -> None:
    response = generate(stop, {"type": "tool_use", "id": "t", "name": "lookup", "input": {}})
    assert response.stop is expected
    assert response.turn.tool_calls == ()
    assert stop in response.detail


# ---- 失敗 ----
@pytest.mark.parametrize(
    ("status", "code", "is_fatal"),
    [
        (400, "bad_request", True),
        (401, "auth", True),
        (403, "auth", True),
        (404, "model_not_found", True),
        (429, "rate_limited", False),
        (500, "provider_error", False),
        (529, "provider_error", False),
    ],
)
def test_api_errors_are_translated_without_leaking_details(
    status: int, code: str, is_fatal: bool
) -> None:
    error = {"type": "error", "error": {"type": "x", "message": f"內部細節 {KEY}"}}
    failing = provider(lambda _: httpx2.Response(status, json=error))
    with pytest.raises(LLMError) as caught:
        failing.generate(REQUEST, timeout_seconds=5)
    assert (caught.value.code, caught.value.is_fatal) == (code, is_fatal)
    assert KEY not in str(caught.value)


@pytest.mark.parametrize(
    ("error", "code"),
    [(httpx2.ReadTimeout("慢"), "timeout"), (httpx2.ConnectError("斷線"), "connection")],
)
def test_transport_errors_are_translated(error: Exception, code: str) -> None:
    def reply(_: httpx2.Request) -> httpx2.Response:
        raise error

    with pytest.raises(LLMError) as caught:
        provider(reply).generate(REQUEST, timeout_seconds=5)
    assert caught.value.code == code


# ---- 設定 ----
def settings(**changes: Any) -> Settings:
    return Settings(_env_file=None, **changes)


def test_the_default_is_disabled() -> None:
    with pytest.raises(LLMNotConfiguredError, match="沒有啟用 LLM"):
        create_llm_provider(settings())


def test_anthropic_requires_a_key() -> None:
    with pytest.raises(LLMNotConfiguredError, match="ANTHROPIC_API_KEY"):
        create_llm_provider(settings(llm_provider="anthropic"))


def test_providers_are_created_from_settings() -> None:
    cutoff = datetime(2026, 1, 1, tzinfo=UTC)
    made = create_llm_provider(
        settings(
            llm_provider="anthropic",
            anthropic_api_key=SecretStr(KEY),
            llm_knowledge_cutoff=cutoff,
        )
    )
    assert (made.name, made.model, made.is_simulated) == ("anthropic", "claude-opus-5-6", False)
    assert made.knowledge_cutoff == cutoff

    offline = create_llm_provider(settings(llm_provider="offline"))
    assert isinstance(offline, OfflineProvider)
    assert offline.is_simulated
    assert offline.knowledge_cutoff is None


def test_blank_optional_settings_are_unset_and_naive_cutoffs_are_rejected() -> None:
    blank = settings(llm_knowledge_cutoff="", llm_price_input=" ", anthropic_api_key="")
    assert blank.llm_knowledge_cutoff is None
    assert blank.llm_price_input is None
    assert blank.anthropic_api_key is None
    with pytest.raises(ValidationError):
        settings(llm_knowledge_cutoff="2026-01-01T00:00:00")


def test_keys_do_not_appear_in_repr() -> None:
    assert KEY not in repr(settings(anthropic_api_key=SecretStr(KEY)))


# ---- 嚴格 schema ----
def _objects(node: Any) -> list[dict[str, Any]]:
    if isinstance(node, dict):
        found = [node] if node.get("type") == "object" else []
        return found + [item for value in node.values() for item in _objects(value)]
    if isinstance(node, list):
        return [item for value in node for item in _objects(value)]
    return []


@pytest.mark.parametrize("role", sorted(REPORTS))
def test_report_schemas_are_strict(role: str) -> None:
    schema = strict_schema(REPORTS[role])
    objects = _objects(schema)
    assert objects
    for item in objects:
        assert item["additionalProperties"] is False
        assert item["required"] == list(item["properties"])
    text = json.dumps(schema)
    for keyword in ("maxLength", "minLength", "maxItems", "minimum", "format", "default"):
        assert f'"{keyword}":' not in text


def test_free_form_objects_are_refused() -> None:
    class Loose(BaseModel):
        model_config = ConfigDict(extra="forbid")
        values: dict[str, int]
        kind: Literal["a"]

    with pytest.raises(ValueError, match="自由欄位"):
        strict_schema(Loose)


def test_cost_uses_every_kind_of_token() -> None:
    prices = TokenPrices(input=4, output=20, cache_read=0.2, cache_write=5)
    million = 1_000_000
    assert prices.cost(Usage(million, million, million, million)) == pytest.approx(29.2)


def test_params_omit_tools_and_format_when_not_requested() -> None:
    params = build_params(LLMRequest("s", (UserTurn("x"),)), model="m", effort="high")
    assert "tools" not in params
    assert params["output_config"] == {"effort": "high"}
