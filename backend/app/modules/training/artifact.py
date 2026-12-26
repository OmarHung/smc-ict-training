"""模型檔：把訓練好的模型存成位元組，之後再原樣載入。

格式是 joblib（底層是 pickle）。**載入 pickle 會執行檔案裡的程式碼**，所以：

- 模型檔只由本系統的訓練 worker 產生，只存在本系統的資料庫；不接受上傳，也不從別的來源載入。
- 載入前先核對 SHA-256。檢查碼與模型檔存在同一個資料庫，它防的是傳輸或儲存造成的損壞、
  以及拿錯檔案，**不是**用來抵擋能改寫資料庫的人。
- 訓練時的套件版本會一起記錄。pickle 不保證跨版本可用，版本不同就拒絕載入，要重新訓練。
"""

import hashlib
import io
import platform
from collections.abc import Mapping
from importlib import metadata
from typing import Any

MAX_ARTIFACT_BYTES = 64 * 1024 * 1024
COMPRESSION_LEVEL = 3
PYTHON = "python"
LIBRARIES = ("numpy", "scikit-learn", "xgboost", "lightgbm", "joblib", "shap")
"""版本會被記錄的套件。"""
LOAD_SENSITIVE = (PYTHON, "numpy", "scikit-learn", "xgboost", "lightgbm", "joblib")
"""版本不同就不能載入模型檔的項目（shap 只用在解釋，不影響載入）。"""


class ArtifactError(RuntimeError):
    """模型檔無法產生或不可以載入。"""


def library_versions() -> dict[str, str]:
    """目前環境的 Python 與相關套件版本。沒有安裝的套件不會列出。"""
    versions = {PYTHON: platform.python_version()}
    for name in LIBRARIES:
        try:
            versions[name] = metadata.version(name)
        except metadata.PackageNotFoundError:
            continue
    return versions


def checksum(payload: bytes) -> str:
    return hashlib.sha256(payload).hexdigest()


def serialize(model: Any) -> bytes:
    import joblib

    buffer = io.BytesIO()
    joblib.dump(model, buffer, compress=COMPRESSION_LEVEL)
    payload = buffer.getvalue()
    if len(payload) > MAX_ARTIFACT_BYTES:
        raise ArtifactError(
            f"模型檔有 {len(payload):,} 位元組，超過上限 {MAX_ARTIFACT_BYTES:,}；"
            "請減少樹的數量或深度"
        )
    return payload


def version_problems(recorded: Mapping[str, str]) -> list[str]:
    """訓練時與目前環境的版本差異；沒有差異時是空的。"""
    current = library_versions()
    problems = []
    for name in LOAD_SENSITIVE:
        if name not in recorded:
            continue
        now = current.get(name, "沒有安裝")
        if recorded[name] != now:
            problems.append(f"{name}（訓練時 {str(recorded[name])[:32]}，目前 {now}）")
    return problems


def deserialize(payload: bytes, expected_checksum: str, recorded: Mapping[str, str]) -> Any:
    """核對檢查碼與套件版本之後才載入；任何一項不符就拒絕。"""
    if checksum(payload) != expected_checksum:
        raise ArtifactError("模型檔的內容與紀錄的檢查碼不符，拒絕載入")
    if PYTHON not in recorded:
        raise ArtifactError("模型沒有記錄訓練時的套件版本，拒絕載入")
    problems = version_problems(recorded)
    if problems:
        raise ArtifactError(
            f"套件版本與訓練時不同：{'、'.join(problems)}。模型檔不保證跨版本可用，請重新訓練"
        )
    import joblib

    # 來源與完整性的檢查在上面；這個檔案是本系統自己產生的（見模組說明）
    return joblib.load(io.BytesIO(payload))
