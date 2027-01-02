"""Model API 的應用層流程（async）：模型清單、評估報告、預測，以及啟用與停用。

啟用是唯一會讓模型「被使用」的動作，所以它：
- 只能由管理員明確呼叫（訓練完成不會自動啟用）；
- 每一次都依目前的門檻重新檢查，沒有通過就拒絕，沒有略過的選項；
- 已經有使用中的模型時，要先通過新舊模型的比較才能替換（見 `model_challenges.py`）；
- 成功與被拒絕都留下稽核紀錄，每一次改變另外記在 `model_activations`，回復時靠它找到上一個模型。
"""

import asyncio
import uuid
from collections.abc import Mapping
from datetime import UTC, datetime
from typing import Any

from fastapi import status
from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import AppError, NotFoundError
from app.models import (
    DatasetVersion,
    DetectedSetupRecord,
    FeatureDataset,
    LabelRecord,
    ModelActivation,
    ModelArtifact,
    ModelRecord,
    PredictionRecord,
)
from app.modules.training.artifact import checksum, version_problems
from app.modules.training.gates import GateCheck, GateResult, evaluate_gates
from app.modules.training.samples import PRIMARY_TARGET
from app.modules.training.spec import TRAINING_VERSION, TrainingTask
from app.repositories.model_lifecycle import (
    ACTIVATE,
    DEACTIVATE,
    ROLLBACK,
    passed_challenge_stmt,
    replaced_by_stmt,
    rolled_back_stmt,
)
from app.repositories.training import (
    evaluations_stmt,
    model_list_stmt,
    models_on_dataset_stmt,
    models_stmt,
    predictions_stmt,
)
from app.schemas.training import (
    ActualOutcomeOut,
    GatesOut,
    HeadlineOut,
    IntervalOut,
    ModelDetailOut,
    ModelMetricsOut,
    ModelOut,
    ModelRefOut,
    PredictionOut,
    SplitReuseOut,
)
from app.services.audit import record_audit
from app.services.training_api import dataset_ref

ACTIVATE_AUDIT_ACTION = "model.activate"
REFUSED_AUDIT_ACTION = "model.activate.refused"
DEACTIVATE_AUDIT_ACTION = "model.deactivate"
ROLLBACK_AUDIT_ACTION = "model.rollback"
GATE_TRAINING_VERSION = "training_version"
GATE_LIBRARIES = "library_versions"
GATE_ARTIFACT = "artifact_checksum"
SPLITS_KEY = "splits"
CONFLICT = status.HTTP_409_CONFLICT
# 啟用與停用一次只處理一個：「每一種模型最多一個使用中」的判斷才不會互相看不到
_ACTIVATION_LOCK = text("SELECT pg_advisory_xact_lock(hashtextextended('model-activation', 0))")
REUSE_NOTE = (
    "同一個資料集版本的測試集已經用來評估過 {count} 個同類的模型。"
    "從中挑表現最好的那一個，它在測試集上的數字會偏樂觀；要確認請用新的資料再評估一次"
)


# ---- 輸出格式 ----
def _interval(value: Any) -> IntervalOut | None:
    if not isinstance(value, Mapping):
        return None
    return IntervalOut(mean=value["mean"], low=value["low"], high=value["high"])


def _classification_headline(metrics: Mapping[str, Any]) -> HeadlineOut:
    final = metrics.get("calibrated") or metrics["uncalibrated"]
    return HeadlineOut(
        samples=final["count"],
        metric="log_loss",
        model=final["log_loss"],
        baseline=metrics["baseline"]["log_loss"],
        improvement=_interval(metrics["comparison"]["log_loss_improvement"]),
        calibration_error=final["expected_calibration_error_tp"],
        ranking=final["roc_auc_tp"],
    )


def _regression_headline(metrics: Mapping[str, Any]) -> HeadlineOut:
    """三個數字都是平方誤差（RMSE 的平方），「基準 − 模型」才會等於改善的平均。"""
    primary = metrics[PRIMARY_TARGET]
    return HeadlineOut(
        samples=primary["model"]["count"],
        metric="squared_error",
        model=primary["model"]["rmse"] ** 2,
        baseline=primary["comparison"]["baseline_rmse"] ** 2,
        improvement=_interval(primary["comparison"]["squared_error_improvement"]),
        calibration_error=None,
        ranking=primary["model"]["spearman"],
    )


