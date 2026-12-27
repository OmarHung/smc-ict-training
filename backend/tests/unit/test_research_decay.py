"""效果變化的分析：分得出真的變小、碰巧，以及由另一個特徵造成的變小。"""

from dataclasses import replace

import numpy as np
import pytest

from app.modules.research.catalog import FEATURES
from app.modules.research.decay import complete, covariate, time_slope, within_year_slope
from app.modules.research.observations import Observation

BLOCK_DAYS = 7.0


def _items(by_time: float, by_volatility: float, seed: int = 1) -> list[Observation]:
    """六年，波動每年減少；命中率分別受時間與波動（log2）影響。"""
    rng = np.random.default_rng(seed)
    items = []
    for index in range(6000):
        years = 6 * index / 6000
        volatility = 2 - 0.4 * years + rng.normal(0, 0.8)
        chance = np.clip(0.6 + by_time * (years - 3) + by_volatility * (volatility - 0.8), 0, 1)
        values = {**dict.fromkeys(FEATURES), "atr_percent": float(2**volatility)}
        block = int(years * 365.25 // BLOCK_DAYS)
        hit = float(rng.random() < chance)
        items.append(Observation(2020 + int(years), block, hit, 0.5, values))
    return items


def test_a_decline_caused_by_volatility_disappears_once_it_is_considered() -> None:
    items = _items(by_time=0.0, by_volatility=0.1)
    before = time_slope(items, BLOCK_DAYS)
    after = time_slope(items, BLOCK_DAYS, ["atr_percent"])
    inside = within_year_slope([items], "atr_percent")
    assert before and after and inside
    assert before.value == pytest.approx(-0.04, abs=0.015) and before.p_value < 0.001
    assert after.low < 0 < after.high
    assert inside.value == pytest.approx(0.1, abs=0.02) and inside.p_value < 0.001


def test_a_decline_over_time_is_not_blamed_on_volatility() -> None:
    items = _items(by_time=-0.04, by_volatility=0.0)
    after = time_slope(items, BLOCK_DAYS, ["atr_percent"])
    inside = within_year_slope([items], "atr_percent")
    assert after and inside
    assert after.high < 0
    assert inside.low < 0.01 and abs(inside.value) < 0.03


def test_no_change_is_usually_not_significant() -> None:
    slopes = [time_slope(_items(0.0, 0.0, seed), BLOCK_DAYS) for seed in range(12)]
    assert sum(item is not None and item.p_value < 0.05 for item in slopes) <= 2


def test_missing_and_unusable_values() -> None:
    items = _items(0.0, 0.0)[:50]
    missing = replace(items[0], values=dict.fromkeys(FEATURES))
    zero = replace(items[0], values={**items[0].values, "atr_percent": 0.0})
    assert complete([missing, zero, *items], ["atr_percent"]) == items
    assert covariate(replace(items[0], values={"is_weekend": True}), "is_weekend") == 1.0
    with pytest.raises(ValueError, match="session"):
        covariate(replace(items[0], values={"session": "asia"}), "session")
    assert time_slope([], BLOCK_DAYS) is None
    assert within_year_slope([[missing]], "atr_percent") is None
    # 區塊太少，或特徵沒有變化
    assert time_slope(items[:20], BLOCK_DAYS) is None
    same = [replace(item, values={**item.values, "atr_percent": 1.0}) for item in _items(0, 0)]
    assert within_year_slope([same], "atr_percent") is None
