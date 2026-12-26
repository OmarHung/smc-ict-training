"""交易記憶 API 的 request / response schema。"""

import uuid
from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.common import StorableText


class ReflectionRequest(BaseModel):
    """請 Reflection Agent 檢討一個案例。會呼叫設定的 LLM（可能要花錢）。"""

    model_config = ConfigDict(extra="forbid")

    max_total_tokens: int = Field(default=100_000, ge=1)


class ReflectionReviewRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    note: StorableText | None = Field(
        default=None, max_length=2000, description="審核者的補充；核准之後會一起被檢索到"
    )


class MemoryEpisodeOut(BaseModel):
    id: uuid.UUID
    origin: str = Field(description="review：LLM 審查；paper：模擬交易")
    agent_run_id: uuid.UUID | None
    account_id: uuid.UUID | None
    setup_id: str
    symbol: str
    definition: str
    timeframe: str
    direction: str
    trend: str | None
    volatility: str | None
    sessions: list[str]
    decision: str
    decision_reason: str
    decision_at: datetime
    available_at: datetime = Field(description="結果成為已知的時刻；更早的分析查不到這個案例")
    outcome: str
    net_r: float | None
    is_hypothetical: bool = Field(description="假設照計畫下單的結果，不是模擬帳戶裡成交過的")
    is_simulated: bool = Field(description="決定由離線 provider（不是 LLM）做的")
    created_at: datetime


class MemoryReflectionOut(BaseModel):
    id: uuid.UUID
    episode_id: uuid.UUID
    status: str
    review_status: str | None
    provider: str
    model: str
    effort: str | None
    is_simulated: bool
    max_total_tokens: int
    input_tokens: int
    output_tokens: int
    cache_read_tokens: int
    cache_write_tokens: int
    estimated_cost_usd: float | None
    attempts: int
    error_message: str | None
    requested_by: str
    created_at: datetime
    started_at: datetime | None
    finished_at: datetime | None
    review_note: str | None
    reviewed_by: str | None
    reviewed_at: datetime | None
    revoked_at: datetime | None


class MemoryReflectionDetailOut(MemoryReflectionOut):
    prompt_digest: str | None
    report: dict[str, Any] | None
    transcript: list[dict[str, Any]] | None
    tool_calls: list[dict[str, Any]] | None


class MemoryEpisodeDetailOut(MemoryEpisodeOut):
    definition_version: str
    original: dict[str, Any] = Field(description="決策當時的紀錄，不含之後才知道的事")
    result: dict[str, Any]
    versions: dict[str, Any]
    reflections: list[MemoryReflectionOut]


class MemorySearchOut(BaseModel):
    episodes: list[dict[str, Any]] = Field(description="與 Agent 看到的內容相同")
    summary: dict[str, Any] = Field(description="全部符合條件的案例的統計，不只是列出來的")
