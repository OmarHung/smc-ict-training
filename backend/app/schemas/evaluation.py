"""LLM 評估 API 的請求與回應。"""

import uuid
from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from app.modules.agents.types import Pipeline
from app.schemas.backtest import BACKTEST_NAME_PATTERN
from app.services.evaluation_jobs import MAX_REPEATS


class EvaluationRequest(BaseModel):
    """用固定的題庫測目前設定的 LLM。會呼叫 LLM（可能要花錢）。"""

    model_config = ConfigDict(extra="forbid")

    name: str = Field(pattern=BACKTEST_NAME_PATTERN)
    pipeline: Pipeline = Pipeline.SINGLE_AGENT
    repeats: int = Field(default=1, ge=1, le=MAX_REPEATS, description="每一題做幾次")
    max_total_tokens: int = Field(
        default=1_000_000, ge=1, description="整份的 token 上限；用完時沒做的題目不計分"
    )


class EvaluationOut(BaseModel):
    id: uuid.UUID
    status: str
    name: str
    pipeline: str
    repeats: int
    max_total_tokens: int
    provider: str
    model: str
    effort: str | None
    is_simulated: bool = Field(
        description="離線 provider（寫死的規則），不是 LLM；成績不能當作 LLM 能力的證據"
    )
    suite_version: str
    suite_digest: str
    prompt_digest: str | None
    tool_version: str | None
    summary: dict[str, Any] | None = Field(
        description="verdict 是 passed、failed 或 incomplete；只代表行為合格，不代表會獲利"
    )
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


class EvaluationDetailOut(EvaluationOut):
    results: list[dict[str, Any]] = Field(description="每一題的成績、報告摘要、對話與工具呼叫")
