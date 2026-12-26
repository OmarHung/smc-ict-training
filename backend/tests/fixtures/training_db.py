"""訓練（服務 + 資料庫 + API）測試共用的建構工具。

把 `tests.fixtures.training.make_samples` 的合成樣本寫成一個「已經建好」的資料集版本：
`detected_setups`、`feature_records`、`labels` 各一列。特徵與結果之間的關係是已知的
（`signal_0` 越大越容易停利），所以可以檢查整條流程訓練出來的模型有沒有學到。
"""

import uuid
from collections.abc import Sequence
from datetime import timedelta
from typing import Any

from sqlalchemy import insert, select
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.jobs import JobStatus
from app.models import (
    DatasetVersion,
    DetectedSetupRecord,
    FeatureDataset,
    FeatureRecord,
    LabelRecord,
    TradingSymbol,
    TrainingJob,
)
from app.modules.training.samples import TrainingSample
from app.modules.training.spec import TrainingSpec
from app.modules.training.spec_io import spec_from_dict
from app.services.bootstrap import ensure_reference_data
from app.services.training_jobs import create_training_job
from tests.fixtures.training import FEATURE_NAMES, make_samples

DATA_VERSION = "d" * 64
CHECKSUM = "c" * 64
MODULE_VERSION = "1.0.0"
ENTRY_PRICE = 100.0
CLASSIFIER_SPEC: dict[str, Any] = {"task": "classification", "algorithm": "logistic_regression"}
REGRESSOR_SPEC: dict[str, Any] = {
    "task": "regression",
    "algorithm": "random_forest",
    "params": {"n_estimators": 30},
}


def _symbol_ids(session: Session, settings: Settings) -> dict[str, int]:
    ensure_reference_data(session, settings)
    rows = session.execute(select(TradingSymbol.symbol, TradingSymbol.id))
    return {symbol: symbol_id for symbol, symbol_id in rows}


def _setup_row(sample: TrainingSample, version_id: uuid.UUID, symbol_id: int) -> dict[str, Any]:
    return {
        "dataset_version_id": version_id,
        "setup_id": sample.setup_id,
        "symbol_id": symbol_id,
        "timeframe": "15m",
        "definition": sample.definition,
        "definition_version": "1",
        "model": "sweep_mss_fvg",
        "direction": sample.direction,
        "status": "valid",
        "detected_at": sample.detected_at,
        "expires_at": sample.detected_at + timedelta(hours=4),
        "invalidated_at": None,
        "invalidation_reason": None,
        "entry_low": ENTRY_PRICE - 1,
        "entry_high": ENTRY_PRICE + 1,
        "entry_price": ENTRY_PRICE,
        "stop_loss": ENTRY_PRICE - 2,
        "take_profit": ENTRY_PRICE + 4,
        "reference_price": ENTRY_PRICE,
        "risk_reward": 2.0,
        "htf_bias": None,
        "sessions": [],
        "trend_regime": None,
        "volatility_regime": None,
        "efficiency_ratio": None,
        "volatility_ratio": None,
        "conditions": {},
        "failed_required": [],
        "hit_exclusions": [],
        "optional_met": [],
        "evidence": {},
    }


def _feature_row(
    sample: TrainingSample, version_id: uuid.UUID, ref: int, symbol_id: int
) -> dict[str, Any]:
    return {
        "dataset_version_id": version_id,
        "setup_ref": ref,
        "symbol_id": symbol_id,
        "timeframe": "15m",
        "timestamp": sample.detected_at,
        "feature_version": MODULE_VERSION,
        "source_data_version": DATA_VERSION,
        "values": dict(sample.features),
    }


def _label_row(sample: TrainingSample, version_id: uuid.UUID, ref: int) -> dict[str, Any]:
    return {
        "dataset_version_id": version_id,
        "setup_ref": ref,
        "label_version": MODULE_VERSION,
        "outcome": sample.outcome,
        "is_win": sample.outcome == "tp_first" if sample.is_traded else None,
        "realized_r_net": sample.realized_r_net,
        "mfe_r": sample.mfe_r,
        "mae_r": sample.mae_r,
        "bars_held": sample.bars_held,
        "label_end_time": sample.label_end_time,
        "resolution": "bar",
        "notes": [],
        "split": sample.split,
        "sample_weight": sample.sample_weight,
    }


def store_dataset(
    session: Session,
    settings: Settings,
    samples: Sequence[TrainingSample] | None = None,
    *,
    name: str = "train-set",
    status: str = JobStatus.SUCCEEDED.value,
    quality_status: str | None = "pass",
    feature_names: Sequence[str] = FEATURE_NAMES,
) -> DatasetVersion:
    """把樣本寫成一個資料集版本（預設是建好、通過品質檢查的）。"""
    rows = list(make_samples() if samples is None else samples)
    symbol_ids = _symbol_ids(session, settings)
    dataset = FeatureDataset(id=uuid.uuid4(), name=name, created_by="test")
    session.add(dataset)
    session.flush()
    version = DatasetVersion(
        id=uuid.uuid4(),
        dataset_id=dataset.id,
        version=1,
        status=status,
        recipe={"definitions": []},
        recipe_fingerprint="f" * 16,
        rule_version=MODULE_VERSION,
        setup_version=MODULE_VERSION,
        feature_version=MODULE_VERSION,
        label_version=MODULE_VERSION,
        dataset_version=MODULE_VERSION,
        exchange=settings.default_exchange,
        symbols=sorted({sample.symbol for sample in rows}),
        range_start=min(sample.detected_at for sample in rows),
        range_end=max(sample.detected_at for sample in rows) + timedelta(hours=1),
        source_data_version=DATA_VERSION,
        content_checksum=CHECKSUM,
        setup_count=len(rows),
        sample_count=len(rows),
        statistics={"features": {"count": len(feature_names), "names": list(feature_names)}},
        quality=[],
        quality_status=quality_status,
        attempts=1,
        requested_by="test",
    )
    session.add(version)
    session.flush()
    inserted = session.execute(
        insert(DetectedSetupRecord).returning(DetectedSetupRecord.setup_id, DetectedSetupRecord.id),
        [_setup_row(sample, version.id, symbol_ids[sample.symbol]) for sample in rows],
    )
    refs = {setup_id: row_id for setup_id, row_id in inserted.all()}
    session.execute(
        insert(FeatureRecord),
        [
            _feature_row(sample, version.id, refs[sample.setup_id], symbol_ids[sample.symbol])
            for sample in rows
        ],
    )
    session.execute(
        insert(LabelRecord),
        [_label_row(sample, version.id, refs[sample.setup_id]) for sample in rows],
    )
    session.flush()
    return version


def make_spec(settings: dict[str, Any] | None = None) -> TrainingSpec:
    return spec_from_dict(CLASSIFIER_SPEC if settings is None else settings)


def pending_job(
    session: Session,
    version: DatasetVersion,
    spec: dict[str, Any] | None = None,
    *,
    name: str = "tp-model",
) -> TrainingJob:
    return create_training_job(
        session, name=name, version=version, spec=make_spec(spec), requested_by="test"
    )
