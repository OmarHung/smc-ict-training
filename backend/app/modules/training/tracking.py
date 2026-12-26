"""實驗追蹤：把每一次訓練的設定、指標與產出記到 MLflow。

MLflow 是**副本**，不是唯一的紀錄：模型、評估報告與版本資訊都存在本系統的資料庫裡，
沒有設定 MLflow（或它暫時連不上）時，訓練、查詢與啟用模型都照常運作。
所以追蹤失敗不會讓訓練失敗——失敗的原因會記在訓練工作上，讓人知道 MLflow 裡少了這一筆。

MLflow 套件在用到時才載入（載入需要一點時間，API 行程不需要它）。
"""

import logging
import math
import os
import re
import tempfile
import time
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Protocol

logger = logging.getLogger(__name__)

MAX_PARAM_LENGTH = 500
MAX_KEY_LENGTH = 250
BATCH_SIZE = 100
"""一次請求最多送幾個參數 / 指標（MLflow 對單次請求的筆數有上限）。"""
HTTP_TIMEOUT_SECONDS = "10"
HTTP_MAX_RETRIES = "1"
"""MLflow 連不上時最多等多久：預設值會重試好幾分鐘，訓練工作不應該為了副本卡那麼久。"""
RUN_FINISHED = "FINISHED"
RUN_FAILED = "FAILED"
_CREDENTIALS = re.compile(r"(?<=://)[^\s?#]*@")
"""`://` 之後到最後一個 `@` 為止（密碼裡可能有 `/` 或 `@`）。"""
_SECRET_VALUES = re.compile(
    r"(?i)\b((?:[a-z_]*(?:token|secret|password|passwd|api_?key|access_?key))=)[^&\s]+"
)
"""查詢字串或訊息裡 `token=…`、`password=…` 這一類的值。"""


@dataclass(frozen=True, slots=True)
class TrackingRecord:
    """一次訓練要記到追蹤伺服器的內容。"""

    run_name: str
    params: Mapping[str, Any] = field(default_factory=dict)
    metrics: Mapping[str, float] = field(default_factory=dict)
    tags: Mapping[str, str] = field(default_factory=dict)
    documents: Mapping[str, Any] = field(default_factory=dict)
    """檔名 → 可以表示成 JSON 的內容（評估報告、模型解釋）。"""
    files: Mapping[str, bytes] = field(default_factory=dict)
    """檔名 → 檔案內容（模型檔）。"""


@dataclass(frozen=True, slots=True)
class TrackingResult:
    run_id: str | None
    error: str | None = None

    @property
    def is_logged(self) -> bool:
        return self.run_id is not None


class ExperimentTracker(Protocol):
    def log(self, record: TrackingRecord) -> TrackingResult:
        """記錄一次訓練。任何失敗都以 `TrackingResult.error` 回報，不拋出例外。"""
        ...


class NullTracker:
    """沒有設定追蹤伺服器：什麼都不記錄。"""

    def log(self, record: TrackingRecord) -> TrackingResult:
        return TrackingResult(run_id=None)


def redact(text: str) -> str:
    """把網址裡的帳號密碼（`://user:password@`）與 `token=…` 這類的值遮掉，訊息才能寫進日誌。"""
    return _SECRET_VALUES.sub(r"\1***", _CREDENTIALS.sub("***@", text))


def _is_metric(value: Any) -> bool:
    is_number = isinstance(value, int | float) and not isinstance(value, bool)
    return is_number and math.isfinite(value)


def flatten_metrics(tree: Mapping[str, Any], prefix: str = "") -> dict[str, float]:
    """把巢狀的報告攤平成「路徑 → 數值」。只取有限的數值；清單、文字、布林值與空值都略過。"""
    flat: dict[str, float] = {}
    for key, value in tree.items():
        path = f"{prefix}.{key}" if prefix else str(key)
        if isinstance(value, Mapping):
            flat.update(flatten_metrics(value, path))
        elif _is_metric(value) and len(path) <= MAX_KEY_LENGTH:
            flat[path] = float(value)
    return flat


