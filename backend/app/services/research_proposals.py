"""研究草案：請本機 LLM 提出、由程式檢查、人工登記或退回。API 與 worker 共用。

登記之後內容固定，**不會執行**：2020～2026 年的行情已經看過很多次，要等新的行情累積夠了
才檢驗。這個模組刻意不匯入任何執行實驗的程式。
"""

import uuid
from datetime import timedelta
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.jobs import JobStatus
from app.core.jsonable import storable
from app.models import ResearchExperiment, ResearchProposal
from app.modules.agents.research import ResearchBrief, prompt_digest, propose
from app.modules.llm.provider import LLMError, LLMProvider
from app.modules.research.catalog import FEATURES, PATTERNS, POLICY, RESULT_VERSION
from app.modules.research.prior import CLOSED_FEATURES, PRIOR_RESULTS
from app.modules.research.proposals import (
    TIMEFRAME_VALUES,
    Limits,
    ProposalDraft,
    Shape,
    draft_digest,
    review_draft,
    stored_shapes,
)
from app.services.job_runner import JobKind, fail_interrupted_jobs, run_job, utc_now
from app.services.knowledge import load_index
from app.services.llm_usage import add_usage
from app.services.research_jobs import current_standards, lock_registry, used_trials
from app.services.review_jobs import ProviderIdentity, provider_problem

RUN_PROPOSAL_TASK = "research.propose"
DRAFT, BLOCKED, REGISTERED, REJECTED = "draft", "blocked", "registered", "rejected"
LOCAL_PROVIDERS = frozenset({"ollama", "offline"})
"""只接受不會產生 API 費用的 provider。"""
STALE_AFTER = timedelta(minutes=30)
"""佇列遺失的工作會停在 pending；超過這段時間就不再擋住新的草案。"""
STOPPED_MESSAGE = "超過時間上限，沒有產生草案。可以再請 LLM 提一次"
_ACTIVE = (JobStatus.PENDING.value, JobStatus.RUNNING.value)
_RECENT_IDEAS = 12
_REFERENCES = 3
_REFERENCE_CHARS = 500


class ProposalError(Exception):
    """可以直接告訴使用者的錯誤（訊息不含內部細節）。"""


class ProposalNotFoundError(LookupError):
    pass


class ProposalAlreadyRunningError(RuntimeError):
    """同一份草案正由另一個執行者執行中。"""


class ProposalConflictError(Exception):
    """目前的狀態不能做這個動作。"""


PROPOSAL_JOB = JobKind(
    model=ResearchProposal,
    noun="研究草案",
    user_error=ProposalError,
    not_found=ProposalNotFoundError,
    already_running=ProposalAlreadyRunningError,
    interrupted_message="執行中斷：worker 在完成前停止，沒有產生草案。可以再請 LLM 提一次",
)


# ---- 現況 ----
def reserved_trials(session: Session) -> int:
    """已經登記、還沒檢驗的草案總共有幾組條件。"""
    stmt = select(func.coalesce(func.sum(ResearchProposal.trial_count), 0)).where(
        ResearchProposal.review_status == REGISTERED
    )
    return int(session.scalar(stmt) or 0)


def _known_shapes(session: Session, *, exclude: uuid.UUID) -> dict[Shape, str]:
    """做過的實驗，以及提過的草案（包含退回的）。程式擋下的不算：它沒有被審核過。"""
    found: dict[Shape, str] = {}
    for record in session.scalars(select(ResearchExperiment)):
        for shape in stored_shapes(record.pattern, record.timeframe, record.variants):
            found[shape] = f"實驗 {record.name}"
    stmt = select(ResearchProposal).where(
        ResearchProposal.review_status.in_((DRAFT, REGISTERED, REJECTED)),
        ResearchProposal.id != exclude,
    )
    for item in session.scalars(stmt):
        content = item.proposal or {}
        for shape in stored_shapes(content["pattern"], content["timeframe"], content["variants"]):
            found[shape] = f"草案 {content['title']}"
    return found


