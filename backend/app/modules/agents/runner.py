"""執行一個 Agent：LLM ↔ 工具的迴圈，直到得到一份通過驗證的報告，或放棄。

對話只會往後追加。任何不是「正常完成」的結果（拒答、截斷、格式錯誤、逾時、超出預算）
都不會被當成答案；報告沒有通過驗證時，最多讓它修正一次。
"""

import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from typing import Any

from app.modules.agents.prompts import PromptBundle, opening_message
from app.modules.agents.reports import AgentReport
from app.modules.agents.verification import ReportRejected, parse_report, verify_report
from app.modules.llm.provider import LLMError, LLMProvider
from app.modules.llm.types import (
    LLMRequest,
    LLMResponse,
    StopReason,
    ToolOutput,
    Turn,
    Usage,
    UserTurn,
)
from app.modules.tool_gateway.gateway import ToolGateway

MAX_CORRECTIONS = 1
MAX_TURNS = 12
MIN_CALL_SECONDS = 1.0


BUDGET_EXCEEDED = "token_budget_exceeded"


class StepStatus(StrEnum):
    OK = "ok"
    ABSTAINED = "abstained"
    """報告有效，但 Agent 自己說資料不足或不下結論。"""
    FAILED = "failed"


@dataclass(frozen=True, slots=True)
class RunLimits:
    max_tokens_per_run: int = 600_000
    max_seconds_per_run: float = 600.0
    max_seconds_per_call: float = 180.0
    max_output_tokens: int = 16_000


@dataclass(frozen=True, slots=True)
class AgentStep:
    role: str
    status: StepStatus
    report: AgentReport | None
    error_code: str | None
    error_detail: str | None
    attempts: int
    """產生了幾份報告（含被退回的）。"""
    usage: Usage
    model: str | None
    prompt_digest: str
    transcript: tuple[Mapping[str, Any], ...]
    """稽核用的對話紀錄：可見的文字與工具呼叫，不含模型的私有推理。"""
    duration_ms: float


class RunMeter:
    """一次審查共用的 token 與時間預算。"""

    def __init__(self, limits: RunLimits, clock: Callable[[], float] = time.monotonic) -> None:
        self.limits = limits
        self.usage = Usage()
        self._clock = clock
        self._started = clock()

    def add(self, usage: Usage) -> None:
        self.usage = self.usage + usage

    def now(self) -> float:
        return self._clock()

    def call_timeout(self) -> float:
        """下一次呼叫最多可以等幾秒；預算用完時丟出 `_Stop`。"""
        if self.usage.total_tokens >= self.limits.max_tokens_per_run:
            raise _Stop(BUDGET_EXCEEDED, "這次審查的 token 預算已經用完")
        remaining = self.limits.max_seconds_per_run - (self._clock() - self._started)
        if remaining < MIN_CALL_SECONDS:
            raise _Stop("deadline_exceeded", "這次審查超過時間上限")
        return min(remaining, self.limits.max_seconds_per_call)


class _Stop(Exception):
    def __init__(self, code: str, detail: str) -> None:
        super().__init__(detail)
        self.code = code


