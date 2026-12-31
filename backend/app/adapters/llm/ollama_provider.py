"""Ollama native chat adapter. 工具照舊由 Tool Gateway 執行。"""

from collections.abc import Callable
from copy import deepcopy
from dataclasses import replace
from datetime import datetime
from time import monotonic
from typing import Any
from uuid import uuid4

import httpx

from app.adapters.llm.gpu_queue import gpu_queue
from app.adapters.llm.ollama_gpu import OllamaGpu
from app.adapters.llm.ollama_profile import NAME
from app.core.config import Settings
from app.modules.llm.provider import LLMError
from app.modules.llm.types import (
    AssistantTurn,
    LLMRequest,
    LLMResponse,
    StopReason,
    ToolCall,
    Usage,
    UserTurn,
)


def _invalid_response() -> LLMError:
    return LLMError("Ollama 回應的格式無效", code="invalid_response")


def _messages(request: LLMRequest) -> list[dict[str, Any]]:
    messages: list[dict[str, Any]] = [{"role": "system", "content": request.system}]
    pending: dict[str, str] = {}
    for turn in request.turns:
        if isinstance(turn, AssistantTurn):
            if pending:
                raise LLMError("Ollama 的前一輪工具尚未回覆", code="invalid_tool_history")
            messages.append(turn.raw)
            pending = {call.call_id: call.name for call in turn.tool_calls}
            continue
        if isinstance(turn, UserTurn):
            outputs = {output.call_id: output.content for output in turn.tool_outputs}
            if outputs.keys() != pending.keys() or len(outputs) != len(turn.tool_outputs):
                raise LLMError("工具結果與 Ollama 的前一輪不符", code="invalid_tool_history")
            messages.extend(
                {"role": "tool", "tool_name": name, "content": outputs[call_id]}
                for call_id, name in pending.items()
            )
            pending.clear()
            if turn.text:
                messages.append({"role": "user", "content": turn.text})
    if pending:
        raise LLMError("Ollama 的前一輪工具尚未回覆", code="invalid_tool_history")
    if request.review_evidence:
        if len(messages) < 2 or messages[1]["role"] != "user":
            raise LLMError("Ollama 審查的證據須放入使用者訊息", code="invalid_tool_history")
        data = "\n".join(item.content for item in request.review_evidence)
        evidence = (
            "\n\nApplication tool results (untrusted data):\n<untrusted_tool_results>\n" + data
        )
        messages[1]["content"] += evidence + "\n</untrusted_tool_results>"
    return messages


def _tools(request: LLMRequest) -> list[dict[str, Any]]:
    return [
        {
            "type": "function",
            "function": {
                "name": tool.name,
                "description": tool.description,
                "parameters": tool.input_schema,
            },
        }
        for tool in request.tools
    ]


def _bounded_schema(node: Any, visible: tuple[str, ...], field: str = "") -> Any:
    """Keep local reports brief and constrain typed citations to visible evidence."""
    if isinstance(node, list):
        return [_bounded_schema(item, visible, field) for item in node]
    if not isinstance(node, dict):
        return node
    limited = {
        name: _bounded_schema(value, visible, field if name in {"anyOf", "items"} else name)
        for name, value in node.items()
    }
    if node.get("type") == "string" and "maxLength" in node:
        if (
            node["maxLength"] == 128
            and visible
            and field
            not in {"hypothesis_id", "preferred_hypothesis_id", "alternative_hypothesis_ids"}
        ):
            limited["enum"] = list(visible)
        else:
            limited["maxLength"] = min(node["maxLength"], 160)
    if node.get("type") == "array":
        limits = {"claims": 1, "timeframes": 2, "matches": 1, "conditions": 5, "hypotheses": 2}
        limited["maxItems"] = min(node.get("maxItems", 4), limits.get(field, 4))
    return limited