def headline(task: str, metrics: Any) -> HeadlineOut | None:
    """測試集上用來比較各模型的幾個數字；沒有測試集的指標（或內容不完整）時是 `None`。"""
    if not isinstance(metrics, Mapping):
        return None
    try:
        if task == TrainingTask.CLASSIFICATION.value:
            return _classification_headline(metrics)
        return _regression_headline(metrics)
    except (KeyError, TypeError):
        return None


def _model_fields(
    model: ModelRecord, version: DatasetVersion, dataset: FeatureDataset, test_metrics: Any
) -> dict[str, Any]:
    return {
        "id": model.id,
        "name": model.name,
        "version": model.version,
        "task": model.task,
        "algorithm": model.algorithm,
        "dataset": dataset_ref(version, dataset),
        "training_job_id": model.training_job_id,
        "spec_fingerprint": model.spec_fingerprint,
        "training_version": model.training_version,
        "feature_version": model.feature_version,
        "beats_baseline": model.beats_baseline,
        "summary": model.summary,
        "gates_passed": bool(model.gates.get("passed")),
        "is_active": model.is_active,
        "activated_at": model.activated_at,
        "activated_by": model.activated_by,
        "deactivated_at": model.deactivated_at,
        "headline": headline(model.task, test_metrics),
        "mlflow_run_id": model.mlflow_run_id,
        "tracking_error": model.tracking_error,
        "created_by": model.created_by,
        "created_at": model.created_at,
    }


def _gates_out(result: GateResult) -> GatesOut:
    return GatesOut(**result.to_dict())


# ---- 查詢 ----
async def list_models(
    db: AsyncSession,
    *,
    task: TrainingTask | None,
    name: str | None,
    dataset_version_id: uuid.UUID | None,
    is_active: bool | None,
    limit: int,
) -> list[ModelOut]:
    stmt = model_list_stmt().limit(limit)
    if task:
        stmt = stmt.where(ModelRecord.task == task.value)
    if name:
        stmt = stmt.where(ModelRecord.name == name)
    if dataset_version_id:
        stmt = stmt.where(ModelRecord.dataset_version_id == dataset_version_id)
    if is_active is not None:
        stmt = stmt.where(ModelRecord.is_active.is_(is_active))
    return [ModelOut(**_model_fields(*row)) for row in await db.execute(stmt)]


async def _require_model(
    db: AsyncSession, model_id: uuid.UUID, *, for_update: bool = False
) -> tuple[ModelRecord, DatasetVersion, FeatureDataset]:
    stmt = models_stmt().where(ModelRecord.id == model_id)
    if for_update:
        stmt = stmt.with_for_update(of=ModelRecord)
    row = (await db.execute(stmt)).first()
    if row is None:
        raise NotFoundError(f"找不到模型 {model_id}")
    return row[0], row[1], row[2]


async def _split_metrics(db: AsyncSession, model: ModelRecord) -> dict[str, Any]:
    rows = await db.scalars(evaluations_stmt(model.id))
    return {row.split: row.metrics for row in rows}


def _version_check(model: ModelRecord) -> GateCheck:
    """評估報告是不是用目前這一版的規則產生的。

    門檻讀的是登錄時存下來的報告；評估的算法（基準、校準、指標）改過之後，
    舊報告上的結論就不是用現在的標準判定的，不能拿來啟用。
    """
    if model.training_version != TRAINING_VERSION:
        return GateCheck(
            GATE_TRAINING_VERSION,
            False,
            f"這個模型是用訓練流程 {model.training_version} 評估的，目前是 {TRAINING_VERSION}："
            "評估的方法已經不同，請用目前的版本重新訓練",
        )
    return GateCheck(GATE_TRAINING_VERSION, True, f"評估用的是目前的訓練流程（{TRAINING_VERSION}）")


def _library_check(model: ModelRecord) -> GateCheck:
    problems = version_problems(model.library_versions)
    if problems:
        return GateCheck(
            GATE_LIBRARIES,
            False,
            f"目前的執行環境與訓練時不同：{'、'.join(problems)}。"
            "模型檔不保證跨版本可用，請用目前的環境重新訓練",
        )
    return GateCheck(GATE_LIBRARIES, True, "執行環境的 Python 與套件版本和訓練時相同")


