"""Fair Value Gap（FVG）的判定。

連續三根 K 線中，第一根與第三根的影線沒有重疊，中間留下的價格缺口：

- 多方 FVG：第一根的高點 < 第三根的低點 → 區域為 [第一根高點, 第三根低點]。
- 空方 FVG：第一根的低點 > 第三根的高點 → 區域為 [第三根高點, 第一根低點]。

第三根 K 線收盤時才知道缺口成立，所以建立時間是第三根的收盤時間。
"""

from app.modules.smc.config import FvgConfig
from app.modules.smc.types import Bar, Direction

FvgBounds = tuple[Direction, float, float]
"""(方向, 上緣, 下緣)"""


def find_fvg(
    first: Bar, middle: Bar, last: Bar, atr: float | None, config: FvgConfig
) -> FvgBounds | None:
    if first.high < last.low:
        direction, top, bottom = Direction.BULLISH, last.low, first.high
    elif first.low > last.high:
        direction, top, bottom = Direction.BEARISH, first.low, last.high
    else:
        return None

    size = top - bottom
    if config.min_size_atr > 0 and (atr is None or size < config.min_size_atr * atr):
        return None  # ATR 還沒有足夠資料時無法確認大小，不建立
    if config.min_size_pct > 0 and (
        middle.close <= 0 or size / middle.close * 100 < config.min_size_pct
    ):
        return None
    return direction, top, bottom
