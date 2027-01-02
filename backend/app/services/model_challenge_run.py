"""模型比較的執行：（需要時）用較新的行情重新訓練 → 新舊模型在兩者都沒看過的樣本上比較。

比較通過也**不會**啟用任何模型；啟用要由管理員另外操作，而且會再檢查一次（見 `model_api.py`）。
"""

import uuid
from dataclasses import dataclass
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.jobs import JobStatus
from app.core.jsonable import json_safe
from app.models import DatasetVersion, ModelChallenge, ModelRecord, TrainingJob
from app.modules.training.challenge import compare, newer_than
from app.modules.training.challenge_policy import ChallengePolicy
from app.modules.training.samples import TrainingDataError, prepare
from app.modules.training.spec_io import spec_from_dict
from app.services.backtest_model_rules import ModelFilterError
from app.services.backtest_models import load_predictor
from app.services.dataset_build import (
    DatasetAlreadyBuildingError,
    DatasetBuildError,
    build_dataset,
)
from app.services.job_runner import reopen, run_job
from app.services.model_challenges import CHALLENGE_JOB, ModelChallengeError
from app.services.training_jobs import (
    TrainingAlreadyRunningError,
    TrainingJobError,
    create_training_job,
)
from app.services.training_run import train_model
from app.services.training_source import TrainingSourceError, load_source

STAGE_BUILDING, STAGE_TRAINING, STAGE_COMPARING = "building", "training", "comparing"
STOPPED_MESSAGE = "模型的比較超過時間上限，已被 worker 停止。請重新執行"
_STEP_ERRORS = (
    DatasetBuildError,
    DatasetAlreadyBuildingError,
    TrainingJobError,
    TrainingAlreadyRunningError,
    TrainingSourceError,
    TrainingDataError,
    ModelFilterError,
)


@dataclass(frozen=True, slots=True)
class ChallengeLimits:
    max_bars: int
    max_samples: int
    dataset_seconds: float
    training_seconds: float

    @classmethod
    def from_settings(cls, settings: Settings) -> "ChallengeLimits":
        return cls(
            max_bars=settings.dataset_max_bars,
            max_samples=settings.training_max_samples,
            dataset_seconds=settings.dataset_time_limit_seconds,
            training_seconds=settings.training_time_limit_seconds,
        )


type StopErrors = tuple[type[Exception], ...]


def _reopen_failed(session: Session, step: DatasetVersion | TrainingJob) -> None:
    """重新執行比較時，上一次失敗的那一步也要再做一次。"""
    if step.status == JobStatus.FAILED.value:
        reopen(step)
        session.commit()


def _build(
    session: Session, record: ModelChallenge, limits: ChallengeLimits, stop: StopErrors
) -> DatasetVersion:
    version = session.get_one(DatasetVersion, record.dataset_version_id)
    _reopen_failed(session, version)
    return build_dataset(
        session,
        version.id,
        max_bars=limits.max_bars,
        time_limit_seconds=limits.dataset_seconds,
        stop_errors=stop,
    )


def _train(
    session: Session,
    record: ModelChallenge,
    version: DatasetVersion,
    limits: ChallengeLimits,
    stop: StopErrors,
) -> uuid.UUID:
    if record.training_job_id is None:
        champion = session.get_one(ModelRecord, record.champion_id)
        try:
            job = create_training_job(
                session,
                name=champion.name,
                version=version,
                spec=spec_from_dict(champion.spec),
                requested_by=record.requested_by,
            )
        except ValueError as exc:
            raise ModelChallengeError(str(exc)) from exc
        record.training_job_id = job.id
        session.commit()
    job = session.get_one(TrainingJob, record.training_job_id)
    _reopen_failed(session, job)
    train_model(
        session,
        job.id,
        max_samples=limits.max_samples,
        time_limit_seconds=limits.training_seconds,
        stop_errors=stop,
    )
    return session.scalars(
        select(ModelRecord.id).where(ModelRecord.training_job_id == job.id)
    ).one()


def _report(session: Session, record: ModelChallenge, limits: ChallengeLimits) -> dict[str, Any]:
    champion = session.get_one(ModelRecord, record.champion_id)
    challenger = session.get_one(ModelRecord, record.challenger_id)
    since = session.get_one(DatasetVersion, champion.dataset_version_id).range_end
    version = session.get_one(DatasetVersion, challenger.dataset_version_id)
    source = load_source(session, version, max_samples=limits.max_samples)
    missing = sorted(set(champion.feature_names) - set(source.feature_names))
    if missing:
        raise ModelChallengeError(f"新的資料集缺少衛冕者需要的 {len(missing)} 個特徵，無法比較")
    data = [
        newer_than(prepare(source.samples, model.feature_names).test, since)
        for model in (champion, challenger)
    ]
    report = compare(
        load_predictor(session, champion),
        load_predictor(session, challenger),
        champion_data=data[0],
        challenger_data=data[1],
        policy=ChallengePolicy.from_dict(record.policy),
    )
    earlier = select(func.count()).where(
        ModelChallenge.champion_id == champion.id,
        ModelChallenge.status == JobStatus.SUCCEEDED.value,
    )
    # 同一個衛冕者比得越多次，越容易碰巧有一次通過；次數跟著結果一起顯示
    return {**report, "since": since.isoformat(), "attempt": (session.scalar(earlier) or 0) + 1}


def _execute(
    session: Session, record: ModelChallenge, limits: ChallengeLimits, stop: StopErrors
) -> None:
    def enter(stage: str) -> None:
        record.stage = stage
        session.commit()  # 先 commit，進度才查得到；已經完成的步驟也不會因為後面失敗而消失

    if record.challenger_id is None:
        enter(STAGE_BUILDING)
        version = _build(session, record, limits, stop)
        enter(STAGE_TRAINING)
        record.challenger_id = _train(session, record, version, limits, stop)
    enter(STAGE_COMPARING)
    report = _report(session, record, limits)
    record.report = json_safe(report)
    record.passed = bool(report["passed"])


def run_challenge(
    session: Session,
    challenge_id: uuid.UUID,
    *,
    limits: ChallengeLimits,
    stop_errors: StopErrors = (),
) -> ModelChallenge:
    """執行一個比較。失敗時把狀態與原因寫回，再把例外往上拋；重新執行時從沒有完成的那一步接著做。"""

    def execute(record: ModelChallenge, started: float) -> None:
        try:
            _execute(session, record, limits, stop_errors)
        except _STEP_ERRORS as exc:
            raise ModelChallengeError(str(exc)) from exc
        except stop_errors as exc:
            raise ModelChallengeError(STOPPED_MESSAGE) from exc

    return run_job(session, CHALLENGE_JOB, challenge_id, execute)