async def _artifact_check(db: AsyncSession, model: ModelRecord) -> GateCheck:
    content = await db.scalar(
        select(ModelArtifact.content).where(ModelArtifact.model_id == model.id)
    )
    if content is None:
        return GateCheck(GATE_ARTIFACT, False, "找不到這個模型的模型檔")
    digest = await asyncio.to_thread(checksum, content)
    if digest != model.artifact_checksum:
        return GateCheck(GATE_ARTIFACT, False, "模型檔的內容與登錄時的檢查碼不符")
    return GateCheck(GATE_ARTIFACT, True, "模型檔的內容與登錄時的檢查碼相符")


async def _activation_checks(
    db: AsyncSession, model: ModelRecord, splits: Mapping[str, Any], *, verify_artifact: bool
) -> GateResult:
    """依目前的門檻與執行環境重新檢查。`verify_artifact`：連模型檔的內容也核對（啟用時才做）。"""
    gates = evaluate_gates({**model.report, SPLITS_KEY: splits})
    checks = [*gates.checks, _version_check(model), _library_check(model)]
    if verify_artifact:
        checks.append(await _artifact_check(db, model))
    return GateResult(tuple(checks))


async def _split_reuse(db: AsyncSession, model: ModelRecord) -> SplitReuseOut:
    count = await db.scalar(models_on_dataset_stmt(model.dataset_version_id, model.task)) or 0
    return SplitReuseOut(count=count, note=REUSE_NOTE.format(count=count) if count > 1 else None)


async def _rollback_target(db: AsyncSession, model: ModelRecord) -> ModelRefOut | None:
    """使用中的模型可以換回哪一個；不是使用中、或當初沒有換下任何模型時是 None。"""
    previous_id = await db.scalar(replaced_by_stmt(model.id)) if model.is_active else None
    if previous_id is None:
        return None
    previous = await db.get_one(ModelRecord, previous_id)
    return ModelRefOut(id=previous.id, name=previous.name, version=previous.version)


async def _detail(
    db: AsyncSession, model: ModelRecord, version: DatasetVersion, dataset: FeatureDataset
) -> ModelDetailOut:
    splits = await _split_metrics(db, model)
    activation = await _activation_checks(db, model, splits, verify_artifact=False)
    return ModelDetailOut(
        **_model_fields(model, version, dataset, splits.get("test")),
        spec=model.spec,
        feature_names=model.feature_names,
        dataset_versions=model.dataset_versions,
        dataset_checksum=model.dataset_checksum,
        library_versions=model.library_versions,
        artifact_checksum=model.artifact_checksum,
        artifact_size=model.artifact_size,
        report=model.report,
        explanation=model.explanation,
        gates=GatesOut(**model.gates),
        activation=_gates_out(activation),
        test_reuse=await _split_reuse(db, model),
        rollback_target=await _rollback_target(db, model),
    )


async def get_model(db: AsyncSession, model_id: uuid.UUID) -> ModelDetailOut:
    return await _detail(db, *await _require_model(db, model_id))


async def get_metrics(db: AsyncSession, model_id: uuid.UUID) -> ModelMetricsOut:
    model, _, _ = await _require_model(db, model_id)
    report = model.report
    return ModelMetricsOut(
        model_id=model.id,
        task=model.task,
        sample_counts=report["sample_counts"],
        splits=await _split_metrics(db, model),
        baseline=report["baseline"],
        calibration=report.get("calibration"),
        selection=report["selection"],
        verdict=report["verdict"],
        warnings=report["warnings"],
        notes=report["notes"],
    )


