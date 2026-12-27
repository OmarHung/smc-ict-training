"""把一次型態當成一筆交易：收盤以市價進場，停損與停利各 1 ATR，到期以市價出場。

每筆獨立計算，不模擬同時持倉與資金上限。1R 是收盤價到停損價的距離。
"""

from collections.abc import Sequence
from dataclasses import dataclass, fields
from enum import IntEnum

import numpy as np
from numpy.typing import NDArray

from app.modules.pattern_net_trade.spec import Costs
from app.modules.smc.types import Bar

FUNDING_SECONDS = 8 * 3600.0
type Floats = NDArray[np.float64]


class Exit(IntEnum):
    TARGET = 0
    STOP = 1
    TIMEOUT = 2


@dataclass(frozen=True, slots=True, eq=False)
class Fills:
    """每列一筆交易；價格都還沒有加上滑價。"""

    side: NDArray[np.int64]
    unit: Floats
    entry: Floats
    exit: Floats
    reason: NDArray[np.int64]
    opened_at: Floats
    closed_at: Floats

    @classmethod
    def join(cls, parts: Sequence["Fills"]) -> "Fills":
        names = [field.name for field in fields(cls)]
        return cls(**{name: np.concatenate([getattr(p, name) for p in parts]) for name in names})


@dataclass(frozen=True, slots=True, eq=False)
class Candles:
    """判斷先後用的較小時間框架 K 線。"""

    opened_at: Floats
    open: Floats
    high: Floats
    low: Floats
    close: Floats
    step_seconds: float

    @classmethod
    def from_bars(cls, bars: Sequence[Bar]) -> "Candles":
        prices = {
            name: np.array([getattr(bar, name) for bar in bars])
            for name in ("open", "high", "low", "close")
        }
        return cls(
            opened_at=np.array([bar.open_time.timestamp() for bar in bars]),
            step_seconds=(bars[0].close_time - bars[0].open_time).total_seconds(),
            **prices,
        )

    def leave(
        self, moment: float, entry: float, side: int, distance: float, seconds: float
    ) -> tuple[Exit, float, float]:
        """`moment` 進場之後怎麼出場：原因、價格、時刻。同一根兩邊都碰到算停損。"""
        first = int(np.searchsorted(self.opened_at, moment))
        last = int(np.searchsorted(self.opened_at, moment + seconds))
        if first >= last:
            raise ValueError("進場之後沒有 K 線，無法計算這筆交易")
        window = slice(first, last)
        up = self.high[window] >= entry + distance
        down = self.low[window] <= entry - distance
        good, bad = (up, down) if side > 0 else (down, up)
        touched = good | bad
        if not touched.any():
            position = last - 1
            reason, price = Exit.TIMEOUT, float(self.close[position])
        else:
            position = first + int(touched.argmax())
            if bad[position - first]:
                reason, price = Exit.STOP, self._stopped(position, entry - side * distance, side)
            else:
                reason, price = Exit.TARGET, entry + side * distance
        return reason, price, float(self.opened_at[position]) + self.step_seconds

    def _stopped(self, position: int, stop: float, side: int) -> float:
        """開盤就已經越過停損時，以比較差的開盤價成交。"""
        opened = float(self.open[position])
        return min(stop, opened) if side > 0 else max(stop, opened)


def gross_r(fills: Fills) -> Floats:
    result: Floats = fills.side * (fills.exit - fills.entry) / fills.unit
    return result


def net_r(fills: Fills, costs: Costs) -> Floats:
    """扣掉手續費、滑價與資金費率之後，每筆賺或賠幾個 R。停利是掛單，其餘都是吃單。"""
    is_maker = fills.reason == Exit.TARGET
    slip = costs.slip_pct / 100
    paid = fills.entry * (1 + fills.side * slip)
    received = np.where(is_maker, fills.exit, fills.exit * (1 - fills.side * slip))
    exit_fee = np.where(is_maker, costs.maker_fee_pct, costs.taker_fee_pct) / 100
    fees = paid * costs.taker_fee_pct / 100 + received * exit_fee
    times = fills.closed_at // FUNDING_SECONDS - fills.opened_at // FUNDING_SECONDS
    funding = fills.side * fills.entry * times * costs.funding_pct / 100
    result: Floats = (fills.side * (received - paid) - fees - funding) / fills.unit
    return result


def with_outcomes(fills: Fills, hit: NDArray[np.float32]) -> Fills:
    """依指定的答案（1 停利、0 停損）改寫出場；給假答案檢查用，真正的結果不會留下。"""
    sign = np.where(hit > 0.5, 1.0, -1.0)
    return Fills(
        side=fills.side,
        unit=fills.unit,
        entry=fills.entry,
        exit=fills.entry + fills.side * sign * fills.unit,
        reason=np.where(hit > 0.5, int(Exit.TARGET), int(Exit.STOP)).astype(np.int64),
        opened_at=fills.opened_at,
        closed_at=fills.opened_at + FUNDING_SECONDS,
    )
