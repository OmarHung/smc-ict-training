"""可以畫圖的權益曲線：把逐根的權益壓成有限個點，谷底不會不見。

這個模組不載入任何數值運算的套件：回測的 worker 與模擬交易的 API 都會用到。
"""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta

from app.modules.backtesting.types import EquityPoint

MAX_CURVE_POINTS = 2_000
"""畫圖用的權益曲線最多幾個點。最大回撤是用完整的曲線算的，不受這個限制影響。"""
CURVE_BUCKETS = tuple(timedelta(minutes=minutes) for minutes in (5, 15, 60, 240, 1_440))
PERCENT = 100.0
_INSTANT = timedelta(microseconds=1)


@dataclass(frozen=True, slots=True)
class CurvePoint:
    time: datetime
    balance: float
    equity: float
    """這一段最後的權益。"""
    equity_low: float
    """這一段之內最低的權益。"""
    drawdown_pct: float
    """這一段之內最深的回撤（相對於當時為止的最高權益）。"""


def _bucket_size(span: timedelta) -> timedelta:
    for size in CURVE_BUCKETS:
        if span / size <= MAX_CURVE_POINTS:
            return size
    return timedelta(days=-(-span.days // MAX_CURVE_POINTS) or 1)


def equity_curve(
    equity: Sequence[EquityPoint], initial_equity: float, start: datetime
) -> list[CurvePoint]:
    """把逐根的權益壓成最多 `MAX_CURVE_POINTS` 個點，第一個點是起始資金。

    每一段保留最後的權益、最低的權益與最深的回撤，所以壓縮之後谷底不會不見。
    """
    curve = [CurvePoint(start, initial_equity, initial_equity, initial_equity, 0.0)]
    if not equity:
        return curve
    size = _bucket_size(equity[-1].time - start)
    peak, current = initial_equity, -1
    for point in equity:
        peak = max(peak, point.equity)
        loss = (peak - point.equity) / peak * PERCENT if peak > 0 else 0.0
        bucket = (point.time - _INSTANT - start) // size
        if bucket == current:
            last = curve[-1]
            curve[-1] = CurvePoint(
                point.time,
                point.balance,
                point.equity,
                min(last.equity_low, point.equity),
                max(last.drawdown_pct, loss),
            )
        else:
            curve.append(CurvePoint(point.time, point.balance, point.equity, point.equity, loss))
            current = bucket
    return curve
