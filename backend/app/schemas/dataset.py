"""Dataset API 與 `/analysis/setups` 的 request / response schema。

時間欄位的界線：
- Setup 與特徵都是 `detected_at`（Setup 成立）當下已經知道的內容。
- `label`（以及 Setup 的 `invalidated_at`）是成立之後才發生的事，只能當作訓練目標或事後檢視，
  不能當作特徵。
"""

import uuid
from datetime import datetime
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.common import StorableText

DATASET_NAME_PATTERN = r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,63}$"
MAX_DESCRIPTION_LENGTH = 2000


class ExportFormat(StrEnum):
    CSV = "csv"
    PARQUET = "parquet"


class DatasetBuildRequest(BaseModel):
    """建立資料集的一個新版本。

    不認得的欄位會被拒絕。`recipe` 的內容由配方本身的規則嚴格檢查（見 LABEL_GENERATION.md
    與 API_REFERENCE.md）；`exchange` 省略時使用預設交易所。
    """

    model_config = ConfigDict(extra="forbid")

    name: str = Field(
        pattern=DATASET_NAME_PATTERN,
        description="資料集名稱；同名的資料集已經存在時，建立的是它的下一個版本",
    )
    description: StorableText | None = Field(default=None, max_length=MAX_DESCRIPTION_LENGTH)
    recipe: dict[str, Any] = Field(description="建置配方：商品、時間範圍、Setup 定義、標籤與切分")


class ModuleVersionsOut(BaseModel):
    rule: str
    setup: str
    feature: str
    label: str
    dataset: str


class QualityCheckOut(BaseModel):
    name: str
    status: str = Field(description="pass / warn / fail")
    detail: str


class DatasetVersionOut(BaseModel):
    id: uuid.UUID
    dataset_id: uuid.UUID
    name: str
    description: str | None
    version: int
    status: str
    exchange: str
    symbols: list[str]
    range_start: datetime
    range_end: datetime
    definitions: list[str]
    recipe_fingerprint: str
    versions: ModuleVersionsOut
    setup_count: int = Field(description="找到的 Setup（含條件不符而被拒絕 / 排除的）")
    sample_count: int = Field(description="有特徵與標籤的樣本（有效的 Setup）")
    quality_status: str | None = Field(description="品質檢查的整體結果：pass / warn / fail")
    source_data_version: str | None = Field(description="輸入資料的雜湊")
    content_checksum: str | None = Field(description="建出來的內容的雜湊")
    attempts: int
    error_message: str | None
    requested_by: str
    created_at: datetime
    started_at: datetime | None
    finished_at: datetime | None


class DatasetVersionDetailOut(DatasetVersionOut):
    recipe: dict[str, Any]
    source_data: dict[str, Any] | None
    quality: list[QualityCheckOut] | None


class DatasetStatisticsOut(BaseModel):
    """統計是標籤的出現次數與分布，不是策略績效（沒有部位管理，也不是回測）。"""

    dataset_version_id: uuid.UUID
    statistics: dict[str, Any]
    quality: list[QualityCheckOut]
    quality_status: str


class EntryZoneOut(BaseModel):
    low: float
    high: float


class LabelOut(BaseModel):
    """Setup 成立之後的結果（Triple Barrier）。全部是未來資訊。"""

    outcome: str
    is_win: bool | None
    entry_time: datetime | None
    exit_time: datetime | None
    exit_price: float | None
    realized_r: float | None
    realized_r_net: float | None
    mfe_r: float | None
    mae_r: float | None
    bars_to_entry: int | None
    bars_held: int | None
    seconds_to_exit: float | None
    label_end_time: datetime | None
    resolution: str
    notes: list[str]
    split: str | None
    purge_reason: str | None
    sample_weight: float | None


class SetupOut(BaseModel):
    setup_id: str
    dataset_version_id: uuid.UUID
    symbol: str
    timeframe: str
    setup_type: str = Field(description="Setup 模型（大寫），例如 SWEEP_MSS_FVG")
    model: str
    definition: str
    definition_version: str
    direction: str
    status: str = Field(description="valid / rejected / excluded")
    detected_at: datetime
    expires_at: datetime
    invalidated_at: datetime | None = Field(description="成立之後才發生（未來資訊）")
    invalidation_reason: str | None
    entry_zone: EntryZoneOut
    entry_price: float
    stop_loss: float
    take_profit: float
    reference_price: float = Field(description="成立當下的價格（完成型態那根 K 線的收盤價）")
    risk_reward: float
    htf_bias: str | None
    sessions: list[str]
    trend_regime: str | None
    volatility_regime: str | None
    conditions: dict[str, bool]
    failed_required: list[str]
    hit_exclusions: list[str]
    optional_met: list[str]
    evidence: dict[str, Any]
    label: LabelOut | None


class SampleOut(SetupOut):
    features: dict[str, float | None]
    feature_version: str
    source_data_version: str


class SetupDefinitionOut(BaseModel):
    name: str
    model: str
    version: str
    timeframe: str
    description: str
    setup_version: str
    fingerprint: str
    definition: dict[str, Any]