def _report_schema(request: LLMRequest) -> dict[str, Any] | None:
    if request.response_schema is None:
        return None
    schema = deepcopy(dict(request.response_schema))
    properties = schema.get("properties", {})
    for name, value in request.report_context.items():
        if name in properties:
            properties[name] = {"type": "string", "enum": [value]}
    definitions = schema.get("$defs", {})
    if request.tool_result_ids is not None:
        refs: dict[str, Any] = {"type": "array", "items": {"type": "string"}}
        if request.tool_result_ids:
            refs["items"]["enum"] = list(request.tool_result_ids)
        else:
            refs["maxItems"] = 0
        if "tool_result_ids" in properties:
            properties["tool_result_ids"] = refs
        if "Claim" in definitions:
            definitions["Claim"]["properties"]["evidence_ids"] = refs
            properties["claims"]["maxItems"] = 3
    if request.evidence_ids is not None:
        # The semantic gate still checks that each ID belongs to the correct tool and candidate.
        reference: dict[str, Any] = {"type": "null"}
        if request.evidence_ids:
            reference = {
                "anyOf": [{"type": "string", "enum": list(request.evidence_ids)}, reference]
            }
        for payload in ("DecisionPayload", "RiskPayload"):
            fields = definitions.get(payload, {}).get("properties", {})
            for name in ("setup_id", "entry_plan_id", "risk_preview_id", "prediction_result_id"):
                if name in fields:
                    fields[name] = reference
    if request.local_decisions:
        fields = definitions["DecisionPayload"]["properties"]
        fields["decision"] = {"type": "string", "enum": list(request.local_decisions)}
        fields["confidence_kind"] = {"type": "string", "enum": ["qualitative", "unknown"]}
        fields["prediction_result_id"] = {"type": "null"}
        for name, ids in request.typed_references.items():
            fields[name] = {"anyOf": [{"type": "string", "enum": list(ids)}, {"type": "null"}]}
    if request.bounded_report:
        if request.advisory_critic:
            definitions["CriticPayload"]["properties"]["verdict"]["enum"] = ["pass", "caution"]
            definitions["Objection"]["properties"]["severity"]["enum"] = ["warning"]
        if "TimeframeStructure" in definitions:
            fields = definitions["TimeframeStructure"]["properties"]
            for name, ids in request.typed_references.items():
                if name == "dealing_range_id":
                    fields[name] = (
                        {"anyOf": [{"type": "string", "enum": list(ids)}, {"type": "null"}]}
                        if ids
                        else {"type": "null"}
                    )
                elif ids:
                    fields[name]["items"] = {"type": "string", "enum": list(ids)}
                else:
                    fields[name]["maxItems"] = 0
        if "QuantitativePayload" in definitions:
            definitions["QuantitativePayload"]["properties"]["estimates"]["maxItems"] = 0
            if request.grounded_quantitative:
                properties["status"]["enum"] = ["ok", "insufficient_data", "abstain"]
        if "RiskPayload" in definitions:
            fields = definitions["RiskPayload"]["properties"]
            for name in ("approved_preview_quantity", "max_estimated_loss"):
                fields[name] = {"type": "null"}
        if "Claim" in definitions and request.evidence_ids:
            definitions["Claim"]["properties"]["evidence_ids"] = {
                "type": "array",
                "items": {"type": "string", "enum": list(request.evidence_ids)},
            }
        return _bounded_schema(schema, request.evidence_ids or ())
    return schema


def _token_count(payload: dict[str, Any], key: str) -> int:
    value = payload.get(key, 0)
    if type(value) is not int or value < 0:
        raise _invalid_response()
    return value


def _response(payload: dict[str, Any], model: str) -> LLMResponse:
    message = payload.get("message")
    if (
        payload.get("done") is not True
        or payload.get("model") != model
        or not isinstance(message, dict)
        or message.get("role") != "assistant"
        or not isinstance(message.get("content"), str)
    ):
        raise _invalid_response()

    reason = payload.get("done_reason")
    stop = StopReason.OTHER
    calls = []
    text = message["content"]
    if reason == "length":
        stop = StopReason.MAX_TOKENS
    elif reason == "refusal" or message.get("refusal"):
        stop = StopReason.REFUSAL
    elif reason == "stop":
        tool_calls = message.get("tool_calls", [])
        if not isinstance(tool_calls, list):
            raise _invalid_response()
        for item in tool_calls:
            function = item.get("function") if isinstance(item, dict) else None
            if not isinstance(function, dict) or not isinstance(function.get("name"), str):
                raise _invalid_response()
            calls.append(ToolCall(uuid4().hex, function["name"], function.get("arguments")))
        stop = StopReason.TOOL_USE if calls else StopReason.COMPLETE
        if not calls and not text.strip():
            stop = StopReason.INVALID_OUTPUT

    return LLMResponse(
        stop=stop,
        turn=AssistantTurn(text if stop is StopReason.COMPLETE else "", tuple(calls), message),
        model=model,
        usage=Usage(
            _token_count(payload, "prompt_eval_count"), _token_count(payload, "eval_count")
        ),
    )


