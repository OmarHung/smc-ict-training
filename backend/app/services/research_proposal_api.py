"""研究草案 API 的應用層流程（async）。只建立、派送、審核與查詢；API 行程不呼叫 LLM。"""

import uuid
from collections.abc import Callable
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.errors import AppError, NotFoundError
from app.models import ResearchProposal
from app.schemas.research import ProposalDetailOut, ProposalOut, ProposalRequest
from app.services.audit import record_audit
from app.services.job_dispatch import JobDispatcher, dispatch_all
from app.services.research_proposals import (
    REGISTERED,
    RUN_PROPOSAL_TASK,
    ProposalConflictError,
    ProposalNotFoundError,
    create_proposal,
    register_proposal,
    reject_proposal,
)
from app.services.review_jobs import ReviewJobError, provider_identity

JOB_DESCRIPTION = "研究草案"


def _out[T: ProposalOut](schema: type[T], record: ResearchProposal) -> T:
    return schema(**{name: getattr(record, name) for name in schema.model_fields})


async def _change(
    db: AsyncSession, change: Callable[[Session], ResearchProposal]
) -> ResearchProposal:
    try:
        return await db.run_sync(change)
    except ProposalConflictError as exc:
        raise AppError("PROPOSAL_CONFLICT", str(exc), status_code=409) from exc
    except ProposalNotFoundError as exc:
        raise NotFoundError(str(exc)) from exc


def _audit(
    db: AsyncSession,
    record: ResearchProposal,
    action: str,
    actor: str,
    request_ip: str | None,
    detail: dict[str, Any],
) -> None:
    record_audit(
        db,
        actor=actor,
        action=f"research.proposal.{action}",
        target_type=record.__tablename__,
        target_id=str(record.id),
        request_ip=request_ip,
        detail=detail,
    )


async def request_proposal(
    db: AsyncSession,
    request: ProposalRequest,
    *,
    settings: Settings,
    actor: str,
    request_ip: str | None,
    dispatch: JobDispatcher,
) -> ProposalOut:
    """建立草案並寫入稽核紀錄（同一個交易）→ 派送給 worker。"""
    try:
        identity = provider_identity(settings)
    except ReviewJobError as exc:
        raise AppError("LLM_NOT_CONFIGURED", str(exc), status_code=409) from exc
    record = await _change(
        db,
        lambda session: create_proposal(
            session, identity=identity, focus=request.focus, requested_by=actor
        ),
    )
    detail = {"provider": record.provider, "model": record.model, "focus": record.focus}
    _audit(db, record, "request", actor, request_ip, detail)
    await db.commit()
    await dispatch_all(db, [record], RUN_PROPOSAL_TASK, dispatch, description=JOB_DESCRIPTION)
    return _out(ProposalOut, record)


async def list_proposals(db: AsyncSession, *, limit: int) -> list[ProposalOut]:
    """最新的在前；被擋下與退回的也列出來。"""
    stmt = (
        select(ResearchProposal)
        .order_by(ResearchProposal.created_at.desc(), ResearchProposal.id.desc())
        .limit(limit)
    )
    return [_out(ProposalOut, record) for record in await db.scalars(stmt)]


async def get_proposal(db: AsyncSession, proposal_id: uuid.UUID) -> ProposalDetailOut:
    record = await db.get(ResearchProposal, proposal_id)
    if record is None:
        raise NotFoundError(f"找不到研究草案 {proposal_id}")
    return _out(ProposalDetailOut, record)


async def review(
    db: AsyncSession,
    proposal_id: uuid.UUID,
    *,
    to: str,
    note: str | None,
    actor: str,
    request_ip: str | None,
) -> ProposalOut:
    """登記或退回。登記不會派送任何工作。"""
    decide = register_proposal if to == REGISTERED else reject_proposal
    record = await _change(db, lambda session: decide(session, proposal_id, actor=actor, note=note))
    action = "register" if to == REGISTERED else "reject"
    _audit(
        db, record, action, actor, request_ip, {"note": note, "registration": record.registration}
    )
    await db.commit()
    return _out(ProposalOut, record)
