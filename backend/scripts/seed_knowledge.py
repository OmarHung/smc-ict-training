"""把專案自己的規則文件匯入知識庫（等待審核）。

用法（在 repo 根目錄之外也可以）：`cd backend && uv run python -m scripts.seed_knowledge`

只匯入定義：`docs/strategies/ICT_MODELS.md` 裡「真實資料上的觀察」那一章是研究結果，
放進知識庫會讓分析過去的 Agent 看到未來的結論，所以排除。匯入之後要核准才會被使用
（`POST /api/v1/knowledge/sources/{id}/approve`）。文件內容改變時，版本會自動不同。
"""

import argparse
import hashlib
import logging
import re
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from app.core.config import REPO_ROOT
from app.database.session import session_scope
from app.services.audit import record_audit
from app.services.knowledge import KnowledgeError, SourceDraft, ingest_source

logger = logging.getLogger(__name__)
ACTOR = "seed_knowledge"
AUTHORED_AT = datetime(2026, 12, 26, tzinfo=UTC)
# 標題含有這些詞的章節是結果，不是定義
RESULT_HEADINGS = ("觀察", "結果", "驗證紀錄")
_HEADING = re.compile(r"^(#{1,6})\s+(.*)$")


@dataclass(frozen=True, slots=True)
class Document:
    slug: str
    title: str
    path: str


DOCUMENTS = (
    Document("smc-rules", "SMC / ICT 規則的定義", "docs/concepts/SMC_RULES.md"),
    Document("ict-models", "ICT 進場模型的定義", "docs/strategies/ICT_MODELS.md"),
)


def definitions_only(text: str) -> str:
    """去掉標題屬於研究結果的章節（連同它底下的小節）。"""
    kept: list[str] = []
    skipped_level: int | None = None
    for line in text.splitlines():
        found = _HEADING.match(line)
        if found is not None:
            level = len(found.group(1))
            if skipped_level is not None and level <= skipped_level:
                skipped_level = None
            if skipped_level is None and any(word in found.group(2) for word in RESULT_HEADINGS):
                skipped_level = level
        if skipped_level is None:
            kept.append(line)
    return "\n".join(kept)


def draft_of(document: Document, root: Path) -> SourceDraft:
    content = definitions_only((root / document.path).read_text(encoding="utf-8"))
    return SourceDraft(
        slug=document.slug,
        version=hashlib.sha256(content.encode()).hexdigest()[:12],
        title=document.title,
        author="project",
        license="internal",
        permitted_uses=("retrieval", "training"),
        temporal_policy="static_definition",
        available_at=AUTHORED_AT,
        content=content,
    )


def main() -> None:
    parser = argparse.ArgumentParser(description="匯入專案的規則文件（等待審核）")
    parser.add_argument("--root", type=Path, default=REPO_ROOT, help="repo 根目錄")
    root = parser.parse_args().root
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    for document in DOCUMENTS:
        draft = draft_of(document, root)
        try:
            with session_scope() as session:
                source = ingest_source(session, draft, actor=ACTOR)
                record_audit(
                    session,
                    actor=ACTOR,
                    action="knowledge.source.ingest",
                    target_type="knowledge_source",
                    target_id=str(source.id),
                    detail={"slug": draft.slug, "version": draft.version},
                )
                logger.info("已匯入 %s %s，等待審核：%s", draft.slug, draft.version, source.id)
        except KnowledgeError as exc:
            logger.info("略過 %s：%s", draft.slug, exc)


if __name__ == "__main__":
    main()
