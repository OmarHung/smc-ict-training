"""旁觀模擬交易 API 的 request / response schema。"""

import uuid
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from app.modules.agents.types import EvidenceSource, Pipeline
from app.schemas.backtest import BACKTEST_NAME_PATTERN
from app.schemas.review import ReviewSetOut


class ObservationRequest(BaseModel):
    """請 LLM 旁觀一個進行中的模擬交易。啟用真正的 LLM 時，之後每個新的 Setup 都會產生費用。"""

    model_config = ConfigDict(extra="forbid")

    account_id: uuid.UUID
    name: str = Field(pattern=BACKTEST_NAME_PATTERN, description="方便辨識的名稱（可以重複）")
    pipeline: Pipeline = Pipeline.SINGLE_AGENT
    disabled_sources: list[EvidenceSource] = Field(default_factory=list, max_length=2)
    max_setups: int = Field(default=100, ge=1, description="最多判斷幾個 Setup，之後自動停止")
    max_total_tokens: int = Field(
        default=3_000_000, ge=1, description="整份的 token 上限；用完之後自動停止"
    )


class ObservationDetailOut(ReviewSetOut):
    prompt_digest: str | None
    knowledge_digest: str | None
    tool_version: str | None
    missed_count: int = Field(description="沒有在到期之前判斷的 Setup；不事後補問")
    trading: dict[str, Any] | None = Field(
        description="聽 LLM 的與全部照做的比較；還沒有任何判斷過的部位出場時是空值"
    )
    notes: list[str]