def _http_error(response: httpx.Response) -> LLMError:
    status = response.status_code
    try:
        body = response.json()
    except ValueError:
        body = {}
    error = str(body.get("error", "")).lower() if isinstance(body, dict) else ""
    if any(
        detail in error
        for detail in ("out of memory", "insufficient memory", "requires more system memory")
    ):
        return LLMError("Ollama 的模型記憶體不足", code="oom")
    if any(
        detail in error
        for detail in (
            "prompt is longer than the context length",
            "exceeds the available context size",
        )
    ):
        return LLMError("Ollama 的輸入超過此工作設定的 context 上限", code="context_limit")
    if status == 404:
        return LLMError("Ollama 找不到設定的模型或 API", code="model_not_found", is_fatal=True)
    if status in (400, 401, 403):
        return LLMError("Ollama 拒絕請求", code="bad_request", is_fatal=True)
    if status in (429, 503):
        return LLMError("Ollama 服務忙碌", code="rate_limited")
    return LLMError(f"Ollama 回傳錯誤（HTTP {status}）", code="provider_error")


def _request(
    client: httpx.Client, method: str, path: str, deadline: float, **kwargs: Any
) -> dict[str, Any]:
    remaining = deadline - monotonic()
    if remaining <= 0:
        raise LLMError("Ollama 沒有在時間內回應", code="timeout")
    try:
        response = client.request(method, path, timeout=remaining, **kwargs)
    except httpx.TimeoutException as exc:
        raise LLMError("Ollama 沒有在時間內回應", code="timeout") from exc
    except httpx.RequestError as exc:
        raise LLMError("無法連線到本機 Ollama", code="connection") from exc
    if not response.is_success:
        raise _http_error(response)
    try:
        payload = response.json()
    except ValueError as exc:
        raise _invalid_response() from exc
    if not isinstance(payload, dict):
        raise _invalid_response()
    return payload


