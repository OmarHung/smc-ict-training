"""風險引擎：每一筆新單在送出之前都要通過的帳戶風險限制。

這是獨立的一層：不管訊號來自規則還是模型、模型給的機率多高，沒有通過這裡的檢查就不能下單。
引擎本身沒有狀態，也不做任何預測；同樣的輸入一定得到同樣的結果。

每一項限制都會被檢查並列在結果裡（包含通過的與停用的），方便事後追查「為什麼沒有下單」。
沒通過的檢查分兩種：

- `order`：這一筆單本身不能接受（例如槓桿超過上限）。
- `account`：帳戶目前的狀態不允許再開新倉（例如今天已經虧到上限）；單本身沒有問題。

其中三項（最大回撤、單日虧損、連續虧損）是**帳戶層級的停止**：一旦成立，不只新的單不能送，
已經掛著、還沒成交的進場單也不可以再成交（`account_block`）——否則限制觸發之後還是會開出新倉。
"""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Literal

from app.core.timeframes import ensure_utc
from app.core.trading import TradeDirection
from app.modules.risk_management.limits import RiskLimits
from app.modules.risk_management.state import RiskState

Scope = Literal["order", "account"]
DISABLED = "未啟用這項限制"


@dataclass(frozen=True, slots=True)
class Exposure:
    """帳戶已經承擔的一份風險：一個持有中的部位，或一張還沒成交的進場單。"""

    symbol: str
    direction: TradeDirection
    notional: float
    risk_amount: float
    """在停損出場預計虧掉的金額。"""
    is_pending: bool = False


@dataclass(frozen=True, slots=True)
class OrderProposal:
    symbol: str
    direction: TradeDirection
    notional: float
    risk_amount: float
    leverage: float


@dataclass(frozen=True, slots=True)
class RiskCheck:
    name: str
    passed: bool
    detail: str
    scope: Scope


@dataclass(frozen=True, slots=True)
class RiskVerdict:
    checks: tuple[RiskCheck, ...]

    @property
    def approved(self) -> bool:
        return all(check.passed for check in self.checks)

    @property
    def first_failure(self) -> RiskCheck | None:
        """沒通過的第一項；這一筆單本身的問題排在帳戶狀態之前。"""
        failures = [check for check in self.checks if not check.passed]
        failures.sort(key=lambda check: check.scope != "order")
        return failures[0] if failures else None


def _account(name: str, passed: bool, detail: str) -> RiskCheck:
    return RiskCheck(name, passed, detail, "account")