class AgentRunner:
    def __init__(
        self,
        provider: LLMProvider,
        prompts: PromptBundle,
        gateway: ToolGateway,
        meter: RunMeter,
        *,
        run_id: str,
        as_of: datetime,
        run_context: Mapping[str, Any],
        subject: str = "candidate_setup_id",
    ) -> None:
        self._provider = provider
        self._prompts = prompts
        self._gateway = gateway
        self._meter = meter
        self._run_id = run_id
        self._as_of = as_of
        self._run_context = run_context
        self._subject = subject

    def run(self, role: str, prior_reports: Sequence[AgentReport] = ()) -> AgentStep:
        """`LLMError.is_fatal`（例如金鑰無效）會往上拋；其餘的失敗都記在回傳的紀錄裡。"""
        opening = opening_message({**self._run_context, "role": role}, prior_reports, self._subject)
        session = _Session(role, opening, self._meter.now())
        try:
            report = self._converse(session)
        except _Stop as exc:
            return self._step(session, StepStatus.FAILED, None, exc.code, str(exc))
        except ReportRejected as exc:
            return self._step(session, StepStatus.FAILED, None, exc.code, str(exc))
        except LLMError as exc:
            if exc.is_fatal:
                raise
            return self._step(session, StepStatus.FAILED, None, exc.code, str(exc))
        if report.status == "error":
            return self._step(session, StepStatus.FAILED, report, "agent_error", report.summary)
        status = StepStatus.OK if report.status == "ok" else StepStatus.ABSTAINED
        return self._step(session, status, report, None, None)

    def _converse(self, session: "_Session") -> AgentReport:
        for _ in range(MAX_TURNS):
            response = self._generate(session)
            if response.stop is StopReason.TOOL_USE:
                session.append(UserTurn(tool_outputs=self._run_tools(session.role, response)))
                continue
            if response.stop is not StopReason.COMPLETE:
                raise _Stop(response.stop.value, response.detail or "LLM 沒有正常完成回答")
            session.attempts += 1
            try:
                report = parse_report(session.role, response.turn.text)
                verify_report(
                    report,
                    role=session.role,
                    run_id=self._run_id,
                    as_of=self._as_of,
                    gateway=self._gateway,
                )
            except ReportRejected as exc:
                if session.attempts > MAX_CORRECTIONS:
                    raise
                problems = "\n".join(f"- {item}" for item in exc.problems)
                session.append(
                    UserTurn(
                        f"The report was rejected by validation ({exc.code}):\n{problems}\n"
                        "Return a corrected report, or abstain if it cannot be supported."
                    )
                )
                continue
            return report
        raise _Stop("too_many_turns", "對話超過回合上限仍然沒有結論")

    def _generate(self, session: "_Session") -> LLMResponse:
        timeout = self._meter.call_timeout()
        response = self._provider.generate(
            LLMRequest(
                system=self._prompts.systems[session.role],
                turns=tuple(session.turns),
                tools=self._gateway.specs(session.role),
                response_schema=self._prompts.schemas[session.role],
                max_output_tokens=self._meter.limits.max_output_tokens,
            ),
            timeout_seconds=timeout,
        )
        self._meter.add(response.usage)
        session.record(response)
        return response

    def _run_tools(self, role: str, response: LLMResponse) -> tuple[ToolOutput, ...]:
        outputs: list[ToolOutput] = []
        for call in response.turn.tool_calls:
            result = self._gateway.call(role, call.name, call.arguments)
            outputs.append(ToolOutput(call.call_id, result.to_json(), is_error=not result.is_ok))
        return tuple(outputs)

    def _step(
        self,
        session: "_Session",
        status: StepStatus,
        report: AgentReport | None,
        code: str | None,
        detail: str | None,
    ) -> AgentStep:
        return AgentStep(
            role=session.role,
            status=status,
            report=report,
            error_code=code,
            error_detail=detail,
            attempts=session.attempts,
            usage=session.usage,
            model=session.model,
            prompt_digest=self._prompts.role_digest(session.role),
            transcript=tuple(session.transcript),
            duration_ms=(self._meter.now() - session.started) * 1000,
        )


class _Session:
    """一個 Agent 的對話。"""

    def __init__(self, role: str, opening: str, started: float) -> None:
        self.role = role
        self.started = started
        self.turns: list[Turn] = [UserTurn(opening)]
        self.transcript: list[Mapping[str, Any]] = [{"from": "controller", "text": opening}]
        self.usage = Usage()
        self.model: str | None = None
        self.attempts = 0

    def append(self, turn: UserTurn) -> None:
        self.turns.append(turn)
        if turn.text:
            self.transcript.append({"from": "controller", "text": turn.text})

    def record(self, response: LLMResponse) -> None:
        self.turns.append(response.turn)
        self.usage = self.usage + response.usage
        self.model = response.model
        self.transcript.append(
            {
                "from": "agent",
                "stop": response.stop.value,
                "text": response.turn.text,
                "tool_calls": [call.name for call in response.turn.tool_calls],
            }
        )
