"""訓練階段的資料洩漏防護：從資料庫裡的資料集版本一路到登錄的模型與預測。

純運算層的檢查（測試集不影響模型與校準器、補值只用訓練集的統計量等）在
`tests/unit/test_training_classifier.py` 與 `test_training_regressor.py`。這裡檢查的是整條流程
——讀資料庫、訓練、登錄——接起來之後仍然成立的性質：

- 模型的輸入只有資料集版本記錄的特徵清單；特徵紀錄裡多出來的欄位（即使它就是答案）進不了模型。
- Setup 成立之後才發生的事（標籤、失效時間）改變時，預測不變。
- 測試集的答案改變時，模型與所有預測都不變。
- 切分之間有時間重疊的資料集會被拒絕；被剔除與沒有成交的樣本不參與訓練，也沒有預測。
- 預測只由「成立當下的特徵」決定：用存下來的模型檔與特徵紀錄可以重算出同樣的數字。
"""

from dataclasses import replace
from datetime import timedelta
from typing import Any

import numpy as np
import pytest
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.jobs import JobStatus
from app.models import (
    DatasetVersion,
    DetectedSetupRecord,
    FeatureRecord,
    LabelRecord,
    ModelArtifact,
    ModelRecord,
    PredictionRecord,
)
from app.modules.training.artifact import deserialize
from app.modules.training.samples import TrainingSample
from app.services.training_jobs import TrainingJobError
from app.services.training_run import train_model
from tests.fixtures.training import FEATURE_NAMES, make_samples, untraded
from tests.fixtures.training_db import CLASSIFIER_SPEC, REGRESSOR_SPEC, pending_job, store_dataset

pytestmark = [pytest.mark.leakage, pytest.mark.integration]

MAX_SAMPLES = 10_000
SPECS = [CLASSIFIER_SPEC, REGRESSOR_SPEC]
SPEC_IDS = ["classification", "regression"]
PREDICTED = (
    "setup_score",
    "probability_tp",
    "probability_sl",
    "probability_timeout",
    "risk_score",
    "confidence",
    "expected_r",
    "expected_mfe_r",
    "expected_mae_r",
    "expected_bars_held",
)


def train(
    session: Session, version: DatasetVersion, spec: dict[str, Any]
) -> tuple[ModelRecord, dict[str, tuple[Any, ...]]]:
    """訓練並回傳（模型, setup_id → 這筆 Setup 的所有預測欄位）。"""
    job = pending_job(session, version, spec)
    train_model(session, job.id, max_samples=MAX_SAMPLES)
    assert job.status == JobStatus.SUCCEEDED.value, job.error_message
    model = session.scalars(select(ModelRecord).where(ModelRecord.training_job_id == job.id)).one()
    rows = session.execute(
        select(PredictionRecord, DetectedSetupRecord.setup_id)
        .join(DetectedSetupRecord, DetectedSetupRecord.id == PredictionRecord.setup_ref)
        .where(PredictionRecord.model_id == model.id)
    )
    predictions = {
        setup_id: tuple(getattr(row, column) for column in PREDICTED) for row, setup_id in rows
    }
    return model, predictions


def trained_on(
    session: Session,
    settings: Settings,
    samples: list[TrainingSample],
    spec: dict[str, Any],
    name: str,
    **options: Any,
) -> tuple[ModelRecord, dict[str, tuple[Any, ...]]]:
    return train(session, store_dataset(session, settings, samples, name=name, **options), spec)


def with_changed_outcome(sample: TrainingSample) -> TrainingSample:
    """同一筆 Setup、同樣的特徵，但成立之後的結果完全不同。"""
    flipped = {"tp_first": "sl_first", "sl_first": "tp_first", "time_expired": "tp_first"}
    return replace(
        sample,
        outcome=flipped[sample.outcome],
        realized_r_net=-(sample.realized_r_net or 0.0) + 5.0,
        mfe_r=(sample.mfe_r or 0.0) + 3.0,
        mae_r=(sample.mae_r or 0.0) + 3.0,
        bars_held=(sample.bars_held or 0) + 17,
    )


@pytest.mark.parametrize("spec", SPECS, ids=SPEC_IDS)
class TestOnlyDeclaredFeaturesReachTheModel:
    def test_extra_column_that_gives_away_the_answer_is_ignored(
        self, db_session: Session, settings: Settings, spec: dict[str, Any]
    ) -> None:
        """特徵紀錄裡混進「答案」欄位，但它不在資料集版本的特徵清單裡：模型看不到它。"""
        samples = make_samples()
        leaked = [
            replace(
                sample,
                features={
                    **sample.features,
                    "label_is_win": float(sample.outcome == "tp_first"),
                    "label_realized_r_net": sample.realized_r_net,
                },
            )
            for sample in samples
        ]

        clean_model, clean = trained_on(db_session, settings, samples, spec, "clean")
        leaked_model, with_leak = trained_on(db_session, settings, leaked, spec, "leaked")

        assert leaked_model.feature_names == list(FEATURE_NAMES)
        assert with_leak == clean
        assert leaked_model.artifact_checksum == clean_model.artifact_checksum

    def test_model_input_is_exactly_the_feature_list_of_the_dataset_version(
        self, db_session: Session, settings: Settings, spec: dict[str, Any]
    ) -> None:
        subset = ("signal_0", "noise_1")

        model, _ = trained_on(
            db_session, settings, make_samples(), spec, "subset", feature_names=subset
        )

        assert model.feature_names == list(subset)
        explained = {row["feature"] for row in model.explanation["features"]}
        assert explained == set(subset)


