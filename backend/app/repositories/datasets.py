"""資料集的資料存取：把組裝好的樣本寫進資料庫，以及查詢資料集的內容。

寫入都發生在呼叫端的交易裡：這裡不 commit，建置失敗時整批內容會一起 rollback。
"""

import uuid
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from sqlalchemy import ColumnElement, Select, func, insert, select
from sqlalchemy.orm import Session

from app.core.jobs import JobStatus
from app.models import (
    DatasetVersion,
    DetectedSetupRecord,
    FeatureDataset,
    FeatureRecord,
    LabelRecord,
    TradingSymbol,
)
from app.modules.datasets.records import DatasetSample
from app.modules.features.extractor import FEATURE_VERSION
from app.modules.labels.types import LABEL_VERSION, LabelResult

BATCH_SIZE = 1000


def _batches(samples: Sequence[DatasetSample]) -> Iterator[Sequence[DatasetSample]]:
    for start in range(0, len(samples), BATCH_SIZE):
        yield samples[start : start + BATCH_SIZE]


def _setup_row(item: DatasetSample, version_id: uuid.UUID, symbol_id: int) -> dict[str, Any]:
    setup, regime = item.setup, item.sample.regime
    return {
        "dataset_version_id": version_id,
        "setup_id": setup.setup_id,
        "symbol_id": symbol_id,
        "timeframe": setup.timeframe.value,
        "definition": setup.definition,
        "definition_version": setup.definition_version,
        "model": setup.model,
        "direction": setup.direction.value,
        "status": setup.status.value,
        "detected_at": setup.detected_at,
        "expires_at": setup.expires_at,
        "invalidated_at": setup.invalidated_at,
        "invalidation_reason": setup.invalidation_reason,
        "entry_low": setup.entry_low,
        "entry_high": setup.entry_high,
        "entry_price": setup.entry_price,
        "stop_loss": setup.stop_loss,
        "take_profit": setup.take_profit,
        "reference_price": setup.reference_price,
        "risk_reward": setup.risk_reward,
        "htf_bias": setup.htf_bias,
        "sessions": list(item.sample.sessions),
        "trend_regime": regime.trend.value if regime.trend else None,
        "volatility_regime": regime.volatility.value if regime.volatility else None,
        "efficiency_ratio": regime.efficiency_ratio,
        "volatility_ratio": regime.volatility_ratio,
        "conditions": dict(setup.conditions),
        "failed_required": list(setup.failed_required),
        "hit_exclusions": list(setup.hit_exclusions),
        "optional_met": list(setup.optional_met),
        "evidence": dict(setup.evidence),
    }


def _feature_row(
    item: DatasetSample, version_id: uuid.UUID, setup_ref: int, symbol_id: int, data_version: str
) -> dict[str, Any]:
    return {
        "dataset_version_id": version_id,
        "setup_ref": setup_ref,
        "symbol_id": symbol_id,
        "timeframe": item.setup.timeframe.value,
        "timestamp": item.setup.detected_at,
        "feature_version": FEATURE_VERSION,
        "source_data_version": data_version,
        "values": dict(item.sample.features or {}),
    }


def _label_row(
    item: DatasetSample, label: LabelResult, version_id: uuid.UUID, setup_ref: int
) -> dict[str, Any]:
    return {
        "dataset_version_id": version_id,
        "setup_ref": setup_ref,
        "label_version": LABEL_VERSION,
        "outcome": label.outcome.value,
        "is_win": label.is_win,
        "entry_time": label.entry_time,
        "exit_time": label.exit_time,
        "exit_price": label.exit_price,
        "realized_r": label.realized_r,
        "realized_r_net": label.realized_r_net,
        "mfe_r": label.mfe_r,
        "mae_r": label.mae_r,
        "bars_to_entry": label.bars_to_entry,
        "bars_held": label.bars_held,
        "seconds_to_exit": label.seconds_to_exit,
        "label_end_time": label.label_end_time,
        "resolution": label.resolution.value,
        "notes": list(label.notes),
        "split": item.role.value if item.role is not None else None,
        "purge_reason": item.purge_reason,
        "sample_weight": item.weight,
    }


def write_samples(
    session: Session,
    version_id: uuid.UUID,
    samples: Sequence[DatasetSample],
    symbol_ids: Mapping[str, int],
    data_version: str,
) -> None:
    """分批寫入 Setup，再寫入它們的特徵與標籤。"""
    for batch in _batches(samples):
        setup_rows = [_setup_row(item, version_id, symbol_ids[item.symbol]) for item in batch]
        inserted = session.execute(
            insert(DetectedSetupRecord).returning(
                DetectedSetupRecord.setup_id, DetectedSetupRecord.id
            ),
            setup_rows,
        )
        refs: dict[str, int] = {setup_id: row_id for setup_id, row_id in inserted.all()}
        features: list[dict[str, Any]] = []
        labels: list[dict[str, Any]] = []
        for item in batch:
            ref, symbol_id = refs[item.setup.setup_id], symbol_ids[item.symbol]
            if item.sample.features is not None:
                features.append(_feature_row(item, version_id, ref, symbol_id, data_version))
            if item.label is not None:
                labels.append(_label_row(item, item.label, version_id, ref))
        if features:
            session.execute(insert(FeatureRecord), features)
        if labels:
            session.execute(insert(LabelRecord), labels)


