"""LLM 的共用型別：一次「system + 訊息 + 工具 + 輸出 schema → 回應」。全部不可變。

這裡的型別不屬於任何一家廠商。`AssistantTurn.raw` 是例外：它保存廠商原本的回應內容，
只有產生它的那個 adapter 會讀——有些模型要求把它的回應原封不動地送回去，才能接著對話。
"""

from collections.abc import Mapping
from dataclasses import dataclass, field
from enum import StrEnum
from hashlib import sha256
from typing import Any

REVIEW_EVIDENCE_VERSION = "snapshot-v4"


class StopReason(StrEnum):
    COMPLETE = "complete"
    TOOL_USE = "tool_use"
    """模型要呼叫工具。只有這個原因才可以執行回應裡的工具呼叫。"""
    MAX_TOKENS = "max_tokens"
    """輸出被截斷：內容不完整，不可以使用。"""
    REFUSAL = "refusal"
    """模型（或它的安全機制）拒絕回答。"""
    INVALID_OUTPUT = "invalid_output"
    """廠商回報輸出不符合要求的格式。"""
    OTHER = "other"


@dataclass(frozen=True, slots=True)
class ToolSpec:
    name: str
    description: str
    input_schema: Mapping[str, Any]


@dataclass(frozen=True, slots=True)
class ToolCall:
    call_id: str
    name: str
    arguments: Any
    """模型給的參數。是不可信的輸入：可能不是物件，由 Tool Gateway 檢查。"""


@dataclass(frozen=True, slots=True)
class ToolOutput:
    call_id: str
    content: str
    is_error: bool = False


@dataclass(frozen=True, slots=True)
class ReviewEvidence:
    result_id: str | None
    content: str
    refs: tuple[str, ...] = ()

    @property
    def sha256(self) -> str:
        return sha256(self.content.encode("utf-8")).hexdigest()


@dataclass(frozen=True, slots=True)
class UserTurn:
    text: str = ""
    tool_outputs: tuple[ToolOutput, ...] = ()


@dataclass(frozen=True, slots=True)
class AssistantTurn:
    text: str
    tool_calls: tuple[ToolCall, ...] = ()
    raw: Any = None


Turn = UserTurn | AssistantTurn


@dataclass(frozen=True, slots=True)
class Usage:
    input_tokens: int = 0
    """沒有命中快取的輸入。"""
    output_tokens: int = 0
    cache_read_tokens: int = 0
    cache_write_tokens: int = 0

    def __add__(self, other: "Usage") -> "Usage":
        return Usage(
            self.input_tokens + other.input_tokens,
            self.output_tokens + other.output_tokens,
            self.cache_read_tokens + other.cache_read_tokens,
            self.cache_write_tokens + other.cache_write_tokens,
        )

    @property
    def total_tokens(self) -> int:
        return (
            self.input_tokens
            + self.output_tokens
            + self.cache_read_tokens
            + self.cache_write_tokens
        )


@dataclass(frozen=True, slots=True)
class LLMRequest:
    system: str
    turns: tuple[Turn, ...]
    tools: tuple[ToolSpec, ...] = ()
    response_schema: Mapping[str, Any] | None = None
    max_output_tokens: int = 16_000
    report_context: Mapping[str, str] = field(default_factory=dict)
    """由呼叫端固定的報告欄位，可供本地模型的輸出 grammar 使用。"""
    evidence_ids: tuple[str, ...] | None = None
    tool_result_ids: tuple[str, ...] | None = None
    preferred_tool_order: tuple[str, ...] = ()
    review_evidence: tuple[ReviewEvidence, ...] = ()
    local_decisions: tuple[str, ...] = ()
    """Allowed decisions for a prefetched review without a prediction tool."""
    bounded_report: bool = False
    typed_references: Mapping[str, tuple[str, ...]] = field(default_factory=dict)
    advisory_critic: bool = False
    grounded_quantitative: bool = False


@dataclass(frozen=True, slots=True)
class LLMResponse:
    stop: StopReason
    turn: AssistantTurn
    model: str
    """實際回答的模型（廠商回報的）。"""
    usage: Usage = field(default_factory=Usage)
    detail: str | None = None
    """沒有正常結束時的補充說明。"""
    evidence_receipts: tuple[tuple[str, str], ...] = ()
    """模型接受的輸入所包含的 (result_id, payload SHA-256)。"""


@dataclass(frozen=True, slots=True)
class TokenPrices:
    """每百萬 token 的價格（USD）。由使用者設定；系統不內建價格，因為價格會變。"""

    input: float
    output: float
    cache_read: float
    cache_write: float

    def cost(self, usage: Usage) -> float:
        total = (
            usage.input_tokens * self.input
            + usage.output_tokens * self.output
            + usage.cache_read_tokens * self.cache_read
            + usage.cache_write_tokens * self.cache_write
        )
        return total / 1_000_000