@pytest.mark.parametrize("spec", SPECS, ids=SPEC_IDS)
class TestWhatHappenedLaterDoesNotChangePredictions:
    def test_answers_of_the_test_split_change_neither_the_model_nor_any_prediction(
        self, db_session: Session, settings: Settings, spec: dict[str, Any]
    ) -> None:
        samples = make_samples()
        altered = [with_changed_outcome(s) if s.split == "test" else s for s in samples]

        original_model, original = trained_on(db_session, settings, samples, spec, "original")
        altered_model, changed = trained_on(db_session, settings, altered, spec, "altered")

        assert changed == original
        assert altered_model.artifact_checksum == original_model.artifact_checksum
        # 改變的只有評估結果
        assert altered_model.report["verdict"] != original_model.report["verdict"]

    def test_fields_set_after_detection_are_not_inputs(
        self, db_session: Session, settings: Settings, spec: dict[str, Any]
    ) -> None:
        """Setup 之後才失效（`invalidated_at`）是未來資訊：寫進去之後，模型與預測都不變。"""
        samples = make_samples()
        _, before = trained_on(db_session, settings, samples, spec, "plain")
        version = store_dataset(db_session, settings, samples, name="invalidated")
        db_session.execute(
            update(DetectedSetupRecord)
            .where(DetectedSetupRecord.dataset_version_id == version.id)
            .values(
                invalidated_at=DetectedSetupRecord.detected_at + timedelta(minutes=5),
                invalidation_reason="stop_hit",
            )
        )

        _, after = train(db_session, version, spec)

        assert after == before


class TestPredictionsComeFromFeaturesAlone:
    def test_stored_predictions_can_be_recomputed_from_the_feature_records(
        self, db_session: Session, settings: Settings
    ) -> None:
        version = store_dataset(db_session, settings)
        model, stored = train(db_session, version, CLASSIFIER_SPEC)
        artifact = db_session.get_one(ModelArtifact, model.id)
        loaded = deserialize(artifact.content, model.artifact_checksum, model.library_versions)
        rows = db_session.execute(
            select(DetectedSetupRecord.setup_id, FeatureRecord.values)
            .join(FeatureRecord, FeatureRecord.setup_ref == DetectedSetupRecord.id)
            .where(DetectedSetupRecord.dataset_version_id == version.id)
        ).all()
        matrix = np.array(
            [
                [np.nan if values[name] is None else values[name] for name in model.feature_names]
                for _, values in rows
            ],
            dtype=np.float64,
        )

        recomputed = loaded.probabilities(matrix)

        assert len(rows) == len(stored) == 600
        for (setup_id, _), probabilities in zip(rows, recomputed, strict=True):
            assert stored[setup_id][1:4] == pytest.approx(probabilities.tolist())


class TestWhichSamplesAreUsed:
    def test_splits_that_overlap_in_time_are_refused(
        self, db_session: Session, settings: Settings
    ) -> None:
        samples = make_samples()
        last_train = max(
            (s for s in samples if s.split == "train"), key=lambda item: item.detected_at
        )
        # 訓練集最後一筆的結果，要到驗證集開始之後才確定
        late = replace(last_train, label_end_time=last_train.detected_at + timedelta(days=3))
        overlapping = [late if s.setup_id == late.setup_id else s for s in samples]
        version = store_dataset(db_session, settings, overlapping)
        job = pending_job(db_session, version)

        with pytest.raises(TrainingJobError, match="切分有時間上的重疊"):
            train_model(db_session, job.id, max_samples=MAX_SAMPLES)

        assert db_session.scalars(select(ModelRecord)).all() == []

    @pytest.mark.parametrize("spec", SPECS, ids=SPEC_IDS)
    def test_purged_and_untraded_samples_are_neither_used_nor_predicted(
        self, db_session: Session, settings: Settings, spec: dict[str, Any]
    ) -> None:
        samples = make_samples()
        purged = {s.setup_id for s in samples[400:420]}
        cancelled = {s.setup_id for s in samples[100:110]}
        kept = [s for s in samples if s.setup_id not in purged | cancelled]

        def excluded(sample: TrainingSample) -> TrainingSample:
            if sample.setup_id in purged:
                return replace(with_changed_outcome(sample), split="purged")
            if sample.setup_id in cancelled:
                return untraded(sample)
            return sample

        _, without = trained_on(db_session, settings, kept, spec, "kept-only")
        _, with_excluded = trained_on(
            db_session, settings, [excluded(s) for s in samples], spec, "with-excluded"
        )

        assert with_excluded == without
        assert (purged | cancelled).isdisjoint(with_excluded)

    def test_training_never_writes_to_the_dataset(
        self, db_session: Session, settings: Settings
    ) -> None:
        version = store_dataset(db_session, settings)

        def snapshot() -> list[tuple[Any, ...]]:
            rows = db_session.execute(
                select(
                    DetectedSetupRecord.setup_id,
                    FeatureRecord.values,
                    LabelRecord.outcome,
                    LabelRecord.split,
                    LabelRecord.sample_weight,
                    LabelRecord.realized_r_net,
                )
                .join(FeatureRecord, FeatureRecord.setup_ref == DetectedSetupRecord.id)
                .join(LabelRecord, LabelRecord.setup_ref == DetectedSetupRecord.id)
                .where(DetectedSetupRecord.dataset_version_id == version.id)
                .order_by(DetectedSetupRecord.id)
            )
            return [tuple(row) for row in rows]

        before = snapshot()

        train(db_session, version, CLASSIFIER_SPEC)

        assert snapshot() == before