def _batches[T](items: Sequence[T]) -> Iterator[Sequence[T]]:
    for start in range(0, len(items), BATCH_SIZE):
        yield items[start : start + BATCH_SIZE]


class MlflowTracker:
    def __init__(
        self, tracking_uri: str, experiment: str, *, artifact_location: str | None = None
    ) -> None:
        """`artifact_location` 只有直接以資料庫當追蹤後端時才需要；透過追蹤伺服器時由伺服器決定。"""
        self._tracking_uri = tracking_uri
        self._experiment = experiment
        self._artifact_location = artifact_location

    def log(self, record: TrackingRecord) -> TrackingResult:
        try:
            return TrackingResult(run_id=self._log(record))
        except Exception as exc:  # MLflow 與底層連線的錯誤型別很多；追蹤失敗不能讓訓練失敗
            # 例外訊息可能含有追蹤伺服器的網址（連同帳號密碼），遮掉之後才記錄
            logger.warning("MLflow 記錄失敗：%s：%s", type(exc).__name__, redact(str(exc))[:500])
            return TrackingResult(
                run_id=None,
                error=f"MLflow 記錄失敗（{type(exc).__name__}），詳細內容請查看 worker 日誌",
            )

    def _client(self) -> Any:
        os.environ.setdefault("MLFLOW_HTTP_REQUEST_TIMEOUT", HTTP_TIMEOUT_SECONDS)
        os.environ.setdefault("MLFLOW_HTTP_REQUEST_MAX_RETRIES", HTTP_MAX_RETRIES)
        from mlflow.tracking import MlflowClient

        return MlflowClient(tracking_uri=self._tracking_uri)

    def _experiment_id(self, client: Any) -> str:
        found = client.get_experiment_by_name(self._experiment)
        if found is not None:
            return str(found.experiment_id)
        try:
            return str(
                client.create_experiment(
                    self._experiment, artifact_location=self._artifact_location
                )
            )
        except Exception:
            # 另一個 worker 可能剛好同時建立了同名的實驗
            found = client.get_experiment_by_name(self._experiment)
            if found is None:
                raise
            return str(found.experiment_id)

    def _log(self, record: TrackingRecord) -> str:
        client = self._client()
        run = client.create_run(
            self._experiment_id(client), run_name=record.run_name, tags=dict(record.tags)
        )
        run_id = str(run.info.run_id)
        try:
            self._write(client, run_id, record)
        except Exception:
            self._close(client, run_id, RUN_FAILED)
            raise
        client.set_terminated(run_id, RUN_FINISHED)
        return run_id

    @staticmethod
    def _close(client: Any, run_id: str, status: str) -> None:
        try:
            client.set_terminated(run_id, status)
        except Exception:
            logger.warning("無法把 MLflow run %s 標成 %s", run_id, status)

    @staticmethod
    def _write(client: Any, run_id: str, record: TrackingRecord) -> None:
        from mlflow.entities import Metric, Param

        now = int(time.time() * 1000)
        params = [
            Param(str(key)[:MAX_KEY_LENGTH], str(value)[:MAX_PARAM_LENGTH])
            for key, value in record.params.items()
        ]
        metrics = [
            Metric(key, float(value), now, 0)
            for key, value in record.metrics.items()
            if math.isfinite(value)
        ]
        for batch in _batches(params):
            client.log_batch(run_id, params=batch)
        for batch in _batches(metrics):
            client.log_batch(run_id, metrics=batch)
        for name, document in record.documents.items():
            client.log_dict(run_id, document, name)
        with tempfile.TemporaryDirectory() as folder:
            for name, payload in record.files.items():
                path = Path(folder) / Path(name).name
                path.write_bytes(payload)
                client.log_artifact(run_id, str(path))


def build_tracker(tracking_uri: str | None, experiment: str) -> ExperimentTracker:
    """有設定追蹤伺服器就用 MLflow，否則不記錄。"""
    if not tracking_uri or not tracking_uri.strip():
        return NullTracker()
    return MlflowTracker(tracking_uri.strip(), experiment)