def _limits(session: Session, record: ResearchProposal, references: tuple[str, ...]) -> Limits:
    return Limits(
        evidence_ids=(*(item.key for item in PRIOR_RESULTS), *references),
        known_shapes=_known_shapes(session, exclude=record.id),
        trials_left=POLICY.max_trials - used_trials(session) - reserved_trials(session),
    )


# ---- 給 LLM 的內容 ----
def _catalog() -> dict[str, Any]:
    return {
        "patterns": {item.key: item.label for item in PATTERNS.values()},
        "timeframes": list(TIMEFRAME_VALUES),
        "features": {
            item.key: {
                "meaning": item.description,
                "allowed": list(item.choices) or item.kind.value,
                **({"range": [item.low, item.high]} if item.low is not None else {}),
            }
            for item in FEATURES.values()
        },
    }


def _previous_ideas(known: dict[Shape, str]) -> list[str]:
    """最近提過的內容，只留型態、時間框架與特徵。"""
    ideas = [
        f"{pattern} {timeframe}: {' + '.join(name for name, _, _ in conditions) or 'none'}"
        for pattern, timeframe, conditions in known
    ]
    return list(dict.fromkeys(ideas))[-_RECENT_IDEAS:]


def _references(session: Session, focus: str | None) -> tuple[dict[str, str], ...]:
    """核准過的知識段落。知識庫是空的時候沒有，不影響提案。"""
    query = focus or "displacement liquidity market structure"
    hits = load_index(session).search(query, as_of=utc_now(), top_k=_REFERENCES)
    return tuple(
        {
            "id": hit.chunk.chunk_id,
            "title": hit.chunk.source_title,
            "text": hit.chunk.content[:_REFERENCE_CHARS],
        }
        for hit in hits
    )


def research_brief(session: Session, record: ResearchProposal) -> ResearchBrief:
    references = _references(session, record.focus)
    limits = _limits(session, record, tuple(item["id"] for item in references))
    context = {
        "catalog": _catalog(),
        "past_results": [{"id": item.key, "summary": item.summary} for item in PRIOR_RESULTS],
        "closed_single_features": {
            f"{pattern} {timeframe}": sorted(features)
            for (pattern, timeframe), features in CLOSED_FEATURES.items()
        },
        "previous_ideas": _previous_ideas(dict(limits.known_shapes)),
        "reviewer_focus": record.focus,
    }
    return ResearchBrief(context, references, limits)


# ---- 建立與執行 ----
def create_proposal(
    session: Session, *, identity: ProviderIdentity, focus: str | None, requested_by: str
) -> ResearchProposal:
    """一次只寫一份：同時寫的兩份互相看不到，會提出相同的想法。"""
    if identity.provider not in LOCAL_PROVIDERS:
        raise ProposalConflictError("研究草案只能用本機模型（LLM_PROVIDER=ollama），不呼叫付費 API")
    lock_registry(session)
    active = select(ResearchProposal.id).where(
        ResearchProposal.status.in_(_ACTIVE),
        ResearchProposal.created_at > utc_now() - STALE_AFTER,
    )
    if session.scalar(active.limit(1)) is not None:
        raise ProposalConflictError("已經有一份草案正在寫，請等它完成")
    record = ResearchProposal(
        id=uuid.uuid4(),
        focus=focus,
        provider=identity.provider,
        model=identity.model,
        effort=identity.effort,
        provider_profile=identity.profile,
        is_simulated=identity.is_simulated,
        trial_count=0,
        input_tokens=0,
        output_tokens=0,
        cache_read_tokens=0,
        cache_write_tokens=0,
        status=JobStatus.PENDING.value,
        attempts=0,
        requested_by=requested_by,
        created_at=utc_now(),
    )
    session.add(record)
    session.flush()
    return record


