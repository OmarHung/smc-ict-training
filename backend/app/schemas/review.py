"""LLM 審查 API 的 request / response schema。"""

import uuid
from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from app.modules.agents.types import Pipeline
from app.schemas.backtest import BACKTEST_NAME_PATTERN


class ReviewSetRequest(BaseModel):
    """對一份回測設定裡每個成立的 Setup 執行 Agent 審查。啟用真正的 LLM 時會產生費用。"""

    model_config = ConfigDict(extra="forbid")

    name: str = Field(pattern=BACKTEST_NAME_PATTERN, description="方便辨識的名稱（可以重複）")
    spec: dict[str, Any] = Field(description="回測設定，不可以包含 llm_reviews")
    pipeline: Pipeline = Field(
        default=Pipeline.MULTI_AGENT,
        description="multi_agent：各角色分工；single_agent：一個 Agent 用同樣的工具（對照組）",
    )
    max_setups: int = Field(
        default=100, ge=1, description="成立的 Setup 超過這個數量就不執行，避免意外的費用"
    )
    max_total_tokens: int = Field(
        default=5_000_000,
        ge=1,
        description="整份審查的 token 上限；用完之後剩下的 Setup 一律記成 abstain",
    )


class ReviewSetOut(BaseModel):
    id: uuid.UUID
    status: str
    name: str
    spec_fingerprint: str
    pipeline: str
    provider: str
    model: str
    effort: str | None
    is_simulated: bool = Field(
        description="離線 provider（寫死的規則），不是 LLM；結果不能當作 LLM 能力的證據"
    )
    knowledge_cutoff: datetime | None = Field(
        description="宣告的模型知識截止日；之後的行情才算樣本外"
    )
    max_setups: int
    max_total_tokens: int
    setup_count: int | None = Field(description="成立的 Setup 數量；還沒偵測時是空值")
    outcome_counts: dict[str, int] | None = Field(description="完成之後各種結論的數量")
    input_tokens: int
    output_tokens: int
    cache_read_tokens: int
    cache_write_tokens: int
    estimated_cost_usd: float | None = Field(description="沒有設定價格時是空值")
    attempts: int
    error_message: str | None
    requested_by: str
    created_at: datetime
    started_at: datetime | None
    finished_at: datetime | None


class ReviewSetDetailOut(ReviewSetOut):
    spec: dict[str, Any]
    reviewed_count: int = Field(description="已經完成的 Setup 數量（執行中的進度）")
    prompt_digest: str | None
    knowledge_digest: str | None
    tool_version: str | None
    source_data_version: str | None


class AgentRunOut(BaseModel):
    id: uuid.UUID
    setup_id: str
    symbol: str
    as_of: datetime
    snapshot_id: str
    outcome: str
    reason: str
    detail: str
    states: list[str]
    total_tokens: int
    created_at: datetime


class AgentStepOut(BaseModel):
    position: int
    role: str
    status: str
    attempts: int
    model: str | None
    prompt_digest: str
    report: dict[str, Any] | None
    error_code: str | None
    error_detail: str | None
    transcript: list[dict[str, Any]] = Field(description="可見的對話與工具名稱，不含模型的私有推理")
    usage: dict[str, int]
    duration_ms: float


class ToolCallOut(BaseModel):
    sequence: int
    role: str
    tool: str
    status: str
    arguments: Any | None
    result: dict[str, Any]
    latency_ms: float


class AgentRunDetailOut(AgentRunOut):
    review_set_id: uuid.UUID
    run_context: dict[str, Any]
    snapshot: dict[str, Any]
    steps: list[AgentStepOut]
    tool_calls: list[ToolCallOut]


class ReviewOptionsOut(BaseModel):
    is_enabled: bool
    provider: str
    model: str | None
    is_simulated: bool
    knowledge_cutoff: datetime | None
    pipelines: list[str]
    max_setups: int
    max_total_tokens: int
