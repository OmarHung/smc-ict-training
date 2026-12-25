"""資料集裡的一筆樣本，以及它的標準表示。

資料庫的內容、匯出的檔案、內容雜湊都由同一份標準表示產生，三者不會各說各話。
內容雜湊涵蓋每一筆的 Setup、成立時的時段與市場狀態、特徵、標籤、切分去向與權重：
同一份配方加上同一批市場資料，雜湊就會相同；任何一個值不同，雜湊就不同。
"""

import hashlib
import json
import math
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from app.modules.datasets.builder import Sample
from app.modules.datasets.splits import SampleSpan, SplitRole
from app.modules.labels.types import LabelResult
from app.modules.setups.types import DetectedSetup, SetupStatus


@dataclass(frozen=True, slots=True)
class DatasetSample:
    """收進資料集的一個 Setup。只有 `valid` 的 Setup 有特徵與標籤。"""

    symbol: str
    sample: Sample
    role: SplitRole | None = None
    """切分的去向。None：沒有參加切分（不是有效的 Setup，或結果還不知道）。"""
    purge_reason: str | None = None
    weight: float | None = None
    """樣本權重（平均唯一性，0 到 1）。只有成交過的樣本才有。"""

    @property
    def setup(self) -> DetectedSetup:
        return self.sample.setup

    @property
    def label(self) -> LabelResult | None:
        return self.sample.label

    @property
    def is_valid(self) -> bool:
        return self.setup.status is SetupStatus.VALID

    @property
    def is_traded(self) -> bool:
        """有成交、而且結果已經知道（停利、停損或持有到期）。"""
        return self.label is not None and self.label.is_win is not None

    @property
    def span(self) -> SampleSpan | None:
        """樣本佔據的時間：從成立到標籤結果變成已知。結果還不知道時為 None。"""
        if self.label is None or self.label.label_end_time is None:
            return None
        return SampleSpan(self.setup.setup_id, self.setup.detected_at, self.label.label_end_time)


def _time(moment: datetime | None) -> str | None:
    return moment.isoformat() if moment is not None else None


def label_record(label: LabelResult) -> dict[str, Any]:
    return {
        "outcome": label.outcome.value,
        "is_win": label.is_win,
        "entry_time": _time(label.entry_time),
        "exit_time": _time(label.exit_time),
        "exit_price": label.exit_price,
        "realized_r": label.realized_r,
        "realized_r_net": label.realized_r_net,
        "mfe_r": label.mfe_r,
        "mae_r": label.mae_r,
        "bars_to_entry": label.bars_to_entry,
        "bars_held": label.bars_held,
        "seconds_to_exit": label.seconds_to_exit,
        "label_end_time": _time(label.label_end_time),
        "resolution": label.resolution.value,
        "notes": list(label.notes),
    }


def sample_record(item: DatasetSample) -> dict[str, Any]:
    """一筆樣本的標準表示（可以直接序列化成 JSON）。"""
    sample = item.sample
    return {
        "setup": item.setup.to_dict(),
        "sessions": list(sample.sessions),
        "regime": sample.regime.to_dict(),
        "features": dict(sample.features) if sample.features is not None else None,
        "label": label_record(sample.label) if sample.label is not None else None,
        "split": item.role.value if item.role is not None else None,
        "purge_reason": item.purge_reason,
        "sample_weight": item.weight,
    }


def require_finite_features(samples: Iterable[DatasetSample]) -> None:
    """特徵只能是有限的數值或 None（當下還不知道）。NaN 與無限大代表計算有錯，不可以存進資料集。"""
    for item in samples:
        for name, value in (item.sample.features or {}).items():
            if value is not None and not math.isfinite(value):
                raise ValueError(
                    f"樣本 {item.setup.setup_id} 的特徵 {name} 不是有限的數值（{value!r}）"
                )


def content_checksum(samples: Iterable[DatasetSample]) -> str:
    """所有樣本內容的 SHA-256。樣本的順序也算在內（組裝時已經依時間排序）。"""
    digest = hashlib.sha256()
    for item in samples:
        line = json.dumps(
            sample_record(item),
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=False,
            allow_nan=False,
        )
        digest.update(line.encode())
        digest.update(b"\n")
    return digest.hexdigest()
