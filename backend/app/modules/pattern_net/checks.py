"""用假答案檢查方法本身：不看真正的結果，就能知道流程會不會誤判、抓不抓得到真的規律。"""

from dataclasses import replace
from enum import StrEnum

import numpy as np

from app.modules.pattern_net.dataset import CHANNELS, Dataset

PLANTED_BARS = slice(-6, -2)
PLANTED_SHIFT = 0.10


class FakeLabels(StrEnum):
    COIN = "coin"
    """丟硬幣：和 K 線完全無關，應該得到「沒有證據」。"""
    PLANTED = "planted"
    """型態之前第 3～6 根順著預測方向走的話，命中率 60%，否則 40%：應該抓得到。"""


def with_fake_labels(data: Dataset, kind: FakeLabels, seed: int) -> Dataset:
    """把所有答案換掉；真正的答案不會留在回傳的資料裡。"""
    rng = np.random.default_rng(seed)
    chance = np.full(len(data.time), 0.5)
    if kind is FakeLabels.PLANTED:
        moved = data.windows[:, CHANNELS.index("change"), PLANTED_BARS].sum(axis=1)
        chance = chance + PLANTED_SHIFT * np.sign(moved)
    up = (rng.random(len(chance)) < chance).astype(np.float32)
    down = 1 - up
    hit = np.where(data.event_side > 0, up[data.event_row], down[data.event_row])
    expected = np.full(len(hit), 0.5, dtype=np.float32)
    return replace(data, up=up, down=down, event_hit=hit, event_expected=expected)
