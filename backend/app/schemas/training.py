"""Training / Model API 的 request / response schema。

模型輸出的名稱與意義：
- `probability_*`：校準後的機率（模型沒有做校準時是原本的輸出，那就不能當成勝率）。
- `setup_score`：用來排序的分數——分類模型是停利機率，Expected R 模型是預期的淨 R。
- `actual`（預測清單裡）：那筆 Setup 實際的結果，是成立之後才發生的事，只供對照。
"""

import uuid
from datetime import datetime
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

MODEL_NAME_PATTERN = r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,63}$"


class PredictionSplit(StrEnum):
    """有預測的三段資料（被剔除的樣本不參與訓練，也沒有預測）。"""

    TRAIN = "train"
    VALIDATION = "validation"
    TEST = "test"


class TrainingJobRequest(BaseModel):
    """建立一個訓練工作。

    不認得的欄位會被拒絕。`spec` 的內容由訓練設定本身的規則嚴格檢查（見 ML_TRAINING.md
    與 API_REFERENCE.md）。
    """

    model_config = ConfigDict(extra="forbid")

    name: str = Field(
        pattern=MODEL_NAME_PATTERN,
        description="模型名稱；同名的模型已經存在時，訓練出來的是它的下一個版本",
    )
    dataset_version_id: uuid.UUID = Field(description="用哪一個資料集版本訓練")
    spec: dict[str, Any] = Field(description="訓練設定：task、algorithm、params、calibration 等")


class DatasetRefOut(BaseModel):
    """模型或訓練工作使用的資料集版本。"""

    id: uuid.UUID
    name: str
    version: int


class TrainingJobOut(BaseModel):
    id: uuid.UUID
    status: str
    stage: str | None = Field(
        description="執行到哪一步：loading / training / explaining / saving。"
        "執行中是目前的階段，失敗時是失敗當下的階段，其餘狀態是空值"
    )
    name: str
    task: str
    algorithm: str
    dataset: DatasetRefOut
    spec: dict[str, Any] = Field(description="完整的訓練設定（含補上的預設值）")
    spec_fingerprint: str
    training_version: str
    model_id: uuid.UUID | None = Field(description="訓練出來的模型；還沒有成功時是空值")
    attempts: int
    error_message: str | None
    requested_by: str
    created_at: datetime
    started_at: datetime | None
    finished_at: datetime | None


class GateCheckOut(BaseModel):
    name: str
    passed: bool
    detail: str


class GatesOut(BaseModel):
    """啟用門檻的檢查結果。全部通過才可以啟用，沒有略過的選項。"""

    passed: bool
    checks: list[GateCheckOut]


class IntervalOut(BaseModel):
    mean: float
    low: float
    high: float


class HeadlineOut(BaseModel):
    """比較各模型時看的幾個數字，全部來自測試集。"""

    samples: int
    metric: str = Field(description="比較用的損失：log_loss（分類）或 squared_error（Expected R）")
    model: float | None = Field(description="模型在測試集上的平均損失（與 metric 同一種）")
    baseline: float | None = Field(description="基準在同一段資料上的損失")
    improvement: IntervalOut | None = Field(
        description="每筆樣本「基準的損失 − 模型的損失」的平均與 95% 信賴區間；"
        "整個區間大於 0 才算比基準好"
    )
    calibration_error: float | None = Field(
        description="校準後停利機率的 ECE（分類才有；沒有校準時是原本輸出的）"
    )
    ranking: float | None = Field(
        description="排序能力：分類是停利的 ROC AUC，Expected R 是預測與實際淨 R 的等級相關"
    )


class ModelOut(BaseModel):
    id: uuid.UUID
    name: str
    version: int
    task: str
    algorithm: str
    dataset: DatasetRefOut
    training_job_id: uuid.UUID
    spec_fingerprint: str
    training_version: str
    feature_version: str
    beats_baseline: bool = Field(description="測試集上是否明確比基準好（信賴區間不包含 0）")
    summary: str = Field(description="與基準比較的結論")
    gates_passed: bool = Field(description="登錄當下是否通過啟用門檻")
    is_active: bool
    activated_at: datetime | None
    activated_by: str | None
    deactivated_at: datetime | None
    headline: HeadlineOut | None
    mlflow_run_id: str | None = Field(description="追蹤伺服器上的 run；沒有記錄時是空值")
    tracking_error: str | None = Field(description="記錄到追蹤伺服器失敗的原因")
    created_by: str
    created_at: datetime


class ModelRefOut(BaseModel):
    """只用來指出是哪一個模型。"""

    id: uuid.UUID
    name: str
    version: int


class SplitReuseOut(BaseModel):
    """同一段測試集被用來評估過幾個同類的模型。"""

    count: int
    note: str | None