def _prediction_out(
    prediction: PredictionRecord, setup: DetectedSetupRecord, symbol: str, label: LabelRecord
) -> PredictionOut:
    return PredictionOut(
        setup_id=setup.setup_id,
        symbol=symbol,
        timeframe=setup.timeframe,
        definition=setup.definition,
        direction=setup.direction,
        detected_at=setup.detected_at,
        split=prediction.split,
        setup_score=prediction.setup_score,
        probability_tp=prediction.probability_tp,
        probability_sl=prediction.probability_sl,
        probability_timeout=prediction.probability_timeout,
        risk_score=prediction.risk_score,
        confidence=prediction.confidence,
        expected_r=prediction.expected_r,
        expected_mfe_r=prediction.expected_mfe_r,
        expected_mae_r=prediction.expected_mae_r,
        expected_bars_held=prediction.expected_bars_held,
        contributions=prediction.contributions,
        actual=ActualOutcomeOut(outcome=label.outcome, realized_r_net=label.realized_r_net),
    )


async def list_predictions(
    db: AsyncSession, model_id: uuid.UUID, *, split: str | None, limit: int, offset: int
) -> tuple[list[PredictionOut], int]:
    """（這一頁的預測, 符合條件的總筆數）。分數高的在前。"""
    model, _, _ = await _require_model(db, model_id)
    stmt = predictions_stmt(model.id, split)
    total = await db.scalar(select(func.count()).select_from(stmt.order_by(None).subquery())) or 0
    rows = await db.execute(stmt.limit(limit).offset(offset))
    return [_prediction_out(*row) for row in rows], total


# ---- 啟用與停用 ----
def _identity(model: ModelRecord) -> dict[str, Any]:
    return {"name": model.name, "version": model.version, "task": model.task}


async def _refuse_failed_gates(
    db: AsyncSession, model: ModelRecord, result: GateResult, *, actor: str, request_ip: str | None
) -> None:
    """沒有通過檢查：留下稽核紀錄並拒絕。"""
    failures = [check.to_dict() for check in result.failures]
    record_audit(
        db,
        actor=actor,
        action=REFUSED_AUDIT_ACTION,
        target_type="model",
        target_id=str(model.id),
        request_ip=request_ip,
        detail={**_identity(model), "failed": failures},
    )
    await db.commit()
    raise AppError(
        "MODEL_GATES_FAILED",
        f"模型 {model.name} v{model.version} 有 {len(failures)} 項啟用的檢查沒有通過，不能啟用",
        status_code=CONFLICT,
        details={"checks": [check.to_dict() for check in result.checks]},
    )


async def _require_challenge(
    db: AsyncSession, champion: ModelRecord, model: ModelRecord
) -> uuid.UUID:
    """要換掉使用中的模型，必須先在兩者都沒看過的行情上比較過，而且通過。"""
    current = f"{champion.name} v{champion.version}"
    if await db.scalar(rolled_back_stmt(model.id)) is not None:
        raise AppError(
            "MODEL_COMPARISON_REQUIRED",
            f"{model.name} v{model.version} 曾經被換回上一個模型，不能再直接替換 {current}。"
            "請用較新的行情重新訓練並比較",
            status_code=CONFLICT,
        )
    challenge_id = await db.scalar(passed_challenge_stmt(champion.id, model.id))
    if challenge_id is None:
        raise AppError(
            "MODEL_COMPARISON_REQUIRED",
            f"目前使用中的是 {current}。要先和它比較並通過，才能換成 "
            f"{model.name} v{model.version}",
            status_code=CONFLICT,
        )
    found: uuid.UUID = challenge_id
    return found


async def _active_model(db: AsyncSession, task: str) -> ModelRecord | None:
    return await db.scalar(
        select(ModelRecord)
        .where(ModelRecord.task == task, ModelRecord.is_active.is_(True))
        .with_for_update()
    )


async def _switch(
    db: AsyncSession,
    model: ModelRecord,
    previous: ModelRecord | None,
    *,
    action: str,
    actor: str,
    challenge_id: uuid.UUID | None = None,
) -> None:
    """在同一個交易裡停用舊的、啟用新的，並記下這一次改變。"""
    now = datetime.now(UTC)
    if previous is not None:
        previous.is_active = False
        previous.deactivated_at = now
        await db.flush()  # 先停用舊的，再啟用新的：同一種模型任何時刻最多一個使用中
    model.is_active = True
    model.activated_at = now
    model.activated_by = actor
    model.deactivated_at = None
    db.add(
        ModelActivation(
            task=model.task,
            action=action,
            model_id=model.id,
            previous_model_id=previous.id if previous is not None else None,
            challenge_id=challenge_id,
            actor=actor,
        )
    )


