"""在測試的 K 線上建資料集、訓練模型（回測與模擬交易的模型測試共用）。

市場資料是固定種子的隨機走勢，模型在上面學不到東西；這些工具只用來檢查機制。
"""

from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.jobs import JobStatus
from app.models import DatasetVersion, ModelRecord
from app.modules.datasets.recipe import SplitSettings
from app.modules.training.spec_io import spec_from_dict
from app.services.dataset_build import build_dataset, create_dataset_version
from app.services.training_jobs import create_training_job
from app.services.training_run import train_model
from tests.fixtures.backtest_db import MAX_BARS
from tests.fixtures.dataset_db import make_recipe

CLASSIFIER = {"task": "classification", "algorithm": "logistic_regression"}
REGRESSOR = {"task": "regression", "algorithm": "random_forest", "params": {"n_estimators": 20}}
# 預設的 15% 驗證集在這份資料上只有 19 筆有成交的樣本，不夠訓練
SPLIT = SplitSettings(train=0.6, validation=0.2, test=0.2, embargo_hours=6.0)
MAX_SAMPLES = 100_000


def build_market_dataset(
    session: Session, symbols: tuple[str, ...], name: str = "backtest-set", **changes: Any
) -> DatasetVersion:
    """在已經寫進資料庫的 K 線上建好資料集（定義與規則設定和回測的預設相同）。

    `changes` 可以改掉配方的欄位（例如比較晚的 `start`）。
    """
    version = create_dataset_version(
        session,
        name=name,
        description=None,
        recipe=make_recipe(symbols, split=SPLIT, **changes),
        requested_by="tester",
    )
    session.commit()
    built = build_dataset(session, version.id, max_bars=MAX_BARS)
    assert built.status == JobStatus.SUCCEEDED.value, built.error_message
    return built


def train(
    session: Session, version: DatasetVersion, spec: dict[str, Any], name: str
) -> ModelRecord:
    job = create_training_job(
        session, name=name, version=version, spec=spec_from_dict(spec), requested_by="tester"
    )
    session.commit()
    finished = train_model(session, job.id, max_samples=MAX_SAMPLES)
    assert finished.status == JobStatus.SUCCEEDED.value, finished.error_message
    model = session.scalar(select(ModelRecord).where(ModelRecord.training_job_id == job.id))
    assert model is not None
    return model
