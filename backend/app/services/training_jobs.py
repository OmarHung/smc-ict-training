"""訓練工作：建立、它的各種錯誤，以及「這個資料集版本能不能拿來訓練」的判斷。

API 與 worker 都會用到這個模組，所以這裡不載入任何訓練用的重量級套件。
"""

import re
import uuid

from sqlalchemy.orm import Session

from app.core.jobs import JobStatus
from app.models import DatasetVersion, TrainingJob
from app.modules.training.spec import TRAINING_VERSION, TrainingSpec
from app.services.job_runner import JobKind, fail_interrupted_jobs

TRAIN_MODEL_TASK = "training.train"
MODEL_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,63}")
QUALITY_FAILED = "fail"
INTERRUPTED_MESSAGE = "執行中斷：worker 在訓練完成前停止，沒有留下任何模型。請重新執行這次訓練"


class TrainingJobError(Exception):
    """可以直接告訴使用者的訓練錯誤（訊息不含內部細節）。"""


class TrainingJobNotFoundError(LookupError):
    pass


class TrainingAlreadyRunningError(RuntimeError):
    """同一個訓練工作正由另一個執行者執行中。"""


TRAINING_JOB = JobKind(
    model=TrainingJob,
    noun="模型訓練",
    user_error=TrainingJobError,
    not_found=TrainingJobNotFoundError,
    already_running=TrainingAlreadyRunningError,
    interrupted_message=INTERRUPTED_MESSAGE,
)


def feature_names_of(version: DatasetVersion) -> tuple[str, ...]:
    """資料集版本的特徵清單（建置時記在統計裡，已排序）。沒有或格式不對時是空的。"""
    features = (version.statistics or {}).get("features")
    names = features.get("names") if isinstance(features, dict) else None
    if not isinstance(names, list) or not all(isinstance(name, str) for name in names):
        return ()
    return tuple(names)


def dataset_problem(version: DatasetVersion) -> str | None:
    """這個資料集版本不能用來訓練的原因；可以用時是 `None`。"""
    if version.status != JobStatus.SUCCEEDED.value:
        return f"資料集版本的狀態是 {version.status}，還沒有可以訓練的內容"
    if version.quality_status == QUALITY_FAILED:
        return "資料集版本沒有通過品質檢查（quality_status = fail），不能用來訓練"
    if not version.content_checksum:
        return "資料集版本沒有內容雜湊，無法確認訓練用的是哪一份內容"
    if not feature_names_of(version):
        return "資料集版本沒有記錄特徵清單，無法決定模型的輸入欄位"
    return None


def create_training_job(
    session: Session,
    *,
    name: str,
    version: DatasetVersion,
    spec: TrainingSpec,
    requested_by: str,
) -> TrainingJob:
    """建立一個待執行的訓練工作。設定在這裡就完整存下來，執行時用的是這一份。"""
    if MODEL_NAME.fullmatch(name) is None:
        raise ValueError(
            "模型名稱只能用英數字、底線、點、連字號（開頭必須是英數字），最多 64 個字元"
        )
    problem = dataset_problem(version)
    if problem:
        raise ValueError(problem)
    job = TrainingJob(
        id=uuid.uuid4(),
        status=JobStatus.PENDING.value,
        dataset_version_id=version.id,
        name=name,
        task=spec.task.value,
        algorithm=spec.algorithm.value,
        spec=spec.to_dict(),
        spec_fingerprint=spec.fingerprint(),
        training_version=TRAINING_VERSION,
        attempts=0,
        requested_by=requested_by,
    )
    session.add(job)
    session.flush()
    return job


def fail_interrupted_training(session: Session) -> list[uuid.UUID]:
    """把「狀態是 running、卻沒有任何執行者」的訓練標成失敗；回傳被標記的工作。"""
    return fail_interrupted_jobs(session, TRAINING_JOB)
