"""帳戶的風險限制。每一項都可以設成 `None` 停用（`max_leverage` 除外）；停用的限制會在結果裡註明。

這些數值是保守的起點，不是經過最佳化的建議值。
"""

import math
from dataclasses import dataclass
from typing import Any

MAX_PCT = 100.0
MAX_EXPOSURE_PCT = 100_000.0
MAX_COOLDOWN_HOURS = 24.0 * 365
MAX_COUNT = 10_000
"""筆數類的限制（持倉數、連續虧損）的上限：再大就等於沒有限制，請改成 null 停用。"""


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise ValueError(message)


def _is_positive(value: float) -> bool:
    return math.isfinite(value) and value > 0


@dataclass(frozen=True, slots=True)
class RiskLimits:
    max_leverage: float = 5.0
    """單筆槓桿的上限。實際還會再受交易所對該商品的上限限制。"""
    max_daily_loss_pct: float | None = 3.0
    """當天（UTC）權益比當天開始時少了這麼多 %，當天就不再開新倉。含未實現損益。"""
    max_drawdown_pct: float | None = 20.0
    """權益從最高點回落這麼多 % 就停止開新倉，而且不會自動恢復。"""
    max_open_positions: int | None = 3
    """同時最多幾個部位；還沒成交的進場單也算。"""
    max_total_exposure_pct: float | None = 300.0
    """所有部位與掛單的名目價值合計，最多是權益的幾 %。"""
    max_consecutive_losses: int | None = 4
    """連續虧損達到這麼多筆，就暫停開新倉 `consecutive_loss_cooldown_hours` 小時。"""
    consecutive_loss_cooldown_hours: float = 24.0
    max_correlated_risk_pct: float | None = 2.0
    """彼此相關的商品，同方向的風險（部位加掛單）合計最多是權益的幾 %。"""
    correlation_groups: tuple[tuple[str, ...], ...] = ()
    """哪些商品彼此相關。**留空代表所有商品視為同一組**——這是保守的假設，不是量測出來的相關性
    （加密貨幣大多同漲同跌）。有列出群組時，沒有被列到的商品只與自己相關。"""

    def __post_init__(self) -> None:
        _require(_is_positive(self.max_leverage), "max_leverage 必須是大於 0 的有限數值")
        for name in ("max_daily_loss_pct", "max_drawdown_pct", "max_correlated_risk_pct"):
            value = getattr(self, name)
            _require(
                value is None or (_is_positive(value) and value <= MAX_PCT),
                f"{name} 必須大於 0 而且不超過 {MAX_PCT:g}（或設成 null 停用）",
            )
        exposure = self.max_total_exposure_pct
        _require(
            exposure is None or (_is_positive(exposure) and exposure <= MAX_EXPOSURE_PCT),
            f"max_total_exposure_pct 必須大於 0 而且不超過 {MAX_EXPOSURE_PCT:g}"
            "（或設成 null 停用）",
        )
        for name in ("max_open_positions", "max_consecutive_losses"):
            value = getattr(self, name)
            _require(
                value is None or 1 <= value <= MAX_COUNT,
                f"{name} 必須介於 1 與 {MAX_COUNT}（或設成 null 停用）",
            )
        cooldown = self.consecutive_loss_cooldown_hours
        _require(
            math.isfinite(cooldown) and 0 <= cooldown <= MAX_COOLDOWN_HOURS,
            f"consecutive_loss_cooldown_hours 必須介於 0 與 {MAX_COOLDOWN_HOURS:g}",
        )
        groups = tuple(tuple(sorted(group)) for group in self.correlation_groups)
        listed = [symbol for group in groups for symbol in group]
        _require(
            all(group for group in groups) and len(listed) == len(set(listed)),
            "correlation_groups：群組不可以是空的，同一個商品也不可以出現在兩個群組",
        )
        object.__setattr__(self, "correlation_groups", tuple(sorted(groups)))

    def correlated_with(self, symbol: str) -> frozenset[str] | None:
        """與 `symbol` 相關的商品；`None` 代表所有商品。"""
        if not self.correlation_groups:
            return None
        for group in self.correlation_groups:
            if symbol in group:
                return frozenset(group)
        return frozenset({symbol})

    def to_dict(self) -> dict[str, Any]:
        return {
            "max_leverage": self.max_leverage,
            "max_daily_loss_pct": self.max_daily_loss_pct,
            "max_drawdown_pct": self.max_drawdown_pct,
            "max_open_positions": self.max_open_positions,
            "max_total_exposure_pct": self.max_total_exposure_pct,
            "max_consecutive_losses": self.max_consecutive_losses,
            "consecutive_loss_cooldown_hours": self.consecutive_loss_cooldown_hours,
            "max_correlated_risk_pct": self.max_correlated_risk_pct,
            "correlation_groups": [list(group) for group in self.correlation_groups],
        }