class ModelDetailOut(ModelOut):
    spec: dict[str, Any]
    feature_names: list[str] = Field(description="模型輸入的欄位，依特徵矩陣的欄位順序")
    dataset_versions: dict[str, str] = Field(description="訓練當下資料集版本的各模組版本")
    dataset_checksum: str
    library_versions: dict[str, str]
    artifact_checksum: str
    artifact_size: int
    report: dict[str, Any] = Field(
        description="評估報告裡不分切分的部分：基準、校準、排序結果、警告與結論"
    )
    explanation: dict[str, Any] = Field(
        description="模型在測試集上依據哪些特徵（SHAP）。只描述模型的依據，不是因果關係"
    )
    gates: GatesOut = Field(description="登錄當下的檢查結果")
    activation: GatesOut = Field(
        description="依目前的門檻與執行環境重新檢查的結果；啟用時以這個為準（另外核對模型檔）"
    )
    test_reuse: SplitReuseOut
    rollback_target: ModelRefOut | None = Field(
        description="使用中的模型可以換回哪一個；不是使用中、或當初沒有換下任何模型時是空值"
    )


class ChallengeRequest(BaseModel):
    """把一個模型和使用中（或任何已登錄）的模型比較。"""

    model_config = ConfigDict(extra="forbid")

    challenger_id: uuid.UUID | None = Field(
        default=None, description="要比較的新模型；不填時用同樣的設定與較新的行情重新訓練一個"
    )


class ChallengeOut(BaseModel):
    id: uuid.UUID
    status: str
    stage: str | None = Field(description="building / training / comparing")
    champion: ModelRefOut | None
    challenger: ModelRefOut | None = Field(description="重新訓練還沒完成時是空值")
    is_retraining: bool
    data_until: datetime | None = Field(description="重新訓練用到哪一天的行情")
    policy: dict[str, float] = Field(description="建立比較時就固定的標準")
    report: dict[str, Any] | None
    passed: bool | None = Field(description="能不能替換；還沒完成時是空值")
    attempts: int
    error_message: str | None
    requested_by: str
    created_at: datetime
    started_at: datetime | None
    finished_at: datetime | None


class ModelMetricsOut(BaseModel):
    """模型的評估報告。結論以測試集為準。"""

    model_id: uuid.UUID
    task: str
    sample_counts: dict[str, int]
    splits: dict[str, Any] = Field(
        description="train / validation / test 各段的指標：模型、基準，以及兩者的比較"
    )
    baseline: dict[str, Any]
    calibration: dict[str, Any] | None = Field(description="機率校準的方式與參數（分類才有）")
    selection: dict[str, Any] = Field(description="依分數挑出前 20% 的 Setup，它們實際的淨 R")
    verdict: dict[str, Any]
    warnings: list[str]
    notes: list[str]


class ActualOutcomeOut(BaseModel):
    """Setup 實際的結果：成立之後才發生的事（未來資訊），只供對照。"""

    outcome: str
    realized_r_net: float | None


class ContributionOut(BaseModel):
    feature: str
    value: float | None
    contribution: float


class PredictionOut(BaseModel):
    setup_id: str
    symbol: str
    timeframe: str
    definition: str
    direction: str
    detected_at: datetime
    split: str = Field(description="這筆樣本在訓練時的角色。只有 test 是模型與校準器都沒看過的資料")
    setup_score: float
    probability_tp: float | None
    probability_sl: float | None
    probability_timeout: float | None
    risk_score: float | None = Field(description="先到停損的機率（分類才有）")
    confidence: float | None = Field(description="1 − 正規化的熵（分類才有）")
    expected_r: float | None
    expected_mfe_r: float | None
    expected_mae_r: float | None
    expected_bars_held: float | None
    contributions: list[ContributionOut] | None = Field(
        description="這筆預測貢獻最大的幾個特徵（只有測試集裡被解釋到的樣本才有）"
    )
    actual: ActualOutcomeOut


class ParamOptionOut(BaseModel):
    name: str
    kind: str = Field(description="integer / number")
    minimum: float
    maximum: float
    default: float


class AlgorithmOptionOut(BaseModel):
    name: str
    tasks: list[str]
    is_available: bool
    unavailable_reason: str | None
    params: list[ParamOptionOut]


class TrainingOptionsOut(BaseModel):
    """建立訓練工作時可以選的內容，以及啟用門檻與樣本數下限。"""

    training_version: str
    tasks: list[str]
    algorithms: list[AlgorithmOptionOut]
    calibration_methods: list[str]
    class_weights: list[str]
    default_calibration: dict[str, str]
    default_seed: int
    minimum_samples: dict[str, int]
    gates: dict[str, float]
