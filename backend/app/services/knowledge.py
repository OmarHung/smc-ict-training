"""知識庫的治理：匯入 → 人工核准 → 可以檢索 → 撤回。

同步函式：API 以 `run_sync` 呼叫，worker 與命令列工具直接呼叫。都不 commit，由呼叫端負責。
"""

import hashlib
import re
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime

from sqlalchemy import insert, select
from sqlalchemy.orm import Session

from app.models import KnowledgeChunkRecord, KnowledgeSource
from app.modules.knowledge.chunking import split_markdown
from app.modules.knowledge.index import KnowledgeChunk, KnowledgeIndex, TemporalPolicy
from app.modules.knowledge.sanitize import sanitize

RETRIEVAL, TRAINING = "retrieval", "training"
PENDING, APPROVED, REVOKED = "pending", "approved", "revoked"
SLUG = re.compile(r"[a-z0-9][a-z0-9_-]{0,63}")
VERSION = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,31}")
MAX_CONTENT_CHARS = 500_000


class KnowledgeError(ValueError):
    """訊息可以直接告訴使用者。"""


@dataclass(frozen=True, slots=True)
class SourceDraft:
    slug: str
    version: str
    title: str
    author: str
    license: str
    permitted_uses: tuple[str, ...]
    temporal_policy: TemporalPolicy
    available_at: datetime
    content: str


def _digest(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def _check(draft: SourceDraft) -> None:
    if not SLUG.fullmatch(draft.slug) or not VERSION.fullmatch(draft.version):
        raise KnowledgeError("slug 只能用小寫英數字、底線與連字號；version 還可以有大寫與點")
    if not draft.permitted_uses or not set(draft.permitted_uses) <= {RETRIEVAL, TRAINING}:
        raise KnowledgeError("permitted_uses 至少要有 retrieval、training 其中一個")
    if draft.available_at.tzinfo is None:
        raise KnowledgeError("available_at 必須包含時區")
    if len(draft.content) > MAX_CONTENT_CHARS:
        raise KnowledgeError(f"內容最多 {MAX_CONTENT_CHARS} 個字元")


def ingest_source(session: Session, draft: SourceDraft, *, actor: str) -> KnowledgeSource:
    """清理、切分並存成等待審核的來源。同一個 slug 與 version 只能匯入一次。"""
    _check(draft)
    existing = select(KnowledgeSource.id).where(
        KnowledgeSource.slug == draft.slug, KnowledgeSource.version == draft.version
    )
    if session.scalar(existing) is not None:
        raise KnowledgeError(f"{draft.slug} 的 {draft.version} 已經匯入過；內容有改變請用新的版本")
    cleaned = sanitize(draft.content)
    chunks = split_markdown(cleaned.text)
    if not chunks:
        raise KnowledgeError("清理之後沒有任何內容")
    source = KnowledgeSource(
        id=uuid.uuid4(),
        slug=draft.slug,
        version=draft.version,
        title=draft.title,
        author=draft.author,
        license=draft.license,
        permitted_uses=sorted(set(draft.permitted_uses)),
        temporal_policy=draft.temporal_policy,
        available_at=draft.available_at,
        content_hash=_digest(cleaned.text),
        findings=list(cleaned.findings),
        status=PENDING,
        created_by=actor,
    )
    session.add(source)
    session.flush()
    rows = [
        {
            "source_id": source.id,
            "chunk_key": f"{draft.slug}@{draft.version}#{chunk.position}",
            "position": chunk.position,
            "heading": chunk.heading,
            "content": chunk.content,
            "content_hash": _digest(f"{chunk.heading}\n{chunk.content}"),
            "line_start": chunk.line_start,
            "line_end": chunk.line_end,
        }
        for chunk in chunks
    ]
    session.execute(insert(KnowledgeChunkRecord), rows)
    return source


def _locked(session: Session, source_id: uuid.UUID) -> KnowledgeSource:
    source = session.scalar(
        select(KnowledgeSource).where(KnowledgeSource.id == source_id).with_for_update()
    )
    if source is None:
        raise LookupError(f"找不到知識來源 {source_id}")
    return source


def approve_source(session: Session, source_id: uuid.UUID, *, actor: str) -> KnowledgeSource:
    source = _locked(session, source_id)
    if source.status != PENDING:
        raise KnowledgeError(f"只有等待審核的來源可以核准（目前是 {source.status}）")
    source.status = APPROVED
    source.reviewed_by = actor
    source.reviewed_at = datetime.now(UTC)
    return source


def revoke_source(session: Session, source_id: uuid.UUID, *, actor: str) -> KnowledgeSource:
    """撤回之後不再被檢索；紀錄保留，過去的審查才查得到引用的內容。"""
    source = _locked(session, source_id)
    if source.status == REVOKED:
        raise KnowledgeError("這份來源已經撤回")
    source.status = REVOKED
    source.reviewed_by = actor
    source.revoked_at = datetime.now(UTC)
    return source


def load_index(session: Session) -> KnowledgeIndex:
    """目前可以檢索的所有段落。"""
    rows = session.execute(
        select(KnowledgeChunkRecord, KnowledgeSource)
        .join(KnowledgeSource, KnowledgeSource.id == KnowledgeChunkRecord.source_id)
        .where(
            KnowledgeSource.status == APPROVED,
            KnowledgeSource.permitted_uses.contains([RETRIEVAL]),
        )
    )
    return KnowledgeIndex(
        KnowledgeChunk(
            chunk_id=chunk.chunk_key,
            source_id=source.slug,
            source_title=source.title,
            source_version=source.version,
            heading=chunk.heading,
            content=chunk.content,
            content_hash=chunk.content_hash,
            temporal_policy=source.temporal_policy,  # type: ignore[arg-type]
            available_at=source.available_at,
        )
        for chunk, source in rows
    )
