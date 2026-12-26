"""Tool Gateway 的型別：工具的結果、權限與預算、稽核紀錄。"""

import json
from collections.abc import Mapping
from dataclasses import dataclass
from enum import StrEnum
from typing import Any


class ToolStatus(StrEnum):
    OK = "ok"
    MISSING = "missing"
    """要的資料不存在（例如沒有這個 Setup）。不是空的成功結果。"""
    FORBIDDEN = "forbidden"
    INVALID = "invalid"
    BUDGET_EXCEEDED = "budget_exceeded"
    ERROR = "error"


class ToolFailure(Exception):
    """工具處理函式用它回報可以告訴 LLM 的失敗。"""

    def __init__(self, status: ToolStatus, code: str, message: str) -> None:
        super().__init__(message)
        self.status = status
        self.code = code


@dataclass(frozen=True, slots=True)
class ToolAnswer:
    """處理函式的成功結果。"""

    data: Mapping[str, Any]
    evidence: tuple[str, ...] = ()
    """結果裡可以引用的識別碼。Agent 只能引用在工具結果裡實際出現過的識別碼。"""
    limitations: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class ToolResult:
    result_id: str
    tool: str
    status: ToolStatus
    snapshot_id: str
    as_of: str
    data: Mapping[str, Any] | None
    evidence_refs: tuple[str, ...] = ()
    limitations: tuple[str, ...] = ()
    error: Mapping[str, Any] | None = None

    @property
    def is_ok(self) -> bool:
        return self.status is ToolStatus.OK

    def to_dict(self) -> dict[str, Any]:
        return {
            "result_id": self.result_id,
            "tool": self.tool,
            "status": self.status.value,
            "snapshot_id": self.snapshot_id,
            "as_of": self.as_of,
            "data": None if self.data is None else dict(self.data),
            "evidence_refs": list(self.evidence_refs),
            "limitations": list(self.limitations),
            "error": None if self.error is None else dict(self.error),
        }

    def to_json(self) -> str:
        """交給 LLM 的內容。失敗的結果不能當作證據，所以不給識別碼（稽核紀錄裡仍然有）。"""
        content = {**self.to_dict(), "result_id": self.result_id if self.is_ok else None}
        return json.dumps(content, ensure_ascii=False, sort_keys=True)


@dataclass(frozen=True, slots=True)
class ToolBudget:
    """預設讓每個角色都有自己的額度：前面的角色用完次數，不可以讓最後的風險與決策沒得用。"""

    per_agent: int = 6
    per_run: int = 48

    def __post_init__(self) -> None:
        if not 1 <= self.per_agent <= self.per_run:
            raise ValueError("工具次數的上限必須符合 1 <= per_agent <= per_run")


@dataclass(frozen=True, slots=True)
class ToolCallRecord:
    """一次工具呼叫的稽核紀錄。被拒絕的呼叫也會記下來。"""

    sequence: int
    role: str
    tool: str
    arguments: Any
    result: ToolResult
    latency_ms: float