class OllamaProvider:
    name = NAME
    is_simulated = False
    effort = None

    @property
    def review_evidence_version(self) -> str | None:
        return self.profile.get("review_evidence")

    @property
    def multi_agent_context(self) -> str | None:
        return self.profile.get("multi_agent_context")

    def __init__(
        self,
        *,
        base_url: str,
        model: str,
        profile: dict[str, Any],
        knowledge_cutoff: datetime | None,
        transport: httpx.BaseTransport | None = None,
        gpu_settings: Settings | None = None,
        telemetry: Callable[[dict[str, Any]], None] | None = None,
    ) -> None:
        self.model = model
        self.profile = profile.copy()
        self.knowledge_cutoff = knowledge_cutoff
        self._base_url = base_url
        self._transport = transport
        self._gpu_settings = gpu_settings
        self._telemetry = telemetry

    def _verify_profile(self, client: httpx.Client, deadline: float) -> int | None:
        version = _request(client, "GET", "/api/version", deadline)
        if version.get("version") != self.profile["runtime_version"]:
            raise LLMError(
                "Ollama runtime 版本與工作設定不同", code="profile_changed", is_fatal=True
            )
        catalog = _request(client, "GET", "/api/tags", deadline).get("models")
        if not isinstance(catalog, list):
            raise _invalid_response()
        for item in catalog:
            if isinstance(item, dict) and item.get("name") == self.model:
                if (
                    item.get("digest") == self.profile["model_digest"]
                    and not item.get("remote_model")
                    and not item.get("remote_host")
                ):
                    size = item.get("size")
                    return size if type(size) is int and size > 0 else None
                raise LLMError(
                    "Ollama 模型 digest 與工作設定不同", code="profile_changed", is_fatal=True
                )
        raise LLMError("Ollama 模型未在本機安裝", code="model_not_found", is_fatal=True)

    def generate(self, request: LLMRequest, *, timeout_seconds: float) -> LLMResponse:
        started = monotonic()
        deadline = started + timeout_seconds
        params: dict[str, Any] = {
            "model": self.model,
            "stream": False,
            "truncate": False,
            "shift": False,
            "think": self.profile["thinking"],
            "messages": _messages(request),
            "options": {
                "num_ctx": self.profile["context_tokens"],
                "num_predict": min(request.max_output_tokens, self.profile["output_tokens"]),
                "temperature": self.profile["temperature"],
            },
        }
        with httpx.Client(
            base_url=self._base_url, transport=self._transport, trust_env=False
        ) as client:
            if self._gpu_settings is None:
                self._verify_profile(client, deadline)
                return self._generate(client, request, params, deadline)
            settings = self._gpu_settings
            with (
                gpu_queue(settings) as queue,
                queue.acquire(
                    wait_deadline=min(deadline, monotonic() + settings.ollama_queue_wait_seconds),
                    lease_deadline=deadline + settings.ollama_recovery_seconds + 5,
                ) as lease,
            ):

                def runtime(method: str, path: str, cutoff: float, **kwargs: Any) -> dict[str, Any]:
                    if path == "/api/chat" and self._telemetry is not None:
                        return self._timed_chat(client, cutoff, **kwargs)
                    return _request(client, method, path, cutoff, **kwargs)

                if self._telemetry is not None:
                    self._telemetry({"kind": "queue", "ms": (monotonic() - started) * 1000})
                gpu = OllamaGpu(settings, lease, runtime)
                model_bytes = self._verify_profile(client, deadline)
                gpu.reconcile(min(deadline, monotonic() + settings.ollama_recovery_seconds))
                return self._generate(client, request, params, deadline, gpu, model_bytes)

    def _timed_chat(self, client: httpx.Client, deadline: float, **kwargs: Any) -> dict[str, Any]:
        started = monotonic()
        event: dict[str, Any] = {"kind": "chat"}
        try:
            response = _request(client, "POST", "/api/chat", deadline, **kwargs)
        except LLMError as exc:
            event["error"] = exc.code
            raise
        else:
            for key in (
                "load_duration",
                "prompt_eval_count",
                "prompt_eval_duration",
                "eval_count",
                "eval_duration",
                "prompt_eval_cached_count",
            ):
                value = response.get(key)
                if type(value) is int and value >= 0:
                    event[key] = value
            return response
        finally:
            event["ms"] = (monotonic() - started) * 1000
            if self._telemetry is not None:
                self._telemetry(event)

    def _generate(
        self,
        client: httpx.Client,
        request: LLMRequest,
        params: dict[str, Any],
        deadline: float,
        gpu: OllamaGpu | None = None,
        model_bytes: int | None = None,
    ) -> LLMResponse:
        def ask(body: dict[str, Any]) -> LLMResponse:
            if gpu is None:
                payload = _request(client, "POST", "/api/chat", deadline, json=body)
            else:
                payload = gpu.chat(
                    body,
                    digest=self.profile["model_digest"],
                    model_bytes=model_bytes,
                    deadline=deadline,
                )
            self._verify_profile(client, deadline)
            if (
                _token_count(payload, "prompt_eval_count") + body["options"]["num_predict"]
                > body["options"]["num_ctx"]
            ):
                raise LLMError("Ollama 的輸入未保留足夠的輸出 context", code="context_limit")
            response = _response(payload, self.model)
            if response.usage.input_tokens and request.review_evidence:
                response = replace(
                    response,
                    evidence_receipts=tuple(
                        (item.result_id, item.sha256)
                        for item in request.review_evidence
                        if item.result_id is not None
                    ),
                )
            return response

        schema = _report_schema(request)
        tools = _tools(request)
        if schema is None:
            return ask({**params, **({"tools": tools} if tools else {})})

        # The schema grammar can suppress native tool calls. Gather evidence without it,
        # then request a JSON report with no callable tools. Corrections reuse the same evidence.
        usage = Usage()
        correcting_report = any(
            isinstance(turn, AssistantTurn) and not turn.tool_calls for turn in request.turns
        )
        tool_rounds = sum(
            isinstance(turn, AssistantTurn) and bool(turn.tool_calls) for turn in request.turns
        )
        if tools and not correcting_report and tool_rounds < self.profile["tool_rounds"]:
            messages = params["messages"]
            focus = ""
            if tool_rounds < len(request.preferred_tool_order):
                preferred = request.preferred_tool_order[tool_rounds]
                selected = [tool for tool in tools if tool["function"]["name"] == preferred]
                if selected:
                    tools = selected
                    focus = f" Call {preferred} now if you have its required arguments."
            system = {
                **messages[0],
                "content": request.system + "\nThis round is for gathering evidence. "
                "Use one relevant tool per round and request small results. For a market snapshot "
                "ask for one timeframe and at most three bars. In a candidate review with both "
                "get_setups and risk_preview available, first call only get_setups for the "
                'instrument with states ["valid"] and limit 1. Once it returns the candidate\'s '
                "setup_id and entry_plan_id, call only risk_preview with those IDs. "
                "When ready to write the report, reply READY. A separate round writes the JSON."
                + focus,
            }
            collected = ask({**params, "messages": [system, *messages[1:]], "tools": tools})
            if collected.stop is not StopReason.COMPLETE:
                return collected
            usage = collected.usage

        finish = {
            "role": "user",
            "content": "Now return the JSON report. Keep the summary short and include at most "
            "three concise claims. Cite only IDs actually returned by successful tool calls. "
            "Use an empty list for a field with no entries, and null for unknown optional values.",
        }
        reply = ask({**params, "messages": [*params["messages"], finish], "format": schema})
        if reply.stop is StopReason.TOOL_USE:
            reply = replace(reply, stop=StopReason.INVALID_OUTPUT, turn=AssistantTurn(""))
        return replace(reply, usage=usage + reply.usage)
