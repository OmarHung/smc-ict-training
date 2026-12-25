"""把資料集的樣本整理成一張表並輸出成檔案（CSV / Parquet）。

欄位分成三組，用名稱的前綴區分，避免把結果誤當成特徵：

- 沒有前綴：樣本的識別與環境（Setup、商品、成立時間、交易計畫、時段、市場狀態、切分、權重）。
- `feature_`：成立當下的特徵。某個 Setup 定義沒有的條件特徵是空值（不適用），不是 0。
- `label_`：成立之後的結果（未來資訊），只能當作訓練目標。

欄位是固定的：特徵欄位由呼叫端給定（資料集版本的完整特徵清單），不隨這次匯出剛好有哪些
樣本而變——依切分或時間分批匯出的檔案可以直接接在一起。

資料庫只讀需要的欄位（不建立 ORM 物件），一批一批轉成表格；JSON 的解析與組表都是純 CPU
的工作，呼叫端放在執行緒裡做。內容全部來自已經建好的樣本，不補值、不內插。
"""

import io
import json
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

import polars as pl
from sqlalchemy import ColumnElement, Text, cast

from app.models import DetectedSetupRecord, FeatureRecord, LabelRecord, TradingSymbol
from app.schemas.dataset import ExportFormat

FEATURE_PREFIX = "feature_"
LABEL_PREFIX = "label_"
SESSION_SEPARATOR = ";"
SESSIONS_COLUMN = "sessions"
CSV_TIME_FORMAT = "%Y-%m-%dT%H:%M:%SZ"
MEDIA_TYPES = {
    ExportFormat.CSV: "text/csv; charset=utf-8",
    ExportFormat.PARQUET: "application/vnd.apache.parquet",
}
_TIME = pl.Datetime("us", "UTC")


@dataclass(frozen=True, slots=True)
class _Column:
    """匯出的一欄：從資料庫的哪裡讀、在檔案裡是什麼型別。"""

    source: ColumnElement[Any]
    kind: Any


_SETUP, _LABEL = DetectedSetupRecord, LabelRecord
_BASE: dict[str, _Column] = {
    "setup_id": _Column(_SETUP.setup_id, pl.String),
    "symbol": _Column(TradingSymbol.symbol, pl.String),
    "timeframe": _Column(_SETUP.timeframe, pl.String),
    "definition": _Column(_SETUP.definition, pl.String),
    "model": _Column(_SETUP.model, pl.String),
    "direction": _Column(_SETUP.direction, pl.String),
    "detected_at": _Column(_SETUP.detected_at, _TIME),
    "entry_price": _Column(_SETUP.entry_price, pl.Float64),
    "stop_loss": _Column(_SETUP.stop_loss, pl.Float64),
    "take_profit": _Column(_SETUP.take_profit, pl.Float64),
    "reference_price": _Column(_SETUP.reference_price, pl.Float64),
    "risk_reward": _Column(_SETUP.risk_reward, pl.Float64),
    "htf_bias": _Column(_SETUP.htf_bias, pl.String),
    # JSON 以文字讀出，在執行緒裡才解析（不在事件迴圈上做）
    SESSIONS_COLUMN: _Column(cast(_SETUP.sessions, Text), pl.String),
    "trend_regime": _Column(_SETUP.trend_regime, pl.String),
    "volatility_regime": _Column(_SETUP.volatility_regime, pl.String),
    "split": _Column(_LABEL.split, pl.String),
    "sample_weight": _Column(_LABEL.sample_weight, pl.Float64),
}
_LABELS: dict[str, _Column] = {
    "outcome": _Column(_LABEL.outcome, pl.String),
    "is_win": _Column(_LABEL.is_win, pl.Boolean),
    "entry_time": _Column(_LABEL.entry_time, _TIME),
    "exit_time": _Column(_LABEL.exit_time, _TIME),
    "exit_price": _Column(_LABEL.exit_price, pl.Float64),
    "realized_r": _Column(_LABEL.realized_r, pl.Float64),
    "realized_r_net": _Column(_LABEL.realized_r_net, pl.Float64),
    "mfe_r": _Column(_LABEL.mfe_r, pl.Float64),
    "mae_r": _Column(_LABEL.mae_r, pl.Float64),
    "bars_to_entry": _Column(_LABEL.bars_to_entry, pl.Int64),
    "bars_held": _Column(_LABEL.bars_held, pl.Int64),
    "end_time": _Column(_LABEL.label_end_time, _TIME),
    "resolution": _Column(_LABEL.resolution, pl.String),
}

BASE_COLUMNS: tuple[str, ...] = tuple(_BASE)
"""沒有前綴的欄位，依檔案裡的順序。"""
LABEL_COLUMNS: tuple[str, ...] = tuple(_LABELS)
"""標籤欄位（檔案裡會加上 `label_` 前綴），依檔案裡的順序。"""
EXPORT_SELECT: tuple[ColumnElement[Any], ...] = (
    *(column.source for column in _BASE.values()),
    *(column.source for column in _LABELS.values()),
    cast(FeatureRecord.values, Text),
)
"""查詢要讀的欄位：基本欄位、標籤欄位，最後是特徵的 JSON 文字。`batch_table` 依這個順序讀。"""

ExportRow = Sequence[Any]


def _schema(feature_names: Sequence[str]) -> dict[str, Any]:
    return {
        **{name: column.kind for name, column in _BASE.items()},
        **{f"{FEATURE_PREFIX}{name}": pl.Float64 for name in feature_names},
        **{f"{LABEL_PREFIX}{name}": column.kind for name, column in _LABELS.items()},
    }


def batch_table(rows: Sequence[ExportRow], feature_names: Sequence[str]) -> pl.DataFrame:
    """一批查詢結果（欄位順序見 `EXPORT_SELECT`）→ 一筆樣本一列的表格。

    特徵欄位就是 `feature_names`，樣本沒有的特徵是空值。
    """
    fixed = [*BASE_COLUMNS, *(f"{LABEL_PREFIX}{name}" for name in LABEL_COLUMNS)]
    schema = _schema(feature_names)
    columns: dict[str, list[Any]] = {name: [] for name in schema}
    for row in rows:
        *values, stored_features = row
        for name, value in zip(fixed, values, strict=True):
            columns[name].append(value)
        features = json.loads(stored_features)
        for name in feature_names:
            columns[f"{FEATURE_PREFIX}{name}"].append(features.get(name))
    columns[SESSIONS_COLUMN] = [
        SESSION_SEPARATOR.join(json.loads(sessions)) for sessions in columns[SESSIONS_COLUMN]
    ]
    return pl.DataFrame(columns, schema=schema)


def render(
    frames: Sequence[pl.DataFrame], feature_names: Sequence[str], file_format: ExportFormat
) -> bytes:
    """把各批表格依序接成一個檔案；沒有任何樣本時仍然是欄位完整的空檔案。"""
    frame = pl.concat(frames) if frames else batch_table([], feature_names)
    buffer = io.BytesIO()
    if file_format is ExportFormat.PARQUET:
        frame.write_parquet(buffer)
    else:
        frame.write_csv(buffer, datetime_format=CSV_TIME_FORMAT)
    return buffer.getvalue()
