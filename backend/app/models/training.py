"""模型訓練：訓練工作、模型登錄、模型檔、評估結果與每筆 Setup 的預測。

- `training_jobs`：一次訓練的請求與執行狀態。用哪個資料集版本、哪一份設定都在建立時定下來。
- `model_registry`：訓練成功後登錄的模型。同名的模型依序編號（version），內容登錄之後不再更動；
  會變的只有「是否使用中」與追蹤伺服器的紀錄。每個模型都記下它的資料集版本、特徵版本、
  訓練流程版本、完整設定與套件版本，所以可以追溯到「用哪些資料、哪一套規則訓練出來的」。
- `model_artifacts`：模型檔本身（另外放一個表，查詢模型清單時不會把檔案讀出來）。
- `model_evaluations`：模型在訓練 / 驗證 / 測試各段的指標，以及同一段上基準的指標。
- `prediction_records`：模型對資料集裡每一筆有成交的 Setup 的預測，連回 `detected_setups`
  （再由它連到當時的特徵與標籤）。

時間的界線：預測只用 Setup 成立當下的特徵；`split` 標明這筆樣本在訓練時扮演的角色——
訓練集的預測是模型看過答案之後的輸出，只有測試集的預測可以當作模型沒看過的資料上的表現。
"""

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    LargeBinary,
    String,
    Text,
    UniqueConstraint,
    Uuid,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.database.base import Base
from app.models.dataset import CHECKSUM_LENGTH, NAME_LENGTH, SETUP_FK, VERSION_FK, VERSION_LENGTH

MODEL_FK = "model_registry.id"
TASK_LENGTH = 16
ALGORITHM_LENGTH = 32
STAGE_LENGTH = 16
ACTOR_LENGTH = 64


class TrainingJob(Base):
    """一次訓練的請求。成功之後會有一筆對應的 `model_registry`。"""

    __tablename__ = "training_jobs"
    __table_args__ = (
        Index("ix_training_jobs_status_created", "status", "created_at"),
        Index("ix_training_jobs_dataset_version", "dataset_version_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    status: Mapped[str] = mapped_column(String(16), nullable=False, server_default="pending")
    # 有模型用過的資料集版本不可以刪除：模型的來源必須查得到
    dataset_version_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey(VERSION_FK, ondelete="RESTRICT"), nullable=False
    )
    # 模型的名稱；同名的模型依登錄的先後編號
    name: Mapped[str] = mapped_column(String(NAME_LENGTH), nullable=False)
    task: Mapped[str] = mapped_column(String(TASK_LENGTH), nullable=False)
    algorithm: Mapped[str] = mapped_column(String(ALGORITHM_LENGTH), nullable=False)
    # 完整的訓練設定（含補上的預設值）；執行時用的就是這一份
    spec: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    spec_fingerprint: Mapped[str] = mapped_column(String(CHECKSUM_LENGTH), nullable=False)
    training_version: Mapped[str] = mapped_column(String(VERSION_LENGTH), nullable=False)
    # 執行到哪一步（loading / training / explaining / saving）；失敗時是失敗當下的那一步
    stage: Mapped[str | None] = mapped_column(String(STAGE_LENGTH))

    attempts: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("0"))
    error_message: Mapped[str | None] = mapped_column(Text)
    task_id: Mapped[str | None] = mapped_column(String(64))
    requested_by: Mapped[str] = mapped_column(String(ACTOR_LENGTH), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class ModelRecord(Base):
    """登錄的模型。除了「是否使用中」與追蹤紀錄之外，內容不再更動。"""

    __tablename__ = "model_registry"
    __table_args__ = (
        UniqueConstraint("name", "version", name="uq_model_registry_name_version"),
        UniqueConstraint("training_job_id", name="uq_model_registry_training_job"),
        Index("ix_model_registry_task_created", "task", "created_at"),
        Index("ix_model_registry_dataset_version", "dataset_version_id"),
        # 每一種模型（分類 / Expected R）同時最多只有一個使用中
        Index(
            "uq_model_registry_active_task",
            "task",
            unique=True,
            postgresql_where=text("is_active"),
        ),
        CheckConstraint("version >= 1", name="version_positive"),
        CheckConstraint("artifact_size >= 0", name="artifact_size_not_negative"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    training_job_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("training_jobs.id", ondelete="RESTRICT"), nullable=False
    )
    dataset_version_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey(VERSION_FK, ondelete="RESTRICT"), nullable=False
    )
    name: Mapped[str] = mapped_column(String(NAME_LENGTH), nullable=False)
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    task: Mapped[str] = mapped_column(String(TASK_LENGTH), nullable=False)
    algorithm: Mapped[str] = mapped_column(String(ALGORITHM_LENGTH), nullable=False)

    # ---- 怎麼訓練的 ----
    spec: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    spec_fingerprint: Mapped[str] = mapped_column(String(CHECKSUM_LENGTH), nullable=False)
    training_version: Mapped[str] = mapped_column(String(VERSION_LENGTH), nullable=False)
    feature_version: Mapped[str] = mapped_column(String(VERSION_LENGTH), nullable=False)
    # 訓練當下資料集版本的各模組版本與內容雜湊（複製一份，之後可以核對資料集有沒有被動過）
    dataset_versions: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    dataset_checksum: Mapped[str] = mapped_column(String(CHECKSUM_LENGTH), nullable=False)
    # 模型輸入的欄位，順序就是特徵矩陣的欄位順序
    feature_names: Mapped[list[str]] = mapped_column(JSONB, nullable=False)
    library_versions: Mapped[dict[str, str]] = mapped_column(JSONB, nullable=False)
    artifact_checksum: Mapped[str] = mapped_column(String(CHECKSUM_LENGTH), nullable=False)
    artifact_size: Mapped[int] = mapped_column(Integer, nullable=False)

    # ---- 評估的結果 ----
    # 評估報告裡不分切分的部分（基準、校準、排序結果、警告、結論）；各段的指標在 model_evaluations
    report: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    explanation: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    # 登錄當下啟用門檻的檢查結果；真正啟用時會依當時的門檻重新檢查
    gates: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    beats_baseline: Mapped[bool] = mapped_column(Boolean, nullable=False)
    summary: Mapped[str] = mapped_column(Text, nullable=False)

    # ---- 是否使用中（只能由管理員明確操作）----
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("false"))
    activated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    activated_by: Mapped[str | None] = mapped_column(String(ACTOR_LENGTH))
    deactivated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    # ---- 追蹤伺服器（MLflow）上的副本 ----
    mlflow_run_id: Mapped[str | None] = mapped_column(String(64))
    tracking_error: Mapped[str | None] = mapped_column(Text)

    created_by: Mapped[str] = mapped_column(String(ACTOR_LENGTH), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class ModelArtifact(Base):
    """模型檔（joblib）。只由訓練 worker 寫入；載入前要核對 `model_registry.artifact_checksum`。"""

    __tablename__ = "model_artifacts"

    model_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey(MODEL_FK, ondelete="CASCADE"), primary_key=True
    )
    content: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)


