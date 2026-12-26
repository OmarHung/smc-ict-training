"""LLM 審查與知識庫的查詢。"""

import uuid

from sqlalchemy import Select, func, select
from sqlalchemy.orm import defer

from app.core.jobs import JobStatus
from app.models import (
    AgentRun,
    AgentStepRecord,
    KnowledgeChunkRecord,
    KnowledgeSource,
    ReviewSet,
    ToolCallRow,
)


def review_sets_stmt() -> Select[tuple[ReviewSet]]:
    """審查，最新的在前。清單不讀完整的設定。"""
    ordered = select(ReviewSet).order_by(ReviewSet.created_at.desc(), ReviewSet.id.desc())
    return ordered.options(defer(ReviewSet.spec))


def active_review_count_stmt() -> Select[tuple[int]]:
    active = (JobStatus.PENDING.value, JobStatus.RUNNING.value)
    return select(func.count()).select_from(ReviewSet).where(ReviewSet.status.in_(active))


def reviewed_count_stmt(review_set_id: uuid.UUID) -> Select[tuple[int]]:
    return select(func.count()).select_from(AgentRun).where(AgentRun.review_set_id == review_set_id)


def runs_stmt(review_set_id: uuid.UUID, outcome: str | None) -> Select[tuple[AgentRun]]:
    """一份審查裡的每一次分析，依時間先後。清單不讀快照。"""
    stmt = (
        select(AgentRun)
        .where(AgentRun.review_set_id == review_set_id)
        .order_by(AgentRun.as_of, AgentRun.setup_id)
        .options(defer(AgentRun.snapshot), defer(AgentRun.run_context))
    )
    return stmt.where(AgentRun.outcome == outcome) if outcome else stmt


def steps_stmt(run_id: uuid.UUID) -> Select[tuple[AgentStepRecord]]:
    return (
        select(AgentStepRecord)
        .where(AgentStepRecord.run_id == run_id)
        .order_by(AgentStepRecord.position)
    )


def tool_calls_stmt(run_id: uuid.UUID) -> Select[tuple[ToolCallRow]]:
    return select(ToolCallRow).where(ToolCallRow.run_id == run_id).order_by(ToolCallRow.sequence)


def sources_stmt() -> Select[tuple[KnowledgeSource]]:
    return select(KnowledgeSource).order_by(
        KnowledgeSource.created_at.desc(), KnowledgeSource.id.desc()
    )


def source_chunks_stmt(source_id: uuid.UUID) -> Select[tuple[KnowledgeChunkRecord]]:
    return (
        select(KnowledgeChunkRecord)
        .where(KnowledgeChunkRecord.source_id == source_id)
        .order_by(KnowledgeChunkRecord.position)
    )
