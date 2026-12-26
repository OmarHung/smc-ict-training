"""Anthropic（Claude）的 LLM adapter，使用官方 SDK。

- 重試由 SDK 負責（連線錯誤、429、5xx），這裡不再包一層。
- 助理的回應（包含 thinking 區塊）原封不動地保存在 `AssistantTurn.raw`，下一輪原樣送回。
- 拒答時不自動改用別的模型：審查紀錄必須說得出是哪一個模型回答的（ADR-0001）。
- 只使用模型支援的參數：不送 temperature，也不強迫模型使用工具。
"""

import json
import logging
from collections.abc import Mapping
from datetime import datetime
from typing import Any

import anthropic

from app.modules.llm.provider import LLMError
from app.modules.llm.types import (
    AssistantTurn,
    LLMRequest,
    LLMResponse,
    StopReason,
    ToolCall,
    Turn,
    Usage,
    UserTurn,
)

logger = logging.getLogger(__name__)

PROVIDER_NAME = "anthropic"
MAX_RETRIES = 2
_STOPS: Mapping[str, StopReason] = {
    "end_turn": StopReason.COMPLETE,
    "stop_sequence": StopReason.COMPLETE,
    "tool_use": StopReason.TOOL_USE,
    "max_tokens": StopReason.MAX_TOKENS,
    "model_context_window_exceeded": StopReason.MAX_TOKENS,
    "refusal": StopReason.REFUSAL,
    "schema_enforcement_failed": StopReason.INVALID_OUTPUT,
}


def _user_content(turn: UserTurn) -> list[dict[str, Any]]:
    # 工具結果必須排在文字之前，而且同一輪的結果要放在同一則訊息裡
    content: list[dict[str, Any]] = [
        {
            "type": "tool_result",
            "tool_use_id": output.call_id,
            "content": output.content,
            "is_error": output.is_error,
        }
        for output in turn.tool_outputs
    ]
    if turn.text:
        content.append({"type": "text", "text": turn.text})
    return content


def _message(turn: Turn) -> dict[str, Any]:
    if isinstance(turn, UserTurn):
        return {"role": "user", "content": _user_content(turn)}
    return {"role": "assistant", "content": turn.raw}


def build_params(request: LLMRequest, *, model: str, effort: str) -> dict[str, Any]:
    output_config: dict[str, Any] = {"effort": effort}
    if request.response_schema is not None:
        output_config["format"] = {"type": "json_schema", "schema": request.response_schema}
    params: dict[str, Any] = {
        "model": model,
        "max_tokens": request.max_output_tokens,
        "system": [
            {"type": "text", "text": request.system, "cache_control": {"type": "ephemeral"}}
        ],
        "messages": [_message(turn) for turn in request.turns],
        "output_config": output_config,
    }
    if request.tools:
        params["tools"] = [
            {
                "name": tool.name,
                "description": tool.description,
                "input_schema": tool.input_schema,
                "strict": True,
            }
            for tool in request.tools
        ]
    return params


def _usage(raw: Any) -> Usage:
    return Usage(
        input_tokens=raw.input_tokens or 0,
        output_tokens=raw.output_tokens or 0,
        cache_read_tokens=getattr(raw, "cache_read_input_tokens", None) or 0,
        cache_write_tokens=getattr(raw, "cache_creation_input_tokens", None) or 0,
    )


def parse_response(message: Any) -> LLMResponse:
    stop = _STOPS.get(message.stop_reason or "", StopReason.OTHER)
    texts = [block.text for block in message.content if block.type == "text"]
    calls = tuple(
        ToolCall(block.id, block.name, block.input)
        for block in message.content
        if block.type == "tool_use"
    )
    turn = AssistantTurn(
        # 結構化輸出在最後一個 text 區塊
        text=texts[-1] if texts else "",
        # 沒有正常走到 tool_use 就結束的回應，裡面的工具呼叫可能不完整，不可以執行
        tool_calls=calls if stop is StopReason.TOOL_USE else (),
        raw=message.content,
    )
    is_expected = stop in (StopReason.COMPLETE, StopReason.TOOL_USE)
    detail = None if is_expected else f"stop_reason={message.stop_reason}"
    return LLMResponse(stop, turn, message.model, _usage(message.usage), detail)


def _to_error(exc: anthropic.APIError) -> LLMError:
    """把 SDK 的例外轉成可以告訴使用者的訊息；原文可能帶著請求的內容，只寫進日誌。"""
    logger.warning("呼叫 Anthropic API 失敗：%s", type(exc).__name__, exc_info=exc)
    if isinstance(exc, anthropic.AuthenticationError | anthropic.PermissionDeniedError):
        return LLMError("LLM 金鑰無效或沒有權限使用這個模型", code="auth", is_fatal=True)
    if isinstance(exc, anthropic.NotFoundError):
        return LLMError("找不到設定的 LLM 模型", code="model_not_found", is_fatal=True)
    if isinstance(exc, anthropic.BadRequestError):
        # 請求的格式由程式決定，換一個 Setup 也一樣會被拒絕
        return LLMError("LLM 拒絕了請求的格式或參數", code="bad_request", is_fatal=True)
    if isinstance(exc, anthropic.RateLimitError):
        return LLMError("LLM 的用量達到上限，重試之後仍然失敗", code="rate_limited")
    if isinstance(exc, anthropic.APITimeoutError):
        return LLMError("LLM 沒有在時間內回應", code="timeout")
    if isinstance(exc, anthropic.APIStatusError):
        return LLMError(f"LLM 服務回傳錯誤（HTTP {exc.status_code}）", code="provider_error")
    return LLMError("無法連線到 LLM 服務", code="connection")


class AnthropicProvider:
    name = PROVIDER_NAME
    is_simulated = False

    def __init__(
        self,
        *,
        api_key: str,
        model: str,
        effort: str,
        knowledge_cutoff: datetime | None,
        client: anthropic.Anthropic | None = None,
    ) -> None:
        self.model = model
        self.effort = effort
        self.knowledge_cutoff = knowledge_cutoff
        self._client = client or anthropic.Anthropic(api_key=api_key, max_retries=MAX_RETRIES)

    def generate(self, request: LLMRequest, *, timeout_seconds: float) -> LLMResponse:
        params = build_params(request, model=self.model, effort=self.effort)
        try:
            message = self._client.with_options(timeout=timeout_seconds).messages.create(**params)
        except anthropic.APIError as exc:
            raise _to_error(exc) from exc
        except json.JSONDecodeError as exc:
            raise LLMError("LLM 的回應不是有效的 JSON", code="invalid_response") from exc
        return parse_response(message)