class RiskEngine:
    def __init__(self, limits: RiskLimits) -> None:
        self.limits = limits

    def evaluate(
        self,
        proposal: OrderProposal,
        *,
        now: datetime,
        equity: float,
        state: RiskState,
        exposures: Sequence[Exposure],
        exchange_max_leverage: float,
    ) -> RiskVerdict:
        """`exposures` 是帳戶目前所有的部位與還沒成交的進場單，不含這一筆新單。"""
        moment = ensure_utc(now)
        return RiskVerdict(
            (
                *self._account_stops(state, equity, moment),
                self._open_positions(exposures),
                self._symbol(proposal, exposures),
                self._total_exposure(proposal, exposures, equity),
                self._leverage(proposal, exchange_max_leverage),
                self._correlated_risk(proposal, exposures, equity),
            )
        )

    def account_block(self, *, now: datetime, equity: float, state: RiskState) -> RiskCheck | None:
        """帳戶現在是否不可以再開任何新倉：回傳沒有通過的那一項，可以開倉時是 None。

        只看與個別的單無關的三項（最大回撤、單日虧損、連續虧損）。成立時，呼叫端必須把還沒成交的
        進場單一併取消。
        """
        stops = self._account_stops(state, equity, ensure_utc(now))
        return next((check for check in stops if not check.passed), None)

    def _account_stops(
        self, state: RiskState, equity: float, now: datetime
    ) -> tuple[RiskCheck, RiskCheck, RiskCheck]:
        return (
            self._drawdown(state, equity),
            self._daily_loss(state, equity, now),
            self._consecutive_losses(state, now),
        )

    def _drawdown(self, state: RiskState, equity: float) -> RiskCheck:
        limit = self.limits.max_drawdown_pct
        if limit is None:
            return _account("max_drawdown", True, DISABLED)
        if state.halted_at is not None:
            detail = f"回撤在 {state.halted_at.isoformat()} 達到 {limit:g}% 的上限，已停止開新倉"
            return _account("max_drawdown", False, detail)
        drawdown = state.drawdown_pct(equity)
        detail = f"目前回撤 {drawdown:.2f}%（上限 {limit:g}%）"
        return _account("max_drawdown", drawdown < limit, detail)

    def _daily_loss(self, state: RiskState, equity: float, now: datetime) -> RiskCheck:
        limit = self.limits.max_daily_loss_pct
        if limit is None:
            return _account("max_daily_loss", True, DISABLED)
        if state.daily_loss_locked_on == now.date():
            detail = f"今天（UTC）的虧損已經碰過 {limit:g}% 的上限，今天不再開新倉"
            return _account("max_daily_loss", False, detail)
        loss = state.daily_loss_pct(equity)
        detail = f"今天（UTC）虧損 {loss:.2f}%（上限 {limit:g}%）"
        return _account("max_daily_loss", loss < limit, detail)

    def _consecutive_losses(self, state: RiskState, now: datetime) -> RiskCheck:
        limit = self.limits.max_consecutive_losses
        if limit is None:
            return _account("consecutive_losses", True, DISABLED)
        streak = state.consecutive_losses
        if streak < limit or state.last_loss_at is None:
            detail = f"連續虧損 {streak} 筆（上限 {limit} 筆）"
            return _account("consecutive_losses", True, detail)
        resume = state.last_loss_at + timedelta(hours=self.limits.consecutive_loss_cooldown_hours)
        if now >= resume:
            detail = f"連續虧損 {streak} 筆，冷卻期已在 {resume.isoformat()} 結束"
            return _account("consecutive_losses", True, detail)
        detail = f"連續虧損 {streak} 筆，暫停開新倉到 {resume.isoformat()}"
        return _account("consecutive_losses", False, detail)

    def _open_positions(self, exposures: Sequence[Exposure]) -> RiskCheck:
        limit = self.limits.max_open_positions
        if limit is None:
            return _account("max_open_positions", True, DISABLED)
        detail = f"已有 {len(exposures)} 個部位或掛單（上限 {limit} 個）"
        return _account("max_open_positions", len(exposures) < limit, detail)

    @staticmethod
    def _symbol(proposal: OrderProposal, exposures: Sequence[Exposure]) -> RiskCheck:
        """單向持倉：同一個商品同時只有一個部位或一張進場單。"""
        is_busy = any(item.symbol == proposal.symbol for item in exposures)
        detail = (
            f"{proposal.symbol} 已經有部位或掛單" if is_busy else f"{proposal.symbol} 目前沒有部位"
        )
        return _account("symbol_exposure", not is_busy, detail)

    def _total_exposure(
        self, proposal: OrderProposal, exposures: Sequence[Exposure], equity: float
    ) -> RiskCheck:
        limit = self.limits.max_total_exposure_pct
        if limit is None:
            return _account("max_total_exposure", True, DISABLED)
        total = sum(item.notional for item in exposures) + proposal.notional
        share = total / equity * 100.0 if equity > 0 else float("inf")
        detail = f"加上這一筆，名目價值合計是權益的 {share:.1f}%（上限 {limit:g}%）"
        return _account("max_total_exposure", share <= limit, detail)

    def _leverage(self, proposal: OrderProposal, exchange_max_leverage: float) -> RiskCheck:
        limit = min(self.limits.max_leverage, exchange_max_leverage)
        detail = f"槓桿 {proposal.leverage:g} 倍（上限 {limit:g} 倍）"
        return RiskCheck("max_leverage", proposal.leverage <= limit, detail, "order")

    def _correlated_risk(
        self, proposal: OrderProposal, exposures: Sequence[Exposure], equity: float
    ) -> RiskCheck:
        limit = self.limits.max_correlated_risk_pct
        if limit is None:
            return _account("correlated_risk", True, DISABLED)
        group = self.limits.correlated_with(proposal.symbol)
        held = sum(
            item.risk_amount
            for item in exposures
            if item.direction is proposal.direction and (group is None or item.symbol in group)
        )
        share = (held + proposal.risk_amount) / equity * 100.0 if equity > 0 else float("inf")
        detail = f"相關商品同方向的風險合計是權益的 {share:.2f}%（上限 {limit:g}%）"
        return _account("correlated_risk", share <= limit, detail)
