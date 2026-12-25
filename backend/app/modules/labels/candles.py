"""方向正規化：把多單與空單變成同一個問題。

價格全部乘上方向（多單 +1、空單 −1）。正規化之後不論方向，數值越大對這筆交易越有利：
停損 < 進場價 < 停利；K 線的 `worst` 是最不利的價格（多單的最低價、空單的最高價），
`best` 是最有利的價格。判定規則因此只需要寫一份，兩個方向共用。
"""

import math
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from itertools import pairwise

from app.core.trading import TradeDirection
from app.modules.labels.types import LabelConfig, TradePlan
from app.modules.smc.types import Bar

_SIGN = {direction: float(direction.sign) for direction in TradeDirection}


@dataclass(frozen=True, slots=True)
class Candle:
    """正規化之後的一根 K 線（標籤時間框架或小週期都用這個型別）。"""

    open_time: datetime
    close_time: datetime
    open: float
    best: float
    worst: float
    close: float


@dataclass(frozen=True, slots=True)
class Levels:
    """正規化之後的進場價、停損、停利，以及「K 線有沒有到這些價位」的判斷。"""

    sign: float
    entry: float
    stop: float
    target: float
    fills_on_touch: bool

    @classmethod
    def of(cls, plan: TradePlan, config: LabelConfig) -> "Levels":
        sign = _SIGN[plan.direction]
        return cls(
            sign=sign,
            entry=sign * plan.entry_price,
            stop=sign * plan.stop_loss,
            target=sign * plan.take_profit,
            fills_on_touch=config.fill_rule == "touch",
        )

    @property
    def risk(self) -> float:
        """初始風險（1R）：進場價到停損的距離。"""
        return self.entry - self.stop

    def view(self, bar: Bar) -> Candle:
        if self.sign > 0:
            return Candle(bar.open_time, bar.close_time, bar.open, bar.high, bar.low, bar.close)
        return Candle(bar.open_time, bar.close_time, -bar.open, -bar.low, -bar.high, -bar.close)

    def fills(self, candle: Candle) -> bool:
        if self.fills_on_touch:
            return candle.worst <= self.entry
        return candle.worst < self.entry

    def stops(self, candle: Candle) -> bool:
        """停損是觸價單：碰到就出場，不受 `fill_rule` 影響。"""
        return candle.worst <= self.stop

    def at_target(self, price: float) -> bool:
        """正規化的價格 `price` 算不算到了停利。

        停利與進場一樣是掛在交易所的限價單，所以用同一條 `fill_rule`：碰到就算，或要越過才算。
        """
        if self.fills_on_touch:
            return price >= self.target
        return price > self.target

    def reaches_target(self, candle: Candle) -> bool:
        return self.at_target(candle.best)

    def target_is_ahead_of(self, price: float) -> bool:
        """實際價格 `price` 還沒到停利（停利還在它的前方）。"""
        return not self.at_target(self.sign * price)

    def r(self, price: float) -> float:
        """正規化的價格相對於進場價是幾 R（正數 = 有利）。"""
        return (price - self.entry) / self.risk

    def actual(self, price: float) -> float:
        """把正規化的價格還原成實際價格。"""
        return self.sign * price


def plan_problem(plan: TradePlan) -> str | None:
    """計畫不合理的原因；合理時回傳 None。"""
    sign = _SIGN.get(plan.direction)
    if sign is None:
        return f"方向必須是 long 或 short（收到 {plan.direction!r}）"
    prices = (plan.entry_price, plan.stop_loss, plan.take_profit, plan.reference_price)
    if not all(math.isfinite(price) and price > 0 for price in prices):
        return "進場價、停損、停利與成立當下的價格都必須是有限的正數"
    if plan.max_entry_bars < 1 or plan.max_holding_bars < 1:
        return "max_entry_bars 與 max_holding_bars 都必須 >= 1"
    if not sign * plan.stop_loss < sign * plan.entry_price < sign * plan.take_profit:
        if sign > 0:
            return "多單必須是 停損 < 進場價 < 停利"
        return "空單必須是 停利 < 進場價 < 停損"
    return None


def require_ordered(bars: Sequence[Bar], name: str) -> None:
    """K 線必須依時間遞增而且互不重疊；否則無法確定哪些 K 線在計畫成立之後。"""
    for earlier, later in pairwise(bars):
        if later.open_time <= earlier.open_time or later.open_time < earlier.close_time:
            raise ValueError(
                f"{name} 必須依時間遞增且不可重疊：開盤於 {later.open_time.isoformat()} 的 K 線"
                f"排在開盤於 {earlier.open_time.isoformat()} 的 K 線之後"
            )
