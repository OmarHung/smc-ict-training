"""訓練用的樣本：從資料集的樣本整理出特徵矩陣、目標與權重。

只使用**有成交**的樣本（先到停利、先到停損、持有到期）。沒有成交的 Setup 不是一筆交易，
模型回答的問題是「這張單如果成交，結果會如何」。

切分完全沿用資料集的結果（依時間切成訓練 / 驗證 / 測試，被剔除的樣本不使用），
這裡不重新切分、不洗牌，並且在使用前再檢查一次：前一段的標籤必須在下一段開始之前就已經確定。
"""

import itertools
import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from typing import Any

import numpy as np

SPLIT_ORDER = ("train", "validation", "test")
MIN_TRAIN_SAMPLES = 50
"""訓練集有成交的樣本少於這個數量就不訓練。這只是「程式跑得動」的下限，不代表結果可靠。"""
MIN_EVALUATION_SAMPLES = 20
"""驗證集與測試集各自的下限。"""


class OutcomeClass(StrEnum):
    TP = "tp"
    SL = "sl"
    TIMEOUT = "timeout"


CLASSES: tuple[OutcomeClass, ...] = (OutcomeClass.TP, OutcomeClass.SL, OutcomeClass.TIMEOUT)
"""機率輸出的欄位順序。"""
CLASS_OF_OUTCOME: dict[str, OutcomeClass] = {
    "tp_first": OutcomeClass.TP,
    "sl_first": OutcomeClass.SL,
    "time_expired": OutcomeClass.TIMEOUT,
}
REGRESSION_TARGETS: tuple[str, ...] = ("realized_r_net", "mfe_r", "mae_r", "bars_held")
PRIMARY_TARGET = "realized_r_net"
"""Expected R 模型的結論看的目標：扣除成本之後的 R。"""
LABEL_COLUMNS = frozenset(
    {
        "outcome",
        "is_win",
        "entry_time",
        "exit_time",
        "exit_price",
        "realized_r",
        "realized_r_net",
        "mfe_r",
        "mae_r",
        "bars_to_entry",
        "bars_held",
        "seconds_to_exit",
        "time_to_tp",
        "time_to_sl",
        "resolution",
        "split",
        "purge_reason",
        "sample_weight",
    }
)
"""標籤紀錄的欄位：都是計畫成立之後才知道的結果，絕對不可以出現在特徵清單裡。

資料集的特徵清單是「所有特徵紀錄的鍵」的聯集，所以答案欄位一旦混進特徵紀錄就會自動出現在清單裡；
這份名單是訓練端自己的防線，不依賴建置流程沒有出錯。
"""
LABEL_PREFIX = "label_"
NAME_LIMIT = 64
NAMES_SHOWN = 10


class TrainingDataError(ValueError):
    """資料集不能用來訓練（樣本太少、切分有問題、內容不合理）。"""


@dataclass(frozen=True, slots=True)
class TrainingSample:
    """資料集裡的一筆樣本。`features` 是成立當下已知的；其餘標籤欄位都是之後才發生的結果。"""

    setup_id: str
    definition: str
    symbol: str
    direction: str
    detected_at: datetime
    split: str | None
    sample_weight: float | None
    features: Mapping[str, float | None]
    outcome: str
    label_end_time: datetime | None = None
    realized_r_net: float | None = None
    mfe_r: float | None = None
    mae_r: float | None = None
    bars_held: int | None = None

    @property
    def is_traded(self) -> bool:
        return self.outcome in CLASS_OF_OUTCOME


@dataclass(frozen=True, slots=True, eq=False)
class SplitData:
    """一段切分裡有成交的樣本，依成立時間排序。"""

    samples: tuple[TrainingSample, ...]
    features: np.ndarray
    """形狀 (樣本數, 特徵數)；沒有值的地方是 NaN。"""
    weights: np.ndarray

    def __len__(self) -> int:
        return len(self.samples)

    @property
    def classes(self) -> np.ndarray:
        """每筆樣本的結果類別在 `CLASSES` 裡的位置。"""
        index = {name: position for position, name in enumerate(CLASSES)}
        return np.array(
            [index[CLASS_OF_OUTCOME[sample.outcome]] for sample in self.samples], dtype=np.int64
        )

    def target(self, name: str) -> np.ndarray:
        if name not in REGRESSION_TARGETS:
            raise ValueError(f"沒有名為 {name} 的迴歸目標")
        values = [getattr(sample, name) for sample in self.samples]
        missing = sum(value is None for value in values)
        if missing:
            raise TrainingDataError(f"有 {missing} 筆成交的樣本沒有 {name}")
        return np.array(values, dtype=np.float64)


@dataclass(frozen=True, slots=True, eq=False)
class TrainingData:
    feature_names: tuple[str, ...]
    train: SplitData
    validation: SplitData
    test: SplitData

    def split(self, name: str) -> SplitData:
        return {"train": self.train, "validation": self.validation, "test": self.test}[name]


