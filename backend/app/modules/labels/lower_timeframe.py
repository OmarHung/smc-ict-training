"""小週期 K 線：只用來判斷「同一根標籤 K 線裡面誰先發生」。

要拿來用，必須同時符合兩個條件，否則視為沒有小週期資料（判定退回保守假設）：

1. **完整涵蓋**：只取落在那根 K 線時間範圍內的小 K 線（`open_time >= parent.open_time` 且
   `close_time <= parent.close_time`），而且它們要從那根 K 線的開盤一路相連到收盤，中間不可以有缺。
2. **與那根 K 線一致**：小 K 線合起來「有沒有到進場價 / 停損 / 停利」必須與那根 K 線本身相同。
   標籤時間框架的 K 線才是判定的依據；小週期資料如果說法不同（例如來源不同、資料有錯），
   不可以拿它來推翻，更不可以因此把停損改判成停利。
"""

import bisect
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from itertools import pairwise

from app.modules.labels.candles import Candle, Levels
from app.modules.smc.types import Bar

NO_LOWER_DATA = "沒有小週期資料"
LOWER_DATA_INCOMPLETE = "小週期資料沒有完整涵蓋這根 K 線"
LOWER_DATA_INCONSISTENT = "小週期資料與這根 K 線的價格不一致"


def _open_time(bar: Bar) -> datetime:
    return bar.open_time


def _covers(children: Sequence[Bar], parent: Bar) -> bool:
    if not children:
        return False
    if children[0].open_time != parent.open_time or children[-1].close_time != parent.close_time:
        return False
    return all(later.open_time == earlier.close_time for earlier, later in pairwise(children))


def _agrees(levels: Levels, children: Sequence[Candle], parent: Candle) -> bool:
    combined = Candle(
        open_time=parent.open_time,
        close_time=parent.close_time,
        open=children[0].open,
        best=max(child.best for child in children),
        worst=min(child.worst for child in children),
        close=children[-1].close,
    )
    return (
        levels.fills(combined) == levels.fills(parent)
        and levels.stops(combined) == levels.stops(parent)
        and levels.reaches_target(combined) == levels.reaches_target(parent)
    )


@dataclass(frozen=True, slots=True)
class LowerTimeframe:
    """一整段依時間排序的小週期 K 線（可以沒有）。"""

    bars: Sequence[Bar] | None
    levels: Levels

    def inside(self, parent: Bar) -> tuple[tuple[Candle, ...] | None, str]:
        """`parent` 底下可以採用的小 K 線（已正規化）；不能用時回傳 None 與原因。"""
        if self.bars is None:
            return None, NO_LOWER_DATA
        start = bisect.bisect_left(self.bars, parent.open_time, key=_open_time)
        end = bisect.bisect_left(self.bars, parent.close_time, key=_open_time)
        children = self.bars[start:end]
        if not _covers(children, parent):
            return None, LOWER_DATA_INCOMPLETE
        candles = tuple(self.levels.view(child) for child in children)
        if not _agrees(self.levels, candles, self.levels.view(parent)):
            return None, LOWER_DATA_INCONSISTENT
        return candles, ""
