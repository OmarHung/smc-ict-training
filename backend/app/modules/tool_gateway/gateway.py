"""Tool Gateway：Agent 使用 V1 能力的唯一入口。

每一次呼叫依序檢查：工具存在 → 角色有權限 → 沒有超過次數上限 → 參數符合 schema（不接受多餘的
欄位）→ 執行。任何一步沒過都是一個有狀態碼的結果，不會丟例外，也一定會留下紀錄。

`as_of`、快照與帳戶由伺服器在建立 gateway 時決定，不是工具的參數，所以 LLM 沒有辦法要求
未來的資料或別人的帳戶。所有工具都是唯讀的。
"""

import json
import logging
import time
from collections import Counter
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from pydantic import BaseModel, ValidationError

from app.core.jsonable import json_safe
from app.modules.llm.schema import strict_schema
from app.modules.llm.types import ToolSpec
from app.modules.tool_gateway.types import (
    ToolAnswer,
    ToolBudget,
    ToolCallRecord,
    ToolFailure,
    ToolResult,
    ToolStatus,
)

logger = logging.getLogger(__name__)

MAX_RESULT_CHARS = 60_000
MAX_LOGGED_ARGUMENT_CHARS = 2_000
MAX_VALIDATION_ERRORS = 3
MAX_NAME_CHARS = 64


@dataclass(frozen=True, slots=True)
class Tool:
    name: str
    description: str
    arguments: type[BaseModel]
    handler: Callable[[Any], ToolAnswer]


def _argument_problem(exc: ValidationError) -> str:
    """只說哪個欄位有什麼問題，不把模型給的值原樣放回去。"""
    problems = [
        f"{'.'.join(str(part) for part in item['loc'])[:MAX_NAME_CHARS] or '(參數)'}：{item['msg']}"
        for item in exc.errors()[:MAX_VALIDATION_ERRORS]
    ]
    return "參數不符合格式：" + "；".join(problems)


def _loggable(arguments: Any) -> Any:
    safe = json_safe(arguments)
    text = json.dumps(safe, ensure_ascii=False, default=str)
    if len(text) <= MAX_LOGGED_ARGUMENT_CHARS:
        return json.loads(text)
    return {"truncated": text[:MAX_LOGGED_ARGUMENT_CHARS]}


class ToolGateway:
    """一次分析（run）用一個。次數與紀錄都以這次分析為範圍。"""

    def __init__(
        self,
        tools: Sequence[Tool],
        permissions: Mapping[str, frozenset[str]],
        *,
        run_id: str,
        snapshot_id: str,
        as_of: str,
        budget: ToolBudget | None = None,
    ) -> None:
        self._tools = {tool.name: tool for tool in tools}
        self._permissions = permissions
        self._run_id = run_id
        self._snapshot_id = snapshot_id
        self._as_of = as_of
        self._budget = budget or ToolBudget()
        self._used: Counter[str] = Counter()
        self._records: list[ToolCallRecord] = []

    @property
    def records(self) -> tuple[ToolCallRecord, ...]:
        return tuple(self._records)

    @property
    def evidence(self) -> frozenset[str]:
        """這次分析裡工具實際給出過的識別碼。"""
        known: set[str] = set()
        for record in self._records:
            if record.result.is_ok:
                known.add(record.result.result_id)
                known.update(record.result.evidence_refs)
        return frozenset(known)

    def result(self, result_id: str | None, tool: str | None = None) -> ToolResult | None:
        """這次分析裡某一次成功的結果；`tool` 有給的話，必須是那個工具的。"""
        for record in self._records:
            found = record.result
            if found.is_ok and found.result_id == result_id and tool in (None, found.tool):
                return found
        return None

    def specs(self, role: str) -> tuple[ToolSpec, ...]:
        """這個角色可以使用的工具。沒有提供的工具不會列出來，也不會假裝存在。"""
        allowed = self._permissions.get(role, frozenset())
        return tuple(
            ToolSpec(tool.name, tool.description, strict_schema(tool.arguments))
            for name, tool in sorted(self._tools.items())
            if name in allowed
        )

    def remaining(self, role: str) -> int:
        """這個角色還可以呼叫幾次。"""
        return max(
            0,
            min(
                self._budget.per_agent - self._used[role], self._budget.per_run - len(self._records)
            ),
        )

    def call(self, role: str, name: str, arguments: Any) -> ToolResult:
        started = time.perf_counter()
        sequence = len(self._records) + 1
        try:
            answer = self._run(role, name, arguments)
            result = self._success(sequence, name, answer)
        except ToolFailure as exc:
            result = self._failure(sequence, name, exc.status, exc.code, str(exc))
        except Exception:
            # 工具的非預期錯誤不可以讓整個審查失敗，也不可以把內部細節交給 LLM
            logger.exception("工具 %s 執行失敗 run=%s", name[:MAX_NAME_CHARS], self._run_id)
            result = self._failure(
                sequence, name, ToolStatus.ERROR, "internal_error", "工具執行失敗，沒有結果"
            )
        latency = (time.perf_counter() - started) * 1000
        self._used[role] += 1
        self._records.append(
            ToolCallRecord(sequence, role, result.tool, _loggable(arguments), result, latency)
        )
        return result

    def _run(self, role: str, name: str, arguments: Any) -> ToolAnswer:
        # 沒有權限與不存在回報同樣的內容：不讓 LLM 探測有哪些工具
        if name not in self._tools or name not in self._permissions.get(role, frozenset()):
            raise ToolFailure(ToolStatus.FORBIDDEN, "tool_not_allowed", "這個角色不能使用這個工具")
        if self.remaining(role) == 0:
            raise ToolFailure(
                ToolStatus.BUDGET_EXCEEDED,
                "budget_exceeded",
                "工具呼叫次數已經用完，請依現有的證據作答",
            )
        tool = self._tools[name]
        try:
            parsed = tool.arguments.model_validate(arguments)
        except ValidationError as exc:
            raise ToolFailure(
                ToolStatus.INVALID, "invalid_arguments", _argument_problem(exc)
            ) from exc
        return tool.handler(parsed)

    def _success(self, sequence: int, name: str, answer: ToolAnswer) -> ToolResult:
        result = ToolResult(
            result_id=self._result_id(sequence),
            tool=name,
            status=ToolStatus.OK,
            snapshot_id=self._snapshot_id,
            as_of=self._as_of,
            data=json_safe(answer.data),
            evidence_refs=answer.evidence,
            limitations=answer.limitations,
        )
        if len(result.to_json()) > MAX_RESULT_CHARS:
            # 不默默截斷：截斷的內容看起來會像是完整的
            raise ToolFailure(
                ToolStatus.INVALID, "result_too_large", "結果太長，請縮小範圍或減少筆數"
            )
        return result

    def _failure(
        self, sequence: int, name: str, status: ToolStatus, code: str, message: str
    ) -> ToolResult:
        return ToolResult(
            result_id=self._result_id(sequence),
            tool=str(name)[:MAX_NAME_CHARS],
            status=status,
            snapshot_id=self._snapshot_id,
            as_of=self._as_of,
            data=None,
            error={"code": code, "message": message, "retryable": status is ToolStatus.INVALID},
        )

    def _result_id(self, sequence: int) -> str:
        return f"tool-{self._run_id[:8]}-{sequence:02d}"
