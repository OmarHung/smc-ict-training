"""策略研究 API 的請求與回應。"""

import uuid
from datetime import datetime
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, StrictBool, field_validator

from app.core.timeframes import Timeframe
from app.modules.research.catalog import PATTERNS, POLICY, TIMEFRAMES
from app.modules.research.conditions import Condition, Operator, Variant, build_variant
from app.schemas.backtest import BACKTEST_NAME_PATTERN
from app.schemas.common import StorableText

MAX_SENT_EXPERIMENTS = 20


class ConditionIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    feature: str = Field(max_length=32)
    op: Operator
    value: StrictBool | float | Annotated[str, Field(max_length=32)]


class ExperimentRequest(BaseModel):
    """登記一個實驗。登記之後不能修改；沒有通過的也會留著。"""

    model_config = ConfigDict(extra="forbid")

    name: str = Field(pattern=BACKTEST_NAME_PATTERN)
    hypothesis: str = Field(
        min_length=10, max_length=2000, description="預期會怎樣、為什麼；看到結果之前寫下來"
    )
    pattern: str
    timeframe: Timeframe
    variants: list[Annotated[list[ConditionIn], Field(max_length=POLICY.max_conditions)]] = Field(
        min_length=1,
        max_length=POLICY.max_variants,
        description="每一組條件要全部成立；空的清單代表型態本身",
    )

    @field_validator("pattern")
    @classmethod
    def _known_pattern(cls, value: str) -> str:
        if value not in PATTERNS:
            raise ValueError(f"pattern 要是 {'、'.join(PATTERNS)} 其中之一")
        return value

    @field_validator("timeframe")
    @classmethod
    def _known_timeframe(cls, value: Timeframe) -> Timeframe:
        if value not in TIMEFRAMES:
            raise ValueError(f"timeframe 要是 {'、'.join(TIMEFRAMES)} 其中之一")
        return value

    @field_validator("variants")
    @classmethod
    def _valid_variants(cls, value: list[list[ConditionIn]]) -> list[list[ConditionIn]]:
        variants = [_variant(items) for items in value]
        if len(set(variants)) != len(variants):
            raise ValueError("有兩組條件的內容相同")
        return value

    def parsed_variants(self) -> list[Variant]:
        return [_variant(items) for items in self.variants]


def _variant(items: list[ConditionIn]) -> Variant:
    return build_variant([Condition(item.feature, item.op, item.value) for item in items])


class HoldoutRequest(BaseModel):
    """打開封存資料。**只能做一次**，所以要明確確認。"""

    model_config = ConfigDict(extra="forbid")

    experiment_ids: list[uuid.UUID] = Field(min_length=1, max_length=MAX_SENT_EXPERIMENTS)
    confirm: Literal[True] = Field(description="確認了解這份資料打開之後就不能再用來驗收")


class ResearchJobOut(BaseModel):
    id: uuid.UUID
    status: str
    results: list[dict[str, Any]] | None
    plan: dict[str, Any]
    attempts: int
    error_message: str | None
    requested_by: str
    created_at: datetime
    started_at: datetime | None
    finished_at: datetime | None


class ExperimentOut(ResearchJobOut):
    name: str
    hypothesis: str
    pattern: str
    timeframe: str
    variants: list[list[dict[str, Any]]]
    trial_count: int
    digest: str
    candidate_count: int | None = Field(description="通過的條件有幾組；還沒完成時是 null")


class HoldoutRunOut(ResearchJobOut):
    data_key: str
    candidates: list[dict[str, Any]]


class CatalogPattern(BaseModel):
    key: str
    label: str


class CatalogFeature(BaseModel):
    key: str
    label: str
    description: str
    kind: str
    low: float | None
    high: float | None
    choices: list[str]


class CatalogData(BaseModel):
    key: str
    label: str
    start: datetime
    end: datetime
    symbols: list[str]


class ResearchCatalogOut(BaseModel):
    version: str
    patterns: list[CatalogPattern]
    timeframes: list[str]
    features: list[CatalogFeature]
    policy: dict[str, float | int]
    development: CatalogData
    holdout: CatalogData
    is_holdout_used: bool
    used_trials: int = Field(
        description="這份開發資料已經試過幾組條件，不論成敗；包含登記系統之外做過的"
    )
    reserved_trials: int = Field(description="已經登記、等新行情才檢驗的草案佔用的組數")


class ProposalRequest(BaseModel):
    """請本機的 LLM 提出一份研究草案。"""

    model_config = ConfigDict(extra="forbid")

    focus: StorableText | None = Field(
        default=None, min_length=2, max_length=200, description="希望研究的方向；可以不填"
    )


class ProposalReviewRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    note: StorableText | None = Field(default=None, max_length=2000, description="審核的說明")


class ProposalOut(BaseModel):
    id: uuid.UUID
    status: str
    review_status: str | None = Field(
        description="draft：等人審核；blocked：程式檢查沒有通過；registered：已登記、還沒檢驗；"
        "rejected：退回。還沒完成時是 null"
    )
    focus: str | None
    provider: str
    model: str
    is_simulated: bool = Field(description="由離線 provider（不是 LLM）寫的")
    proposal: dict[str, Any] | None
    problems: list[str] | None
    trial_count: int
    review_note: str | None
    reviewed_by: str | None
    reviewed_at: datetime | None
    registration: dict[str, Any] | None
    input_tokens: int
    output_tokens: int
    error_message: str | None
    requested_by: str
    created_at: datetime
    started_at: datetime | None
    finished_at: datetime | None


class ProposalDetailOut(ProposalOut):
    prompt_digest: str | None
    transcript: list[dict[str, Any]] | None
