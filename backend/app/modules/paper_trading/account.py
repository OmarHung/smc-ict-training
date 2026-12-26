"""模擬交易帳戶在某一刻的樣子：餘額、權益、損益、曝險與風險狀態。

全部由模擬的結果算出來，不另外累計：

- **餘額**（balance）：起始資金加上所有已經發生的收付——每一次成交的手續費、出場的價差、
  資金費率。還持有的部位已經付掉的手續費與資金費率也在裡面。
- **權益**（equity）：餘額加上持倉的未實現損益（以最後一根撮合 K 線的收盤價計算，
  不含之後出場還要付的手續費與滑價）。
- **當日損益**：權益減去「今天（UTC）第一次觀察到的權益」。這與風險引擎判斷單日虧損上限
  用的是同一個基準（`RiskState.day_start_equity`）。
"""

from typing import Any

from app.modules.backtesting.config import BacktestSpec
from app.modules.backtesting.simulator import SessionSimulation
from app.modules.risk_management.engine import Exposure, RiskEngine

PERCENT = 100.0


def _pct(part: float, whole: float) -> float | None:
    return part / whole * PERCENT if whole > 0 else None


def _exposure(simulation: SessionSimulation) -> dict[str, Any]:
    items = simulation.exposures

    def total(read: str, *, is_pending: bool) -> float:
        return sum(getattr(item, read) for item in items if item.is_pending is is_pending)

    notional = sum(item.notional for item in items)
    return {
        "open_notional": total("notional", is_pending=False),
        "pending_notional": total("notional", is_pending=True),
        "open_risk": total("risk_amount", is_pending=False),
        "pending_risk": total("risk_amount", is_pending=True),
        # 所有部位與掛單的名目價值合計占權益的百分比（風險引擎的 max_total_exposure_pct 看的就是它）
        "exposure_pct": _pct(notional, simulation.equity),
        "items": [_exposure_item(item) for item in items],
    }


def _exposure_item(item: Exposure) -> dict[str, Any]:
    return {
        "symbol": item.symbol,
        "direction": item.direction.value,
        "notional": item.notional,
        "risk_amount": item.risk_amount,
        "is_pending": item.is_pending,
    }


def _risk(simulation: SessionSimulation, spec: BacktestSpec) -> dict[str, Any]:
    state, equity = simulation.risk_state, simulation.equity
    block = RiskEngine(spec.risk).account_block(now=simulation.as_of, equity=equity, state=state)
    return {
        "peak_equity": state.peak_equity,
        "drawdown_pct": state.drawdown_pct(equity),
        "daily_loss_pct": state.daily_loss_pct(equity),
        "consecutive_losses": state.consecutive_losses,
        "last_loss_at": state.last_loss_at,
        "halted_at": state.halted_at,
        "daily_loss_locked_on": state.daily_loss_locked_on,
        # 帳戶現在不可以開新倉的原因（最大回撤、單日虧損、連續虧損）；可以開倉時是 None
        "blocked_by": block.name if block else None,
        "blocked_detail": block.detail if block else None,
    }


def account_snapshot(simulation: SessionSimulation, spec: BacktestSpec) -> dict[str, Any]:
    """帳戶在 `simulation.as_of` 的樣子。時間與日期是 datetime / date，由呼叫端決定怎麼序列化。"""
    initial = spec.account.initial_equity
    balance, equity = simulation.balance, simulation.equity
    state = simulation.risk_state
    daily = equity - state.day_start_equity
    return {
        "as_of": simulation.as_of,
        "initial_equity": initial,
        "balance": balance,
        "equity": equity,
        "unrealized_pnl": equity - balance,
        "realized_pnl": balance - initial,
        "total_pnl": equity - initial,
        "total_return_pct": _pct(equity - initial, initial),
        "day": state.day,
        "day_start_equity": state.day_start_equity,
        "daily_pnl": daily,
        "daily_pnl_pct": _pct(daily, state.day_start_equity),
        "used_margin": simulation.used_margin,
        "available_margin": equity - simulation.used_margin,
        "open_positions": len(simulation.open_positions),
        "pending_orders": len(simulation.pending_orders),
        "closed_positions": len(simulation.result.trades),
        "exposure": _exposure(simulation),
        "risk": _risk(simulation, spec),
    }
