"""策略研究測試用的觀察與登記內容。"""

from collections.abc import Callable
from typing import Any

import numpy as np

from app.modules.research.catalog import FEATURES
from app.modules.research.observations import Observation

HitRate = Callable[[dict[str, Any]], float]
WEAK = [{"feature": "body_atr", "op": "gte", "value": 2.0}]
BASE = {
    "name": "strong-body",
    "hypothesis": "實體越大代表力道越強，之後比較會延續",
    "pattern": "bos_displacement",
    "timeframe": "4H",
    "variants": [WEAK, []],
}


def synthetic(hit_rate: HitRate, count: int = 1500, seed: int = 1) -> list[Observation]:
    """每筆的命中機率由 `hit_rate(特徵)` 決定，隨機對照一律是 50%。"""
    rng = np.random.default_rng(seed)
    items = []
    for index in range(count):
        values: dict[str, Any] = dict.fromkeys(FEATURES)
        values["body_atr"] = float(rng.uniform(0, 4))
        values["after_sweep"] = bool(rng.random() < 0.5)
        hit = float(rng.random() < hit_rate(values))
        items.append(Observation(2020 + index * 6 // count, index // 15, hit, 0.5, values))
    return items


def strong_bodies_work(values: dict[str, Any]) -> float:
    return 0.72 if values["body_atr"] >= 2 else 0.5


def coin(values: dict[str, Any]) -> float:
    return 0.5
