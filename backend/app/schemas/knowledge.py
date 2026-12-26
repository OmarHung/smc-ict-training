"""知識庫 API 的 request / response schema。"""

import uuid
from datetime import datetime
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.common import StorableText, SupportedTime

Label = Annotated[StorableText, Field(min_length=1, max_length=200)]


class KnowledgeSourceRequest(BaseModel):
    """匯入一份 Markdown 來源。匯入之後要核准才可以被檢索。"""

    model_config = ConfigDict(extra="forbid")

    slug: str = Field(pattern=r"^[a-z0-9][a-z0-9_-]{0,63}$")
    version: str = Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,31}$")
    title: Label
    author: Label
    license: Label = Field(description="授權，例如 `internal`、`CC-BY-4.0`")
    permitted_uses: list[Literal["retrieval", "training"]] = Field(min_length=1, max_length=2)
    temporal_policy: Literal["static_definition", "dated"] = Field(
        description="static_definition：不隨行情改變的定義；"
        "dated：某個時間才知道的內容，分析更早的時刻時檢索不到"
    )
    available_at: SupportedTime
    content: StorableText = Field(min_length=1, max_length=500_000)


class KnowledgeSourceOut(BaseModel):
    id: uuid.UUID
    slug: str
    version: str
    title: str
    author: str
    license: str
    permitted_uses: list[str]
    temporal_policy: str
    available_at: datetime
    content_hash: str
    findings: list[str] = Field(
        description="匯入時清理掉的東西（隱藏字元、指令、連結……）；有內容時請仔細審核"
    )
    status: str
    created_by: str
    created_at: datetime
    reviewed_by: str | None
    reviewed_at: datetime | None
    revoked_at: datetime | None


class KnowledgeChunkOut(BaseModel):
    chunk_key: str
    position: int
    heading: str
    content: str
    line_start: int
    line_end: int


class KnowledgeSourceDetailOut(KnowledgeSourceOut):
    chunks: list[KnowledgeChunkOut]


class KnowledgeHitOut(BaseModel):
    chunk_id: str
    source_id: str
    source_title: str
    source_version: str
    heading: str
    content: str
    score: float
