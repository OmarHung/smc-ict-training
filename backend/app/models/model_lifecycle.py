"""模型的替換：新舊模型的比較（可以先重新訓練），以及啟用、替換、停用、回復的歷史。

- `model_challenges`：一次比較。衛冕者是原本的模型，挑戰者是要拿來替換它的。沒有指定挑戰者時，
  先用衛冕者的設定與較新的行情建一個資料集版本並訓練，訓練出來的就是挑戰者。
- `model_activations`：每一次讓「使用中的模型」改變的動作，只新增、不修改。回復靠它找到上一個模型。
"""

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    String,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.database.base import Base
from app.models.dataset import VERSION_FK
from app.models.job_columns import JobColumns
from app.models.training import ACTOR_LENGTH, MODEL_FK, STAGE_LENGTH, TASK_LENGTH


class ModelChallenge(JobColumns, Base):
    __tablename__ = "model_challenges"
    __table_args__ = (
        # 同樣兩個模型只比一次：重複比到通過為止就失去意義
        UniqueConstraint("champion_id", "challenger_id", name="uq_model_challenges_pair"),
        Index("ix_model_challenges_challenger", "challenger_id"),
        CheckConstraint("champion_id <> challenger_id", name="different_models"),
        CheckConstraint(
            "(status = 'succeeded') = (passed IS NOT NULL)", name="finished_has_result"
        ),
    )

    champion_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey(MODEL_FK, ondelete="RESTRICT"), nullable=False
    )
    # 重新訓練時，訓練完成才填入
    challenger_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey(MODEL_FK, ondelete="RESTRICT")
    )
    # 只有重新訓練才有：用較新行情建的資料集版本，以及訓練工作
    dataset_version_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey(VERSION_FK, ondelete="RESTRICT")
    )
    training_job_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("training_jobs.id", ondelete="RESTRICT")
    )
    # building / training / comparing；失敗時是失敗當下的那一步
    stage: Mapped[str | None] = mapped_column(String(STAGE_LENGTH))
    # 比較的標準，建立時就固定
    policy: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    report: Mapped[dict[str, Any] | None] = mapped_column(JSONB(none_as_null=True))
    passed: Mapped[bool | None] = mapped_column(Boolean)


class ModelActivation(Base):
    __tablename__ = "model_activations"
    __table_args__ = (
        Index("ix_model_activations_model", "model_id", "id"),
        CheckConstraint("action IN ('activate', 'rollback', 'deactivate')", name="action_known"),
        CheckConstraint(
            "action <> 'rollback' OR previous_model_id IS NOT NULL", name="rollback_has_previous"
        ),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    task: Mapped[str] = mapped_column(String(TASK_LENGTH), nullable=False)
    action: Mapped[str] = mapped_column(String(16), nullable=False)
    # 啟用與回復：變成使用中的模型；停用：被停用的模型
    model_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey(MODEL_FK, ondelete="RESTRICT"), nullable=False
    )
    # 被換下來的模型；原本沒有使用中的模型時是空值
    previous_model_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey(MODEL_FK, ondelete="RESTRICT")
    )
    challenge_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("model_challenges.id", ondelete="RESTRICT")
    )
    actor: Mapped[str] = mapped_column(String(ACTOR_LENGTH), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
