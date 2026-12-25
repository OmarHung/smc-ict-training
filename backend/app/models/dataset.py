"""訓練資料集：資料集、它的每一個版本，以及版本裡的 Setup、特徵與標籤。

- `feature_datasets`：一個有名字的資料集。
- `dataset_versions`：資料集的一次建置。內容建好之後不再更動；要換設定就建立新的版本。
  每個版本記錄完整的建置配方（含各模組的版本）、實際使用的市場資料（範圍、根數、雜湊），
  以及建出來的內容雜湊，所以任何一筆樣本都可以追溯到「用哪些資料、哪一套定義算出來的」。
- `detected_setups`：這個版本找到的所有 Setup（含條件不符而被拒絕 / 排除的）。
- `feature_records`：有效 Setup 在成立當下的特徵。
- `labels`：有效 Setup 的結果（Triple Barrier）、切分去向與樣本權重。

時間的界線：`detected_setups` 與 `feature_records` 的內容都是 `detected_at` 當下已經知道的事
（`invalidated_at` 例外，它是之後才發生的）；`labels` 是唯一使用 `detected_at` 之後資料的地方。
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
from app.models.reference import PRICE

VERSION_FK = "dataset_versions.id"
SETUP_FK = "detected_setups.id"
SYMBOL_FK = "trading_symbols.id"
NAME_LENGTH = 64
VERSION_LENGTH = 16
CHECKSUM_LENGTH = 64


class FeatureDataset(Base):
    __tablename__ = "feature_datasets"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    name: Mapped[str] = mapped_column(String(NAME_LENGTH), unique=True, nullable=False)
    description: Mapped[str | None] = mapped_column(Text)
    created_by: Mapped[str] = mapped_column(String(64), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class DatasetVersion(Base):
    """資料集的一次建置。"""

    __tablename__ = "dataset_versions"
    __table_args__ = (
        UniqueConstraint("dataset_id", "version", name="uq_dataset_versions_dataset_version"),
        Index("ix_dataset_versions_status_created", "status", "created_at"),
        CheckConstraint("range_end > range_start", name="range_order"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    dataset_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("feature_datasets.id", ondelete="CASCADE"), nullable=False
    )
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, server_default="pending")

    # ---- 怎麼建的 ----
    recipe: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    recipe_fingerprint: Mapped[str] = mapped_column(String(CHECKSUM_LENGTH), nullable=False)
    rule_version: Mapped[str] = mapped_column(String(VERSION_LENGTH), nullable=False)
    setup_version: Mapped[str] = mapped_column(String(VERSION_LENGTH), nullable=False)
    feature_version: Mapped[str] = mapped_column(String(VERSION_LENGTH), nullable=False)
    label_version: Mapped[str] = mapped_column(String(VERSION_LENGTH), nullable=False)
    dataset_version: Mapped[str] = mapped_column(String(VERSION_LENGTH), nullable=False)
    exchange: Mapped[str] = mapped_column(String(32), nullable=False)
    symbols: Mapped[list[str]] = mapped_column(JSONB, nullable=False)
    # 只收成立時間落在 [range_start, range_end) 的 Setup
    range_start: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    range_end: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)

    # ---- 用了哪些資料、建出了什麼（建置完成後填入）----
    source_data: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    # 所有輸入資料（K 線與資金費率）的雜湊：資料有任何不同，這個值就不同
    source_data_version: Mapped[str | None] = mapped_column(String(CHECKSUM_LENGTH))
    content_checksum: Mapped[str | None] = mapped_column(String(CHECKSUM_LENGTH))
    setup_count: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("0"))
    sample_count: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("0"))
    statistics: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    quality: Mapped[list[dict[str, Any]] | None] = mapped_column(JSONB)
    quality_status: Mapped[str | None] = mapped_column(String(8))

    attempts: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("0"))
    error_message: Mapped[str | None] = mapped_column(Text)
    task_id: Mapped[str | None] = mapped_column(String(64))
    requested_by: Mapped[str] = mapped_column(String(64), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class DetectedSetupRecord(Base):
    """資料集版本裡的一個 Setup。`setup_id` 由定義、商品與型態決定，同樣的輸入永遠相同。"""

    __tablename__ = "detected_setups"
    __table_args__ = (
        UniqueConstraint("dataset_version_id", "setup_id", name="uq_detected_setups_version_setup"),
        Index("ix_detected_setups_version_detected", "dataset_version_id", "detected_at"),
        Index(
            "ix_detected_setups_version_symbol",
            "dataset_version_id",
            "symbol_id",
            "timeframe",
            "detected_at",
        ),
        CheckConstraint("expires_at > detected_at", name="expires_after_detected"),
        CheckConstraint("entry_high >= entry_low", name="entry_zone_order"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    dataset_version_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey(VERSION_FK, ondelete="CASCADE"), nullable=False
    )
    setup_id: Mapped[str] = mapped_column(String(32), nullable=False)
    symbol_id: Mapped[int] = mapped_column(
        ForeignKey(SYMBOL_FK, ondelete="RESTRICT"), nullable=False
    )
    timeframe: Mapped[str] = mapped_column(String(8), nullable=False)
    definition: Mapped[str] = mapped_column(String(NAME_LENGTH), nullable=False)
    definition_version: Mapped[str] = mapped_column(String(32), nullable=False)
    model: Mapped[str] = mapped_column(String(NAME_LENGTH), nullable=False)
    direction: Mapped[str] = mapped_column(String(8), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False)

    # Setup 成立的時刻：完成這個型態的那根 K 線的收盤時間
    detected_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    # 成立之後才發生的事（未來資訊）：不可當作特徵
    invalidated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    invalidation_reason: Mapped[str | None] = mapped_column(String(NAME_LENGTH))

    entry_low: Mapped[float] = mapped_column(PRICE, nullable=False)
    entry_high: Mapped[float] = mapped_column(PRICE, nullable=False)
    entry_price: Mapped[float] = mapped_column(PRICE, nullable=False)
    stop_loss: Mapped[float] = mapped_column(PRICE, nullable=False)
    take_profit: Mapped[float] = mapped_column(PRICE, nullable=False)
    # 成立當下的價格（完成型態那根 K 線的收盤價）
    reference_price: Mapped[float] = mapped_column(PRICE, nullable=False)
    risk_reward: Mapped[float] = mapped_column(Float, nullable=False)
    htf_bias: Mapped[str | None] = mapped_column(String(16))

    # ---- 成立當下的環境 ----
    sessions: Mapped[list[str]] = mapped_column(JSONB, nullable=False)
    trend_regime: Mapped[str | None] = mapped_column(String(24))
    volatility_regime: Mapped[str | None] = mapped_column(String(24))
    efficiency_ratio: Mapped[float | None] = mapped_column(Float)
    volatility_ratio: Mapped[float | None] = mapped_column(Float)

    # ---- 判定的依據 ----
    conditions: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    failed_required: Mapped[list[str]] = mapped_column(JSONB, nullable=False)
    hit_exclusions: Mapped[list[str]] = mapped_column(JSONB, nullable=False)
    optional_met: Mapped[list[str]] = mapped_column(JSONB, nullable=False)
    evidence: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)


class FeatureRecord(Base):
    """有效 Setup 在成立當下（`timestamp`）的特徵。只包含那個時刻以前可以取得的資訊。"""

    __tablename__ = "feature_records"
    __table_args__ = (
        UniqueConstraint("setup_ref", name="uq_feature_records_setup_ref"),
        Index("ix_feature_records_version_time", "dataset_version_id", "timestamp"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    dataset_version_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey(VERSION_FK, ondelete="CASCADE"), nullable=False
    )
    setup_ref: Mapped[int] = mapped_column(ForeignKey(SETUP_FK, ondelete="CASCADE"), nullable=False)
    symbol_id: Mapped[int] = mapped_column(
        ForeignKey(SYMBOL_FK, ondelete="RESTRICT"), nullable=False
    )
    timeframe: Mapped[str] = mapped_column(String(8), nullable=False)
    timestamp: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    feature_version: Mapped[str] = mapped_column(String(VERSION_LENGTH), nullable=False)
    source_data_version: Mapped[str] = mapped_column(String(CHECKSUM_LENGTH), nullable=False)
    # 特徵名稱 → 數值；當下還不知道的特徵是 null
    values: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)


class LabelRecord(Base):
    """有效 Setup 的結果、切分去向與樣本權重。"""

    __tablename__ = "labels"
    __table_args__ = (
        UniqueConstraint("setup_ref", name="uq_labels_setup_ref"),
        Index("ix_labels_version_split", "dataset_version_id", "split"),
        Index("ix_labels_version_outcome", "dataset_version_id", "outcome"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    dataset_version_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey(VERSION_FK, ondelete="CASCADE"), nullable=False
    )
    setup_ref: Mapped[int] = mapped_column(ForeignKey(SETUP_FK, ondelete="CASCADE"), nullable=False)
    label_version: Mapped[str] = mapped_column(String(VERSION_LENGTH), nullable=False)

    outcome: Mapped[str] = mapped_column(String(16), nullable=False)
    is_win: Mapped[bool | None] = mapped_column(Boolean)
    entry_time: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    exit_time: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    exit_price: Mapped[float | None] = mapped_column(PRICE)
    realized_r: Mapped[float | None] = mapped_column(Float)
    realized_r_net: Mapped[float | None] = mapped_column(Float)
    mfe_r: Mapped[float | None] = mapped_column(Float)
    mae_r: Mapped[float | None] = mapped_column(Float)
    bars_to_entry: Mapped[int | None] = mapped_column(Integer)
    bars_held: Mapped[int | None] = mapped_column(Integer)
    seconds_to_exit: Mapped[float | None] = mapped_column(Float)
    # 結果變成已知的時刻：這個時刻之後的資料不影響這筆標籤
    label_end_time: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # 結果是依據什麼判定的（單根 K 線、小週期、保守假設……），以及補充說明
    resolution: Mapped[str] = mapped_column(String(32), nullable=False)
    notes: Mapped[list[str]] = mapped_column(JSONB, nullable=False)

    # ---- 切分與權重 ----
    split: Mapped[str | None] = mapped_column(String(16))
    purge_reason: Mapped[str | None] = mapped_column(Text)
    sample_weight: Mapped[float | None] = mapped_column(Float)