def _feature_row(sample: TrainingSample, names: Sequence[str]) -> list[float]:
    row: list[float] = []
    for name in names:
        value: Any = sample.features.get(name)
        if value is None:
            row.append(math.nan)
            continue
        is_number = isinstance(value, int | float) and not isinstance(value, bool)
        if not is_number or not math.isfinite(value):
            raise TrainingDataError(
                f"樣本 {sample.setup_id} 的特徵 {name[:64]} 不是有限的數值（也不是空值）"
            )
        row.append(float(value))
    return row


def _weights(samples: Sequence[TrainingSample]) -> np.ndarray:
    weights: list[float] = []
    for sample in samples:
        weight = sample.sample_weight
        if weight is None or not math.isfinite(weight) or weight <= 0:
            raise TrainingDataError(f"樣本 {sample.setup_id} 有成交但沒有有效的樣本權重")
        weights.append(float(weight))
    return np.array(weights, dtype=np.float64)


def _split_data(samples: Sequence[TrainingSample], names: Sequence[str]) -> SplitData:
    ordered = tuple(sorted(samples, key=lambda item: (item.detected_at, item.setup_id)))
    rows = [_feature_row(sample, names) for sample in ordered]
    features = np.array(rows, dtype=np.float64).reshape(len(ordered), len(names))
    return SplitData(ordered, features, _weights(ordered))


def _check_sizes(parts: Mapping[str, SplitData]) -> None:
    if len(parts["train"]) < MIN_TRAIN_SAMPLES:
        raise TrainingDataError(
            f"訓練集只有 {len(parts['train'])} 筆有成交的樣本，至少需要 {MIN_TRAIN_SAMPLES} 筆"
        )
    for name in ("validation", "test"):
        if len(parts[name]) < MIN_EVALUATION_SAMPLES:
            raise TrainingDataError(
                f"{name} 只有 {len(parts[name])} 筆有成交的樣本，"
                f"至少需要 {MIN_EVALUATION_SAMPLES} 筆"
            )


def _check_label_times(parts: Mapping[str, SplitData]) -> None:
    """有成交的樣本一定要知道結果是什麼時候確定的，否則沒辦法確認它沒有跨到下一段。"""
    for name in SPLIT_ORDER:
        for sample in parts[name].samples:
            if sample.label_end_time is None:
                raise TrainingDataError(
                    f"樣本 {sample.setup_id} 有成交卻沒有標籤確定的時間（label_end_time），"
                    "無法確認切分之間沒有重疊。這個資料集不能用來訓練"
                )


def _check_feature_names(names: Sequence[str]) -> None:
    """特徵清單裡不可以有標籤欄位：那些是成立之後才知道的結果。"""
    if not names:
        raise TrainingDataError("資料集沒有任何特徵")
    if len(set(names)) != len(names):
        raise TrainingDataError("特徵名稱有重複")
    answers = sorted(
        name for name in names if name in LABEL_COLUMNS or name.startswith(LABEL_PREFIX)
    )
    if answers:
        shown = "、".join(name[:NAME_LIMIT] for name in answers[:NAMES_SHOWN])
        more = f"（還有 {len(answers) - NAMES_SHOWN} 個）" if len(answers) > NAMES_SHOWN else ""
        raise TrainingDataError(
            f"特徵清單裡有標籤欄位：{shown}{more}。標籤是成立之後才知道的結果，"
            "不可以當成模型的輸入。這個資料集不能用來訓練"
        )


def _check_time_order(parts: Mapping[str, SplitData]) -> None:
    """前一段的每一筆標籤，都必須在下一段的第一筆樣本成立之前就已經確定。"""
    for earlier, later in itertools.pairwise(SPLIT_ORDER):
        first_later = parts[later].samples[0].detected_at
        for sample in parts[earlier].samples:
            # `_check_label_times` 已經確認每一筆都有 `label_end_time`
            known_at = sample.label_end_time or sample.detected_at
            if sample.detected_at >= first_later or known_at > first_later:
                raise TrainingDataError(
                    f"切分有時間上的重疊：{earlier} 的樣本 {sample.setup_id} 的結果"
                    f"在 {later} 開始之後才確定。這個資料集不能用來訓練"
                )


def prepare(samples: Sequence[TrainingSample], feature_names: Sequence[str]) -> TrainingData:
    """把資料集的樣本整理成訓練用的矩陣；資料不足或切分有問題時丟出 `TrainingDataError`。"""
    names = tuple(feature_names)
    _check_feature_names(names)
    grouped: dict[str, list[TrainingSample]] = {name: [] for name in SPLIT_ORDER}
    for sample in samples:
        if sample.is_traded and sample.split in grouped:
            grouped[sample.split].append(sample)
    parts = {name: _split_data(grouped[name], names) for name in SPLIT_ORDER}
    _check_sizes(parts)
    _check_label_times(parts)
    _check_time_order(parts)
    return TrainingData(names, parts["train"], parts["validation"], parts["test"])
