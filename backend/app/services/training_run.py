"""模型訓練的執行（在 worker 內以同步方式進行）。

一次訓練 = 一份固定的設定 + 一個已建好的資料集版本。流程：

1. 還原設定（建立時就完整存下來），確認它與識別碼相符。
2. 讀出資料集版本的樣本，整理成訓練用的矩陣（只用有成交的樣本，沿用資料集的時間切分）。
3. 訓練、校準並評估（見 `modules/training`）；在測試集上解釋模型。
4. 登錄模型：模型檔、評估報告、啟用門檻的檢查結果與每筆 Setup 的預測。

每進入一個階段就先 commit 階段名稱，讓進度查得到（那個時刻還沒有寫入任何結果）；
第 4 步寫入的內容則和「工作成功」一起 commit——訓練失敗就不會留下任何模型。
新模型一律是「未使用」，這裡不會啟用任何模型。

執行的流程（同時只有一個執行者、失敗與中斷如實標記）見 `job_runner.py`。
"""

import logging
import time
import uuid

from sqlalchemy.orm import Session

from app.models import DatasetVersion, TrainingJob
from app.modules.training.algorithms import AlgorithmUnavailableError
from app.modules.training.artifact import ArtifactError, serialize
from app.modules.training.classifier import ClassifierResult, train_classifier
from app.modules.training.explain import Explanation, explain_classifier, explain_regressor
from app.modules.training.regressor import train_regressor
from app.modules.training.samples import TrainingData, TrainingDataError, prepare
from app.modules.training.spec import TrainingSpec, TrainingTask
from app.modules.training.spec_io import spec_from_dict
from app.services.job_runner import run_job
from app.services.training_jobs import TRAINING_JOB, TrainingJobError
from app.services.training_source import TrainingSourceError, load_source
from app.services.training_store import EXPLAINED_SPLIT, TrainingResult, store_model

logger = logging.getLogger(__name__)

STAGE_LOADING = "loading"
STAGE_TRAINING = "training"
STAGE_EXPLAINING = "explaining"
STAGE_SAVING = "saving"
STOPPED_BY_WORKER_MESSAGE = (
    "模型訓練超過時間上限，已被 worker 停止，沒有留下任何模型。"
    "請減少樹的數量、降低深度，或改用較小的資料集後重新執行"
)


def train_model(
    session: Session,
    job_id: uuid.UUID,
    *,
    max_samples: int,
    time_limit_seconds: float | None = None,
    stop_errors: tuple[type[Exception], ...] = (),
) -> TrainingJob:
    """執行訓練工作。失敗時把狀態與錯誤訊息寫回，再把例外往上拋。

    已經結束的工作（成功或失敗）不會因為又收到一則訊息就重跑。
    `stop_errors`：執行環境用來表示「時間到了」的例外（例如 Celery 的軟性時間上限）。
    訓練自己的時間檢查只在各階段之間進行；卡在某個階段裡而被執行環境停下來時，
    同樣留下清楚的失敗訊息，而不是停在 running。
    """

    def execute(job: TrainingJob, started: float) -> None:
        try:
            _execute(session, job, max_samples, started, time_limit_seconds, stop_errors)
        except stop_errors as exc:
            raise TrainingJobError(STOPPED_BY_WORKER_MESSAGE) from exc

    return run_job(session, TRAINING_JOB, job_id, execute)


def _restore_spec(job: TrainingJob) -> TrainingSpec:
    try:
        spec = spec_from_dict(job.spec)
    except ValueError as exc:
        raise TrainingJobError(f"這個工作儲存的訓練設定無法使用：{exc}") from exc
    if spec.fingerprint() != job.spec_fingerprint:
        # 設定在建立之後被改過或損毀：訓練出來的就不再是這個識別碼所代表的模型
        raise TrainingJobError("這個工作儲存的訓練設定與它的識別碼不符，無法確定原本的設定")
    return spec


def _check_deadline(started: float, limit: float | None) -> None:
    if limit is not None and time.monotonic() - started >= limit:
        raise TrainingJobError(
            f"模型訓練超過時間上限（{limit:g} 秒）已停止，沒有留下任何模型。"
            "請減少樹的數量、降低深度，或改用較小的資料集後重新執行"
        )


def _train(spec: TrainingSpec, data: TrainingData) -> TrainingResult:
    try:
        if spec.task is TrainingTask.CLASSIFICATION:
            return train_classifier(spec, data)
        return train_regressor(spec, data)
    except (TrainingDataError, AlgorithmUnavailableError) as exc:
        raise TrainingJobError(str(exc)) from exc


def _explain(
    result: TrainingResult, data: TrainingData, stop_errors: tuple[type[Exception], ...]
) -> Explanation:
    split = data.split(EXPLAINED_SPLIT)
    if isinstance(result, ClassifierResult):
        return explain_classifier(result.model, split, stop_errors=stop_errors)
    return explain_regressor(result.model, split, stop_errors=stop_errors)


def _execute(
    session: Session,
    job: TrainingJob,
    max_samples: int,
    started: float,
    time_limit_seconds: float | None,
    stop_errors: tuple[type[Exception], ...],
) -> None:
    def enter(stage: str) -> None:
        _check_deadline(started, time_limit_seconds)
        job.stage = stage
        session.commit()  # 進入每個階段時都還沒有寫入任何結果：先 commit，進度才查得到

    spec = _restore_spec(job)
    version = session.get(DatasetVersion, job.dataset_version_id)
    if version is None:
        raise TrainingJobError("找不到這次訓練使用的資料集版本")

    enter(STAGE_LOADING)
    try:
        source = load_source(session, version, max_samples=max_samples)
        data = prepare(source.samples, source.feature_names)
    except (TrainingSourceError, TrainingDataError) as exc:
        raise TrainingJobError(str(exc)) from exc

    enter(STAGE_TRAINING)
    result = _train(spec, data)

    enter(STAGE_EXPLAINING)
    explanation = _explain(result, data, stop_errors)

    enter(STAGE_SAVING)
    try:
        payload = serialize(result.model)
    except ArtifactError as exc:
        raise TrainingJobError(str(exc)) from exc
    model = store_model(
        session,
        job,
        version,
        data=data,
        result=result,
        source=source,
        explanation=explanation,
        payload=payload,
    )
    logger.info(
        "模型已登錄 model=%s name=%s v%d task=%s algorithm=%s beats_baseline=%s",
        model.id,
        model.name,
        model.version,
        model.task,
        model.algorithm,
        model.beats_baseline,
    )
