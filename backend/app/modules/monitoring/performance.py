"""策略的表現有沒有變差。

條件都是事先訂好的，不是看到結果才決定，而且樣本不夠時不下結論：

- 滿 `review_trades` 筆時檢查一次：這幾筆的平均不是正的，就達到約定的停用條件。
  只看前 `review_trades` 筆，之後的交易不會讓結論變來變去。
- 還沒滿之前，至少 `EARLY_TRADES` 筆、而且虧損大到不太像運氣時，先提醒。
- 回撤超過策略自己的上限的一半時提醒；到了上限，風控會停止進場。
"""

from collections.abc import Mapping, Sequence
from math import sqrt
from statistics import fmean, stdev
from typing import Any

from app.modules.monitoring.accounts import ACCOUNT
from app.modules.monitoring.findings import Finding, Severity

EARLY_TRADES = 20
EARLY_T_LIMIT = 2.1
"""平均比 0 低幾個標準誤才算「不太像運氣」（20 筆時約是單尾 2.5%）。"""
DRAWDOWN_WARNING_RATIO = 0.5


def _is_unlikely_luck(results: Sequence[float]) -> bool:
    mean = fmean(results)
    error = stdev(results) / sqrt(len(results))
    return mean < 0 and mean <= -EARLY_T_LIMIT * error


def result_finding(
    account_id: str, name: str, results: Sequence[float], *, review_trades: int
) -> Finding | None:
    """`results`：已出場交易扣除成本後的 R，由舊到新。"""
    count = len(results)
    if count >= review_trades:
        mean = fmean(results[:review_trades])
        if mean > 0:
            return None
        message = (
            f"模擬交易 {name} 的前 {review_trades} 筆平均 {mean:+.3f}R，"
            "達到事先約定的停用條件，建議停止這個策略"
        )
        details: dict[str, Any] = {"trades": review_trades, "mean_r": mean}
        return Finding(
            "review_failed", Severity.CRITICAL, ACCOUNT, account_id, name, message, details
        )
    if count < EARLY_TRADES or not _is_unlikely_luck(results):
        return None
    mean = fmean(results)
    message = (
        f"模擬交易 {name} 目前 {count} 筆平均 {mean:+.3f}R，虧損不太像只是運氣；"
        f"滿 {review_trades} 筆時才做決定"
    )
    return Finding(
        "losing_early",
        Severity.WARNING,
        ACCOUNT,
        account_id,
        name,
        message,
        {"trades": count, "mean_r": mean},
    )


def drawdown_finding(
    account_id: str, name: str, risk: Mapping[str, Any], *, limit_pct: float | None
) -> Finding | None:
    """`risk`：帳戶快照裡的風險狀態；`limit_pct`：策略設定的最大回撤（沒有設定時是 None）。"""
    current = risk.get("drawdown_pct")
    drawdown = float(current) if isinstance(current, int | float) else 0.0
    details = {"drawdown_pct": drawdown, "limit_pct": limit_pct}
    if risk.get("halted_at"):
        message = f"模擬交易 {name} 的回撤到了策略的上限，風控已停止進場"
        return Finding(
            "trading_halted", Severity.CRITICAL, ACCOUNT, account_id, name, message, details
        )
    if limit_pct is None or drawdown < limit_pct * DRAWDOWN_WARNING_RATIO:
        return None
    message = (
        f"模擬交易 {name} 目前回撤 {drawdown:.1f}%，"
        f"已超過上限 {limit_pct:g}% 的一半；到上限就會停止進場"
    )
    return Finding("drawdown_high", Severity.WARNING, ACCOUNT, account_id, name, message, details)
