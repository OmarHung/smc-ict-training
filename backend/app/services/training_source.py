"""訓練資料的來源：把一個資料集版本的樣本從資料庫讀出來。

讀的是資料集建置時就定下來的內容：特徵是 Setup 成立當下的值，切分與樣本權重沿用資料集的結果。
這裡不重新切分、不重新計算任何特徵；模型的輸入欄位就是資料集版本記錄的特徵清單。
"""

from collections.abc import Mapping
from dataclasses import dataclass

from sqlalchemy.orm import Session

from app.models import (
    DatasetVersion,
    DetectedSetupRecord,
    FeatureRecord,
    LabelRecord,
    TradingSymbol,
)
from app.modules.training.samples import TrainingSample
from app.repositories.datasets import SetupFilter, sample_columns_stmt
from app.services.training_jobs import dataset_problem, feature_names_of

READ_BATCH_ROWS = 2_000
SETUP_REF = "setup_ref"
# 欄位名稱與 `TrainingSample` 的欄位一一對應（`setup_ref` 除外）
_COLUMNS = (
    DetectedSetupRecord.id.label(SETUP_REF),
    DetectedSetupRecord.setup_id,
    DetectedSetupRecord.definition,
    TradingSymbol.symbol,
    DetectedSetupRecord.direction,
    DetectedSetupRecord.detected_at,
    LabelRecord.split,
    LabelRecord.sample_weight,
    FeatureRecord.values.label("features"),
    LabelRecord.outcome,
    LabelRecord.label_end_time,
    LabelRecord.realized_r_net,
    LabelRecord.mfe_r,
    LabelRecord.mae_r,
    LabelRecord.bars_held,
)


class TrainingSourceError(Exception):
    """資料集版本不能當作訓練資料（訊息可以直接告訴使用者）。"""


@dataclass(frozen=True, slots=True)
class TrainingSource:
    samples: tuple[TrainingSample, ...]
    feature_names: tuple[str, ...]
    setup_refs: Mapping[str, int]
    """`setup_id` → `detected_setups.id`：預測要連回資料庫裡的那一筆 Setup。"""


def load_source(session: Session, version: DatasetVersion, *, max_samples: int) -> TrainingSource:
    """讀出資料集版本的所有樣本（有特徵與標籤的 Setup），依成立時間排序。"""
    problem = dataset_problem(version)
    if problem:
        raise TrainingSourceError(problem)
    if version.sample_count > max_samples:
        raise TrainingSourceError(
            f"資料集版本有 {version.sample_count} 筆樣本，超過訓練的上限 {max_samples} 筆"
        )
    rows = session.execute(
        sample_columns_stmt(version.id, SetupFilter(), _COLUMNS).execution_options(
            yield_per=READ_BATCH_ROWS
        )
    )
    samples: list[TrainingSample] = []
    refs: dict[str, int] = {}
    for row in rows.mappings():
        fields = dict(row)
        refs[fields["setup_id"]] = fields.pop(SETUP_REF)
        samples.append(TrainingSample(**fields))
    return TrainingSource(tuple(samples), feature_names_of(version), refs)
