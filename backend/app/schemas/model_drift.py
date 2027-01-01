"""模型漂移的每週結果：主機上的腳本寫成 JSON，監控與 API 讀取。寫入之後不再改變。"""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class DriftPart(BaseModel):
    """輸入或輸出和訓練期的比較。"""

    model_config = ConfigDict(extra="forbid")

    status: Literal["stable", "drifted", "insufficient", "not_checked"]
    score: float | None = Field(description="最大的一個欄位差異；超過 limit 就是明顯不同")
    limit: float | None
    changed: list[str] = Field(description="超過門檻的欄位")
    psi: dict[str, float]


class ModelPerformance(BaseModel):
    """模型放行的模擬交易；只顯示，不是漂移的判斷。"""

    model_config = ConfigDict(extra="forbid")

    trades: int = Field(ge=0)
    total_r: float
    decision: str | None = Field(description="事先寫定的停用標準目前的結論；沒有這種標準時是空值")


class ModelDrift(BaseModel):
    model_config = ConfigDict(extra="forbid")

    key: str
    name: str
    window_start: datetime
    sample_count: int = Field(ge=0)
    min_samples: int
    outside_count: int = Field(ge=0, description="有欄位超出訓練期範圍的樣本數")
    problems: list[str] = Field(description="模型檔或資料的問題；有的話要先處理")
    inputs: DriftPart
    outputs: DriftPart
    performance: ModelPerformance | None


class ModelDriftReport(BaseModel):
    model_config = ConfigDict(extra="forbid")

    policy_version: str
    as_of: datetime
    computed_at: datetime
    models: list[ModelDrift]