def run_proposal(
    session: Session,
    proposal_id: uuid.UUID,
    *,
    provider: LLMProvider,
    stop_errors: tuple[type[Exception], ...] = (),
) -> ResearchProposal:
    """執行一份草案。失敗時把狀態與錯誤訊息寫回，再把例外往上拋。"""

    def execute(record: ResearchProposal, _: float) -> None:
        try:
            _write(session, record, provider)
        except stop_errors as exc:
            raise ProposalError(STOPPED_MESSAGE) from exc
        except LLMError as exc:
            raise ProposalError(str(exc)) from exc

    return run_job(session, PROPOSAL_JOB, proposal_id, execute)


def _write(session: Session, record: ResearchProposal, provider: LLMProvider) -> None:
    problem = provider_problem(record, provider, noun="草案")
    if problem:
        raise ProposalError(problem)
    brief = research_brief(session, record)
    session.commit()  # 等 LLM 回答的期間不佔著交易
    found = propose(brief, provider)
    add_usage(record, found.usage)
    record.prompt_digest = prompt_digest()
    record.transcript = storable(found.transcript)
    session.commit()  # 之後判定失敗會 rollback：對話紀錄不可以跟著不見
    if found.error is not None:
        raise ProposalError(f"沒有可用的草案：{storable(found.error)}")
    if found.draft is None:
        raise ProposalError(f"草案的格式不正確：{storable('；'.join(found.problems))}")
    record.proposal = storable(found.draft.model_dump(mode="json"))
    record.trial_count = len(found.draft.variants)
    record.problems = list(found.problems)
    record.review_status = BLOCKED if found.problems else DRAFT


# ---- 人工審核 ----
def _locked_draft(session: Session, proposal_id: uuid.UUID) -> ResearchProposal:
    stmt = select(ResearchProposal).where(ResearchProposal.id == proposal_id).with_for_update()
    record = session.scalar(stmt.execution_options(populate_existing=True))
    if record is None:
        raise ProposalNotFoundError(f"找不到研究草案 {proposal_id}")
    if record.review_status != DRAFT:
        current = record.review_status or "尚未完成"
        raise ProposalConflictError(f"只有等待審核的草案可以審核（目前是 {current}）")
    return record


def _sign(record: ResearchProposal, status: str, actor: str, note: str | None) -> None:
    record.review_status = status
    record.reviewed_by = actor
    record.reviewed_at = utc_now()
    record.review_note = note


def register_proposal(
    session: Session, proposal_id: uuid.UUID, *, actor: str, note: str | None
) -> ResearchProposal:
    """核准並登記：固定內容與當下的標準。等審核的期間可能有別的登記，所以再檢查一次。"""
    lock_registry(session)
    record = _locked_draft(session, proposal_id)
    draft = _stored_draft(record)
    limits = _limits(session, record, draft.evidence_ids)
    problems = review_draft(draft, limits)
    if problems:
        raise ProposalConflictError(f"現在不能登記：{'；'.join(problems)}")
    record.registration = {
        "digest": draft_digest(draft),
        "catalog_version": RESULT_VERSION,
        **current_standards(),
    }
    _sign(record, REGISTERED, actor, note)
    return record


def _stored_draft(record: ResearchProposal) -> ProposalDraft:
    """存下來的草案；清單在這段期間改過時可能已經不能用。"""
    try:
        draft = ProposalDraft.model_validate(record.proposal)
        draft.parsed_variants()
    except ValueError as exc:
        raise ProposalConflictError("草案的內容不符合目前的清單，請退回") from exc
    return draft


def reject_proposal(
    session: Session, proposal_id: uuid.UUID, *, actor: str, note: str | None
) -> ResearchProposal:
    """退回。紀錄會保留，之後也不會再接受相同的想法。"""
    record = _locked_draft(session, proposal_id)
    _sign(record, REJECTED, actor, note)
    return record


def fail_interrupted_proposals(session: Session) -> list[uuid.UUID]:
    return fail_interrupted_jobs(session, PROPOSAL_JOB)