class ModelEvaluation(Base):
    """模型在一段資料上的指標（同時包含基準在同一段上的指標與兩者的比較）。"""

    __tablename__ = "model_evaluations"
    __table_args__ = (
        UniqueConstraint("model_id", "split", name="uq_model_evaluations_model_split"),
        CheckConstraint("sample_count >= 0", name="sample_count_not_negative"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    model_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey(MODEL_FK, ondelete="CASCADE"), nullable=False
    )
    split: Mapped[str] = mapped_column(String(16), nullable=False)
    sample_count: Mapped[int] = mapped_column(Integer, nullable=False)
    metrics: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)


class PredictionRecord(Base):
    """模型對一筆有成交的 Setup 的預測。

    分類模型填機率（校準後）、風險分數與信心度；Expected R 模型填四個預期值。
    `setup_score` 是用來排序的分數：分類是停利機率，Expected R 是預期的淨 R。
    """

    __tablename__ = "prediction_records"
    __table_args__ = (
        UniqueConstraint("model_id", "setup_ref", name="uq_prediction_records_model_setup"),
        Index("ix_prediction_records_model_split_score", "model_id", "split", "setup_score"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    model_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey(MODEL_FK, ondelete="CASCADE"), nullable=False
    )
    setup_ref: Mapped[int] = mapped_column(ForeignKey(SETUP_FK, ondelete="CASCADE"), nullable=False)
    # 這筆樣本在訓練時的角色：train / validation / test
    split: Mapped[str] = mapped_column(String(16), nullable=False)
    setup_score: Mapped[float] = mapped_column(Float, nullable=False)

    probability_tp: Mapped[float | None] = mapped_column(Float)
    probability_sl: Mapped[float | None] = mapped_column(Float)
    probability_timeout: Mapped[float | None] = mapped_column(Float)
    risk_score: Mapped[float | None] = mapped_column(Float)
    confidence: Mapped[float | None] = mapped_column(Float)

    expected_r: Mapped[float | None] = mapped_column(Float)
    expected_mfe_r: Mapped[float | None] = mapped_column(Float)
    expected_mae_r: Mapped[float | None] = mapped_column(Float)
    expected_bars_held: Mapped[float | None] = mapped_column(Float)

    # 這筆預測貢獻最大的幾個特徵（只有被解釋到的樣本才有）
    contributions: Mapped[list[dict[str, Any]] | None] = mapped_column(JSONB)