async def activate_model(
    db: AsyncSession, model_id: uuid.UUID, *, actor: str, request_ip: str | None
) -> ModelDetailOut:
    """把模型設為使用中。沒有通過檢查就拒絕；同一種模型已經有使用中的，還要通過比較才能替換。"""
    await db.execute(_ACTIVATION_LOCK)
    model, version, dataset = await _require_model(db, model_id, for_update=True)
    if model.is_active:
        raise AppError(
            "MODEL_ALREADY_ACTIVE",
            f"模型 {model.name} v{model.version} 已經是使用中",
            status_code=CONFLICT,
        )
    splits = await _split_metrics(db, model)
    result = await _activation_checks(db, model, splits, verify_artifact=True)
    if not result.passed:
        await _refuse_failed_gates(db, model, result, actor=actor, request_ip=request_ip)
    previous = await _active_model(db, model.task)
    challenge_id = await _require_challenge(db, previous, model) if previous else None
    await _switch(db, model, previous, action=ACTIVATE, actor=actor, challenge_id=challenge_id)
    record_audit(
        db,
        actor=actor,
        action=ACTIVATE_AUDIT_ACTION,
        target_type="model",
        target_id=str(model.id),
        request_ip=request_ip,
        detail={
            **_identity(model),
            "replaced_model_id": str(previous.id) if previous is not None else None,
            "challenge_id": str(challenge_id) if challenge_id else None,
            "checks": [check.to_dict() for check in result.checks],
        },
    )
    await db.commit()
    return await _detail(db, model, version, dataset)


def _require_active(model: ModelRecord) -> None:
    if not model.is_active:
        raise AppError(
            "MODEL_NOT_ACTIVE",
            f"模型 {model.name} v{model.version} 目前不是使用中",
            status_code=CONFLICT,
        )


async def rollback_model(
    db: AsyncSession, model_id: uuid.UUID, *, actor: str, request_ip: str | None
) -> ModelDetailOut:
    """把使用中的模型換回它當初換下來的那一個，回傳換回來的模型。

    換回去的模型一樣要通過目前的啟用檢查（模型檔完整、執行環境相同）；不需要再比較一次。
    """
    await db.execute(_ACTIVATION_LOCK)
    model, _, _ = await _require_model(db, model_id, for_update=True)
    _require_active(model)
    target_id = await db.scalar(replaced_by_stmt(model.id))
    if target_id is None:
        raise AppError(
            "NO_PREVIOUS_MODEL",
            f"模型 {model.name} v{model.version} 啟用時沒有換下任何模型，沒有可以回復的對象；"
            "要停止使用請改用停用",
            status_code=CONFLICT,
        )
    target, version, dataset = await _require_model(db, target_id, for_update=True)
    splits = await _split_metrics(db, target)
    result = await _activation_checks(db, target, splits, verify_artifact=True)
    if not result.passed:
        await _refuse_failed_gates(db, target, result, actor=actor, request_ip=request_ip)
    await _switch(db, target, model, action=ROLLBACK, actor=actor)
    record_audit(
        db,
        actor=actor,
        action=ROLLBACK_AUDIT_ACTION,
        target_type="model",
        target_id=str(target.id),
        request_ip=request_ip,
        detail={**_identity(target), "replaced_model_id": str(model.id)},
    )
    await db.commit()
    return await _detail(db, target, version, dataset)


async def deactivate_model(
    db: AsyncSession, model_id: uuid.UUID, *, actor: str, request_ip: str | None
) -> ModelDetailOut:
    """把使用中的模型停用。停用之後這一種模型就沒有使用中的版本，直到再啟用一個。"""
    await db.execute(_ACTIVATION_LOCK)
    model, version, dataset = await _require_model(db, model_id, for_update=True)
    _require_active(model)
    model.is_active = False
    model.deactivated_at = datetime.now(UTC)
    db.add(ModelActivation(task=model.task, action=DEACTIVATE, model_id=model.id, actor=actor))
    record_audit(
        db,
        actor=actor,
        action=DEACTIVATE_AUDIT_ACTION,
        target_type="model",
        target_id=str(model.id),
        request_ip=request_ip,
        detail=_identity(model),
    )
    await db.commit()
    return await _detail(db, model, version, dataset)
