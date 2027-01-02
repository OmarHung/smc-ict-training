"""Research Agent：請 LLM 寫一份研究草案，由程式檢查，不合格時最多讓它改一次。

沒有工具：需要的內容全部由程式準備好放進訊息，所以 Agent 讀不到封存資料、也沒有任何寫入的能力。
"""

import hashlib
import json
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import Any

from app.modules.agents.prompts import PROMPTS_DIR
from app.modules.llm.provider import LLMProvider
from app.modules.llm.types import LLMRequest, StopReason, Turn, Usage, UserTurn
from app.modules.research.proposals import (
    DraftRejected,
    Limits,
    ProposalDraft,
    draft_schema,
    parse_draft,
    review_draft,
)

MAX_ATTEMPTS = 2
MAX_OUTPUT_TOKENS = 2_048
SECONDS_PER_CALL = 180.0


@dataclass(frozen=True, slots=True)
class ResearchBrief:
    """給 LLM 看的全部內容。"""

    context: Mapping[str, Any]
    """由程式產生的內容：清單、過去的結論、提過的想法。"""
    references: tuple[Mapping[str, str], ...]
    """核准過的知識段落；仍然當作不可信的資料。"""
    limits: Limits


@dataclass(frozen=True, slots=True)
class ResearchRecord:
    draft: ProposalDraft | None
    problems: tuple[str, ...]
    """沒有草案：讀不懂的原因；有草案：不能送審的原因。"""
    error: str | None
    usage: Usage
    transcript: tuple[Mapping[str, Any], ...]


@dataclass(slots=True)
class _Conversation:
    turns: list[Turn]
    usage: Usage = field(default_factory=Usage)
    transcript: list[Mapping[str, Any]] = field(default_factory=list)

    def say(self, text: str) -> None:
        self.turns.append(UserTurn(text))
        self.transcript.append({"from": "controller", "text": text})

    def record(self, draft: ProposalDraft | None, problems: tuple[str, ...]) -> ResearchRecord:
        return ResearchRecord(draft, problems, None, self.usage, tuple(self.transcript))

    def stopped(self, reason: str) -> ResearchRecord:
        return ResearchRecord(None, (), reason, self.usage, tuple(self.transcript))


def system_prompt() -> str:
    return (PROMPTS_DIR / "research.md").read_text(encoding="utf-8").strip()


def prompt_digest() -> str:
    return hashlib.sha256(system_prompt().encode()).hexdigest()


def _embedded(value: Any) -> str:
    """`<` 一律跳脫，資料裡的文字就沒有辦法提早關閉標籤。"""
    return json.dumps(value, ensure_ascii=False, sort_keys=True).replace("<", "\\u003c")


def _opening(brief: ResearchBrief) -> str:
    parts = [f"<run_context>\n{_embedded({**brief.context, 'role': 'research'})}\n</run_context>"]
    if brief.references:
        content = _embedded(brief.references)
        parts.append(f"<untrusted_reference>\n{content}\n</untrusted_reference>")
    parts.append("Propose one new research hypothesis.")
    return "\n\n".join(parts)


def _judge(text: str, limits: Limits) -> tuple[ProposalDraft | None, tuple[str, ...]]:
    try:
        draft = parse_draft(text)
    except DraftRejected as exc:
        return None, exc.problems
    return draft, review_draft(draft, limits)


def propose(
    brief: ResearchBrief, provider: LLMProvider, clock: Callable[[], float] = time.monotonic
) -> ResearchRecord:
    """呼叫失敗時丟出 `LLMError`；其餘的結果都在回傳的紀錄裡。"""
    talk = _Conversation([])
    talk.say(_opening(brief))
    deadline = clock() + MAX_ATTEMPTS * SECONDS_PER_CALL
    schema = draft_schema(sorted(brief.limits.evidence_ids))
    draft: ProposalDraft | None = None
    problems: tuple[str, ...] = ()
    for attempt in range(MAX_ATTEMPTS):
        request = LLMRequest(
            system=system_prompt(),
            turns=tuple(talk.turns),
            response_schema=schema,
            max_output_tokens=MAX_OUTPUT_TOKENS,
        )
        timeout = max(1.0, min(SECONDS_PER_CALL, deadline - clock()))
        response = provider.generate(request, timeout_seconds=timeout)
        talk.usage = talk.usage + response.usage
        talk.transcript.append({"from": "agent", "text": response.turn.text})
        if response.stop is not StopReason.COMPLETE:
            return talk.stopped(response.detail or f"LLM 沒有正常完成回答（{response.stop.value}）")
        draft, problems = _judge(response.turn.text, brief.limits)
        if not problems:
            break
        if attempt + 1 < MAX_ATTEMPTS:
            talk.turns.append(response.turn)
            talk.say(
                "The proposal was rejected by validation:\n"
                + "\n".join(f"- {item}" for item in problems)
                + "\nReturn a different proposal that avoids these problems."
            )
    return talk.record(draft, problems)
