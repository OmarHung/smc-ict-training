"""帳戶層級的風險狀態：權益的最高點、當天開始時的權益、連續虧損、是否已經停機。

狀態不可變；每一次觀察到新的權益、每一筆交易結束，都產生一個新的狀態。
「一天」以 UTC 計算，與 K 線、資金費率的結算時間一致。
"""

from dataclasses import dataclass, replace
from datetime import date, datetime

from app.core.timeframes import ensure_utc


@dataclass(frozen=True, slots=True)
class RiskState:
    peak_equity: float
    """到目前為止看到的最高權益。"""
    day: date
    day_start_equity: float
    """`day` 這一天第一次觀察到的權益。"""
    consecutive_losses: int = 0
    last_loss_at: datetime | None = None
    halted_at: datetime | None = None
    """最大回撤觸發的時間。一旦設定就不會清除。"""
    daily_loss_locked_on: date | None = None
    """單日虧損碰到上限的那一天（UTC）。那一天之內不再開新倉，即使之後權益回升；換日就不再有效。"""

    @classmethod
    def start(cls, now: datetime, equity: float) -> "RiskState":
        moment = ensure_utc(now)
        return cls(peak_equity=equity, day=moment.date(), day_start_equity=equity)

    def drawdown_pct(self, equity: float) -> float:
        """權益比最高點少了幾 %（還在最高點時是 0）。"""
        if self.peak_equity <= 0:
            return 0.0
        return max(0.0, (self.peak_equity - equity) / self.peak_equity * 100.0)

    def daily_loss_pct(self, equity: float) -> float:
        """權益比今天開始時少了幾 %（今天是賺的時候是 0）。"""
        if self.day_start_equity <= 0:
            return 0.0
        return max(0.0, (self.day_start_equity - equity) / self.day_start_equity * 100.0)

    def observe(
        self,
        now: datetime,
        equity: float,
        *,
        max_drawdown_pct: float | None = None,
        max_daily_loss_pct: float | None = None,
    ) -> "RiskState":
        """看到 `now` 這一刻的權益：換日、更新最高點，並記下回撤與單日虧損是否碰到了上限。

        兩個上限碰到之後都會留在狀態裡（回撤：永久；單日虧損：到這一天結束），
        不會因為之後權益回升就當作沒發生過。
        """
        moment = ensure_utc(now)
        state = self
        if moment.date() != state.day:
            state = replace(state, day=moment.date(), day_start_equity=equity)
        if equity > state.peak_equity:
            state = replace(state, peak_equity=equity)
        is_breached = (
            max_drawdown_pct is not None and state.drawdown_pct(equity) >= max_drawdown_pct
        )
        if is_breached and state.halted_at is None:
            state = replace(state, halted_at=moment)
        if max_daily_loss_pct is not None and state.daily_loss_pct(equity) >= max_daily_loss_pct:
            state = replace(state, daily_loss_locked_on=state.day)
        return state

    def record_trade(self, now: datetime, net_pnl: float) -> "RiskState":
        """一筆交易完全出場。虧損累計連敗；獲利把連敗歸零；剛好打平不改變。"""
        if net_pnl < 0:
            return replace(
                self,
                consecutive_losses=self.consecutive_losses + 1,
                last_loss_at=ensure_utc(now),
            )
        if net_pnl > 0:
            return replace(self, consecutive_losses=0, last_loss_at=None)
        return self
