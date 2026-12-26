"""回測績效與報表測試共用的手寫結果：直接指定每一筆交易的損益與時間，預期值可以用手算。"""

from dataclasses import replace
from datetime import timedelta
from typing import Any

from app.core.trading import TradeDirection
from app.modules.backtesting.simulator import SimulationResult
from app.modules.backtesting.types import EquityPoint, ExitReason, Trade
from tests.fixtures.backtests import FILL, TAKE_PROFIT, at, only_trade, run
from tests.fixtures.bars import BAR_START

START = BAR_START
INITIAL = 10_000.0
TEMPLATE = only_trade(run([FILL, TAKE_PROFIT]))
"""一筆真的由撮合產生的交易；`make_trade` 改掉它的損益與時間。"""


def make_trade(
    net: float,
    *,
    hours: float = 1.0,
    lasts: float = 1.0,
    gross: float | None = None,
    fees: float = 0.0,
    slippage: float = 0.0,
    funding: float = 0.0,
    direction: TradeDirection = TradeDirection.LONG,
    reason: ExitReason = ExitReason.TAKE_PROFIT,
    risk: float = 100.0,
    sequence: int = 1,
    **overrides: Any,
) -> Trade:
    """淨損益 `net`、初始風險 `risk` 的交易，在第 `hours` 小時進場、`lasts` 小時之後出場。

    Setup 在進場前 15 分鐘成立。`overrides` 可以改掉交易的任何其他欄位（商品、時段…）。
    """
    before_costs = net + fees + slippage + funding if gross is None else gross
    settings: dict[str, Any] = {
        "sequence": sequence,
        "setup_id": f"setup-{hours}-{sequence}",
        "direction": direction,
        "detected_at": at(hours - 0.25),
        "entry_time": at(hours),
        "exit_time": at(hours + lasts),
        "initial_risk": risk,
        "gross_pnl": before_costs,
        "fees": fees,
        "slippage_cost": slippage,
        "funding": funding,
        "net_pnl": net,
        "r_gross": before_costs / risk,
        "r_net": net / risk,
        "exit_reason": reason,
        **overrides,
    }
    return replace(TEMPLATE, **settings)


def curve(*values: float, every: timedelta = timedelta(days=1)) -> list[EquityPoint]:
    """每隔 `every` 一個點的權益曲線（第一個點在起點之後一個間隔）。"""
    return [
        EquityPoint(START + every * (index + 1), value, value) for index, value in enumerate(values)
    ]


def result_of(
    trades: list[Trade], equity: list[EquityPoint] | None = None, **changes: object
) -> SimulationResult:
    """由手寫的交易與權益曲線組成的回測結果。沒有給權益曲線時，餘額是起始資金加上淨損益。"""
    points = equity or []
    balance = points[-1].equity if points else INITIAL + sum(trade.net_pnl for trade in trades)
    settings: dict[str, object] = {
        "trades": tuple(trades),
        "equity": tuple(points),
        "signals": len(trades),
        "decisions": {"buy": len(trades)},
        "orders": {"filled": len(trades)},
        "funding_settlements": 0,
        "funding_paid": 0.0,
        "exits_over_participation": 0,
        "stop_moves": 0,
        "stop_moves_retraced": 0,
        "halted_at": None,
        "depleted_at": None,
        "final_balance": balance,
        **changes,
    }
    return SimulationResult(**settings)  # type: ignore[arg-type]