def next_version_number(session: Session, dataset_id: uuid.UUID) -> int:
    latest = session.scalar(
        select(func.max(DatasetVersion.version)).where(DatasetVersion.dataset_id == dataset_id)
    )
    return (latest or 0) + 1


# ---- 查詢 ----
def versions_stmt() -> Select[tuple[DatasetVersion, FeatureDataset]]:
    """資料集版本與它所屬的資料集，最新的在前。"""
    return (
        select(DatasetVersion, FeatureDataset)
        .join(FeatureDataset, FeatureDataset.id == DatasetVersion.dataset_id)
        .order_by(DatasetVersion.created_at.desc(), DatasetVersion.id.desc())
    )


@dataclass(frozen=True, slots=True)
class SetupFilter:
    """查詢資料集裡的 Setup / 樣本的條件。None 代表不限制。"""

    symbol: str | None = None
    timeframe: str | None = None
    definition: str | None = None
    direction: str | None = None
    status: str | None = None
    split: str | None = None
    outcome: str | None = None
    start: datetime | None = None
    """成立時間不早於這個時刻。"""
    end: datetime | None = None
    """成立時間早於這個時刻。"""

    def conditions(self) -> list[ColumnElement[bool]]:
        equals = (
            (TradingSymbol.symbol, self.symbol),
            (DetectedSetupRecord.timeframe, self.timeframe),
            (DetectedSetupRecord.definition, self.definition),
            (DetectedSetupRecord.direction, self.direction),
            (DetectedSetupRecord.status, self.status),
            (LabelRecord.split, self.split),
            (LabelRecord.outcome, self.outcome),
        )
        found: list[ColumnElement[bool]] = [
            column == value for column, value in equals if value is not None
        ]
        if self.start is not None:
            found.append(DetectedSetupRecord.detected_at >= self.start)
        if self.end is not None:
            found.append(DetectedSetupRecord.detected_at < self.end)
        return found


def setups_stmt(
    version_id: uuid.UUID, filters: SetupFilter
) -> Select[tuple[DetectedSetupRecord, str, LabelRecord | None]]:
    """資料集版本裡的 Setup、它的商品代號與標籤（沒有標籤時為 None），依成立時間排序。"""
    return (
        select(DetectedSetupRecord, TradingSymbol.symbol, LabelRecord)
        .join(TradingSymbol, TradingSymbol.id == DetectedSetupRecord.symbol_id)
        .outerjoin(LabelRecord, LabelRecord.setup_ref == DetectedSetupRecord.id)
        .where(DetectedSetupRecord.dataset_version_id == version_id, *filters.conditions())
        .order_by(DetectedSetupRecord.detected_at, DetectedSetupRecord.id)
    )


def samples_stmt(
    version_id: uuid.UUID, filters: SetupFilter
) -> Select[tuple[DetectedSetupRecord, str, LabelRecord, FeatureRecord]]:
    """資料集版本裡的樣本（有特徵與標籤的 Setup），依成立時間排序。"""
    return (
        select(DetectedSetupRecord, TradingSymbol.symbol, LabelRecord, FeatureRecord)
        .join(TradingSymbol, TradingSymbol.id == DetectedSetupRecord.symbol_id)
        .join(LabelRecord, LabelRecord.setup_ref == DetectedSetupRecord.id)
        .join(FeatureRecord, FeatureRecord.setup_ref == DetectedSetupRecord.id)
        .where(DetectedSetupRecord.dataset_version_id == version_id, *filters.conditions())
        .order_by(DetectedSetupRecord.detected_at, DetectedSetupRecord.id)
    )


def sample_columns_stmt(
    version_id: uuid.UUID, filters: SetupFilter, columns: Sequence[ColumnElement[Any]]
) -> Select[Any]:
    """與 `samples_stmt` 同樣的樣本與順序，但只讀指定的欄位（不建立 ORM 物件）。"""
    return (
        select(*columns)
        .select_from(DetectedSetupRecord)
        .join(TradingSymbol, TradingSymbol.id == DetectedSetupRecord.symbol_id)
        .join(LabelRecord, LabelRecord.setup_ref == DetectedSetupRecord.id)
        .join(FeatureRecord, FeatureRecord.setup_ref == DetectedSetupRecord.id)
        .where(DetectedSetupRecord.dataset_version_id == version_id, *filters.conditions())
        .order_by(DetectedSetupRecord.detected_at, DetectedSetupRecord.id)
    )


def latest_version_for_symbol_stmt(exchange: str, symbol: str) -> Select[tuple[DatasetVersion]]:
    """最新完成、而且包含這個商品的資料集版本。"""
    return (
        select(DatasetVersion)
        .where(
            DatasetVersion.status == JobStatus.SUCCEEDED.value,
            DatasetVersion.exchange == exchange,
            DatasetVersion.symbols.contains([symbol]),
        )
        .order_by(DatasetVersion.finished_at.desc(), DatasetVersion.id.desc())
        .limit(1)
    )
