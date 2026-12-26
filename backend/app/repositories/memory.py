"""交易記憶的查詢。"""

import uuid

from sqlalchemy import Select, select
from sqlalchemy.orm import defer

from app.models import MemoryEpisode, MemoryReflection


def episodes_stmt(origin: str | None, definition: str | None) -> Select[tuple[MemoryEpisode]]:
    """案例，決策時間最新的在前。清單不讀完整的紀錄。"""
    stmt = (
        select(MemoryEpisode)
        .order_by(MemoryEpisode.decision_at.desc(), MemoryEpisode.id.desc())
        .options(
            defer(MemoryEpisode.original),
            defer(MemoryEpisode.result),
            defer(MemoryEpisode.versions),
        )
    )
    if origin:
        stmt = stmt.where(MemoryEpisode.origin == origin)
    return stmt.where(MemoryEpisode.definition == definition) if definition else stmt


def reflections_stmt(
    episode_id: uuid.UUID | None, review_status: str | None
) -> Select[tuple[MemoryReflection]]:
    """反思，最新的在前。清單不讀對話與工具呼叫。"""
    stmt = (
        select(MemoryReflection)
        .order_by(MemoryReflection.created_at.desc(), MemoryReflection.id.desc())
        .options(
            defer(MemoryReflection.report),
            defer(MemoryReflection.transcript),
            defer(MemoryReflection.tool_calls),
        )
    )
    if episode_id:
        stmt = stmt.where(MemoryReflection.episode_id == episode_id)
    return stmt.where(MemoryReflection.review_status == review_status) if review_status else stmt
