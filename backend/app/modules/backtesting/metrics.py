"""回測的績效指標：從逐筆交易與權益曲線算出報酬、風險與成本。

原則：

- **淨值一律已扣除所有交易成本**（手續費、滑價與點差、資金費率）。輸出裡的 `costs_included`
  固定是 True；沒有扣成本的數字只當作對照，欄位名稱一律帶 `gross` 或 `before_costs`。
- **算不出來或沒有意義的指標給 None 加上原因，不給一個看起來正常的數字**：交易太少、回測太短、
  沒有虧損的交易（Profit Factor 無限大）、權益沒有波動（Sharpe 的分母是 0）。
- 交易筆數少的時候，平均值的不確定性很大：平均 R 附上區塊拔靴法的信賴區間，
  勝率附上 Wilson 區間，筆數不到 `MIN_TRADES_FOR_STATISTICS` 另外標示。
- Sharpe / Sortino / Calmar 用每日（UTC）權益的報酬計算，一年以 365 天年化（加密貨幣全年交易），
  無風險利率當作 0。權益是逐根撮合 K 線以收盤價計算的（含未實現損益）。
"""

import math
from collections.abc import Sequence
from datetime import datetime, timedelta
from statistics import median
from typing import Any

import numpy as np

from app.core.bootstrap import bootstrap_mean
from app.core.trading import TradeDirection
from app.modules.backtesting.config import MIN_TRADES_FOR_STATISTICS
from app.modules.backtesting.simulator import SimulationResult
from app.modules.backtesting.types import EquityPoint, Trade

MIN_TRADES_FOR_INTERVAL = 2
MIN_DAYS_FOR_RATIOS = 30
"""回測不到這麼多天，年化的比率（Sharpe、Sortino、Calmar）不計算。"""
DAYS_PER_YEAR = 365
WILSON_Z = 1.959963984540054
"""95% 信賴區間對應的常態分位數。"""
PERCENT = 100.0
_INSTANT = timedelta(microseconds=1)

REASON_NO_TRADES = "沒有交易"
REASON_NO_CLOSED_TRADES = "沒有已經出場的交易"
"""可能還持有部位時（模擬交易）用這個說法：帳戶不是沒有交易，是還沒有交易出場。"""
REASON_NO_LOSSES = "沒有虧損的交易，比值沒有定義"
REASON_NO_WINS = "沒有獲利的交易"
REASON_TOO_SHORT = f"回測不到 {MIN_DAYS_FOR_RATIOS} 天，年化的比率沒有意義"
REASON_FLAT = "每日權益沒有波動，比值沒有定義"
REASON_NO_DOWNSIDE = "沒有任何一天是虧損的，比值沒有定義"
REASON_NO_DRAWDOWN = "沒有回撤，比值沒有定義"
REASON_WIPED_OUT = "帳戶權益曾經歸零或變成負數，報酬率沒有定義"

NO_TRADES_NOTE = "這次回測沒有任何交易：所有績效指標都沒有意義。"
NO_CLOSED_TRADES_NOTE = (
    "這次回測沒有任何已經出場的交易：以交易計算的績效指標（勝率、獲利因子、平均 R 等）都沒有意義。"
)
"""可能還持有部位時（模擬交易）用這個說法：權益可能已經在變動，不能說「沒有任何交易」。"""


def _ratio(numerator: float, denominator: float) -> float | None:
    return numerator / denominator if denominator else None


def _mean(values: Sequence[float]) -> float | None:
    return sum(values) / len(values) if values else None


def wilson_interval(successes: int, total: int) -> dict[str, float] | None:
    """比例的 Wilson 信賴區間（95%）。樣本少的時候比「比例 ± 標準誤」可靠。"""
    if total == 0:
        return None
    rate, z2 = successes / total, WILSON_Z**2
    centre = (rate + z2 / (2 * total)) / (1 + z2 / total)
    margin = (
        WILSON_Z * math.sqrt(rate * (1 - rate) / total + z2 / (4 * total**2)) / (1 + z2 / total)
    )
    return {"low": max(0.0, centre - margin), "high": min(1.0, centre + margin)}


def trade_statistics(trades: Sequence[Trade]) -> dict[str, Any]:
    """一組交易的統計。所有金額與 R 都是扣掉成本之後的，除非欄位名稱帶 `gross`。"""
    count = len(trades)
    wins = [trade for trade in trades if trade.net_pnl > 0]
    losses = [trade for trade in trades if trade.net_pnl < 0]
    won, lost = sum(t.net_pnl for t in wins), sum(t.net_pnl for t in losses)
    return {
        "trades": count,
        "wins": len(wins),
        "losses": len(losses),
        "breakeven": count - len(wins) - len(losses),
        "win_rate": _ratio(len(wins), count),
        "win_rate_interval": wilson_interval(len(wins), count),
        "net_profit": sum(trade.net_pnl for trade in trades),
        "gross_profit_before_costs": sum(trade.gross_pnl for trade in trades),
        "fees": sum(trade.fees for trade in trades),
        "slippage": sum(trade.slippage_cost for trade in trades),
        "funding": sum(trade.funding for trade in trades),
        "profit_factor": _ratio(won, -lost),
        "expectancy": _mean([trade.net_pnl for trade in trades]),
        "average_r": _mean([trade.r_net for trade in trades]),
        "average_r_before_costs": _mean([trade.r_gross for trade in trades]),
        "total_r": sum(trade.r_net for trade in trades),
        "average_win_r": _mean([trade.r_net for trade in wins]),
        "average_loss_r": _mean([trade.r_net for trade in losses]),
        "average_holding_seconds": _mean([trade.holding_seconds for trade in trades]),
        "is_small_sample": count < MIN_TRADES_FOR_STATISTICS,
    }


def average_r_interval(trades: Sequence[Trade]) -> dict[str, Any] | None:
    """平均淨 R 的信賴區間（依出場時間排序的區塊拔靴法）；不到 2 筆時沒有區間。"""
    if len(trades) < MIN_TRADES_FOR_INTERVAL:
        return None
    ordered = sorted(trades, key=lambda trade: (trade.exit_time, trade.sequence))
    return bootstrap_mean(np.array([trade.r_net for trade in ordered], dtype=np.float64))


def streaks(trades: Sequence[Trade]) -> dict[str, int]:
    """依出場的先後，最長連續獲利與連續虧損的筆數。損益剛好是 0 的交易會中斷兩邊。"""
    best = {"wins": 0, "losses": 0}
    run_wins = run_losses = 0
    for trade in trades:
        run_wins = run_wins + 1 if trade.net_pnl > 0 else 0
        run_losses = run_losses + 1 if trade.net_pnl < 0 else 0
        best = {"wins": max(best["wins"], run_wins), "losses": max(best["losses"], run_losses)}
    return {"max_consecutive_wins": best["wins"], "max_consecutive_losses": best["losses"]}


def drawdown(
    equity: Sequence[EquityPoint], initial_equity: float, start: datetime
) -> dict[str, Any]:
    """最大回撤：權益從先前的高點跌掉的最大比例，以及它發生與回復的時間。

    `max_drawdown_recovered_at`：谷底之後權益第一次回到那個高點的時間；
    到回測結束都沒有回到就是 None。
    """
    peak, peak_time = initial_equity, start
    deepest, amount, deepest_peak = 0.0, 0.0, initial_equity
    from_time: datetime | None = None
    trough_time: datetime | None = None
    recovered_at: datetime | None = None
    for point in equity:
        if point.equity >= peak:
            peak, peak_time = point.equity, point.time
        if trough_time is not None and recovered_at is None and point.equity >= deepest_peak:
            recovered_at = point.time
        loss = (peak - point.equity) / peak * PERCENT if peak > 0 else 0.0
        if loss > deepest:
            deepest, amount, deepest_peak = loss, peak - point.equity, peak
            from_time, trough_time, recovered_at = peak_time, point.time, None
    return {
        "max_drawdown_pct": deepest,
        "max_drawdown_amount": amount,
        "max_drawdown_peak_time": from_time,
        "max_drawdown_trough_time": trough_time,
        "max_drawdown_recovered_at": recovered_at,
    }


def _period_closes(
    equity: Sequence[EquityPoint], initial_equity: float, key: Any
) -> list[tuple[Any, float, float]]:
    """把權益曲線依 `key`（日或月）分段：每一段的（鍵, 期初權益, 期末權益）。

    在午夜整點收盤的 K 線屬於前一天（它的價格是前一天最後的價格）。
    """
    periods: list[tuple[Any, float, float]] = []
    previous = initial_equity
    for point in equity:
        bucket = key(point.time - _INSTANT)
        if periods and periods[-1][0] == bucket:
            periods[-1] = (bucket, periods[-1][1], point.equity)
        else:
            periods.append((bucket, previous, point.equity))
        previous = point.equity
    return periods


def daily_returns(equity: Sequence[EquityPoint], initial_equity: float) -> list[float] | None:
    """每一個有資料的 UTC 日的報酬率；權益曾經 <= 0 時回傳 None（報酬率沒有定義）。"""
    days = _period_closes(equity, initial_equity, lambda moment: moment.date())
    if any(opening <= 0 or closing <= 0 for _, opening, closing in days):
        return None
    return [closing / opening - 1.0 for _, opening, closing in days]


def _unavailable(reason: str) -> dict[str, Any]:
    return {"value": None, "reason": reason}


def _available(value: float) -> dict[str, Any]:
    return {"value": value, "reason": None}


def risk_ratios(
    equity: Sequence[EquityPoint],
    *,
    initial_equity: float,
    final_equity: float,
    max_drawdown_pct: float,
    days: float,
) -> dict[str, dict[str, Any]]:
    """Sharpe、Sortino、Calmar。每一項是 `{value, reason}`：算不出來時 value 是 None。"""
    names = ("sharpe", "sortino", "calmar")
    returns = daily_returns(equity, initial_equity)
    if returns is None or final_equity <= 0:
        return {name: _unavailable(REASON_WIPED_OUT) for name in names}
    if days < MIN_DAYS_FOR_RATIOS or len(returns) < MIN_DAYS_FOR_RATIOS:
        return {name: _unavailable(REASON_TOO_SHORT) for name in names}
    values = np.array(returns, dtype=np.float64)
    mean, deviation = float(values.mean()), float(values.std(ddof=1))
    annual = math.sqrt(DAYS_PER_YEAR)
    downside = math.sqrt(float(np.mean(np.minimum(values, 0.0) ** 2)))
    growth = (final_equity / initial_equity) ** (DAYS_PER_YEAR / days) - 1.0
    return {
        "sharpe": (
            _available(mean / deviation * annual) if deviation > 0 else _unavailable(REASON_FLAT)
        ),
        "sortino": (
            _available(mean / downside * annual)
            if downside > 0
            else _unavailable(REASON_NO_DOWNSIDE)
        ),
        "calmar": (
            _available(growth / (max_drawdown_pct / PERCENT))
            if max_drawdown_pct > 0
            else _unavailable(REASON_NO_DRAWDOWN)
        ),
    }


def monthly_returns(
    equity: Sequence[EquityPoint], trades: Sequence[Trade], initial_equity: float
) -> list[dict[str, Any]]:
    """每一個 UTC 月份的報酬率（以權益計算，含未實現損益）與當月出場的交易筆數。"""

    def month_of(moment: datetime) -> str:
        return f"{moment.year:04d}-{moment.month:02d}"

    closed: dict[str, int] = {}
    for trade in trades:
        month = month_of(trade.exit_time - _INSTANT)
        closed[month] = closed.get(month, 0) + 1
    return [
        {
            "month": month,
            "start_equity": opening,
            "end_equity": closing,
            "net_profit": closing - opening,
            "return_pct": (closing / opening - 1.0) * PERCENT if opening > 0 else None,
            "trades": closed.get(month, 0),
        }
        for month, opening, closing in _period_closes(equity, initial_equity, month_of)
    ]


def cost_contribution(trades: Sequence[Trade], initial_equity: float) -> dict[str, Any]:
    """成本吃掉了多少：金額、占起始資金的 %、平均每筆幾 R、占未扣成本獲利的 %。"""
    fees = sum(trade.fees for trade in trades)
    slippage = sum(trade.slippage_cost for trade in trades)
    funding = sum(trade.funding for trade in trades)
    total = fees + slippage + funding
    gross = sum(trade.gross_pnl for trade in trades)
    cost_r = [(trade.gross_pnl - trade.net_pnl) / trade.initial_risk for trade in trades]
    return {
        "fees": fees,
        "slippage": slippage,
        "funding": funding,
        "total": total,
        "fees_return_pct": fees / initial_equity * PERCENT,
        "slippage_return_pct": slippage / initial_equity * PERCENT,
        "funding_return_pct": funding / initial_equity * PERCENT,
        "total_return_pct": total / initial_equity * PERCENT,
        "average_cost_r": _mean(cost_r),
        "share_of_gross_profit_pct": total / gross * PERCENT if gross > 0 else None,
    }


def _reasons(statistics: dict[str, Any], no_trades: str) -> dict[str, str]:
    """是 None 的比值為什麼算不出來。`no_trades`：一筆交易都沒有時的說法。"""
    if statistics["trades"] == 0:
        return {"win_rate": no_trades, "profit_factor": no_trades}
    reasons: dict[str, str] = {}
    if statistics["profit_factor"] is None:
        reasons["profit_factor"] = REASON_NO_LOSSES
    if statistics["average_win_r"] is None:
        reasons["average_win_r"] = REASON_NO_WINS
    return reasons


def _warnings(result: SimulationResult, forced: int, no_trades: str) -> list[str]:
    count = len(result.trades)
    notes: list[str] = []
    if count == 0:
        notes.append(no_trades)
    elif count < MIN_TRADES_FOR_STATISTICS:
        notes.append(
            f"只有 {count} 筆交易（不到 {MIN_TRADES_FOR_STATISTICS} 筆）：勝率、平均 R 等統計量的"
            "不確定性很大，不能當作策略有效或無效的證據。"
        )
    if forced:
        notes.append(f"有 {forced} 筆交易是回測結束時強制平倉的，不是策略自己的出場。")
    if result.halted_at is not None:
        notes.append(f"最大回撤限制在 {result.halted_at.isoformat()} 觸發，之後沒有再開新倉。")
    if result.depleted_at is not None:
        notes.append(
            f"帳戶權益在 {result.depleted_at.isoformat()} 歸零，回測提前結束。"
            "回測沒有模擬強制平倉，實際的虧損不會超過保證金。"
        )
    if result.final_balance < 0:
        notes.append(
            "報表上的虧損超過了起始資金（最後的權益是負的）：這是沒有強制平倉模型時算出來的數字，"
            "報酬率與最大回撤因此會超過 100%。"
        )
    if result.exits_over_participation:
        notes.append(
            f"有 {result.exits_over_participation} 次出場的張數超過那一根 K 線的成交量上限；"
            "出場一律假設全部成交，實際的滑價可能更大。"
        )
    if result.stop_moves_retraced:
        notes.append(
            f"停損移動了 {result.stop_moves} 次，其中 {result.stop_moves_retraced} 次的那一根"
            "撮合 K 線也到過新的停損價。停損是在每一根 K 線收盤時才移動的（下一根生效），"
            "所以這些部位當下沒有出場；交易所的即時移動停損會在那一根裡出場，結果會比這份報告差。"
            "保本與移動停損的績效會隨撮合的時間框架改變。"
        )
    return notes


def compute_metrics(
    result: SimulationResult,
    *,
    initial_equity: float,
    start: datetime,
    end: datetime,
    final_equity: float | None = None,
) -> dict[str, Any]:
    """一次回測的完整績效。時間都是帶時區的 datetime，由呼叫端決定怎麼序列化。

    `final_equity`：期末的權益；沒有給就是期末的餘額。回測結束時部位都已經平倉，兩者相同；
    模擬交易進行中可能還持有部位，這時要給含未實現損益的權益——期末權益、淨損益、總報酬率與
    年化的比率都用它計算，已經出場的交易的淨損益另外放在 `closed_net_profit`。
    交易統計（勝率、獲利因子、成本拆分等）不受影響，只算已經出場的交易；一筆都還沒出場時，
    說法是「沒有已經出場的交易」而不是「沒有任何交易」。
    """
    trades = result.trades
    statistics = trade_statistics(trades)
    final = result.final_balance if final_equity is None else final_equity
    may_hold_positions = final_equity is not None
    days = (end - start) / timedelta(days=1)
    worst = drawdown(result.equity, initial_equity, start)
    holding = [trade.holding_seconds for trade in trades]
    forced = sum(1 for trade in trades if trade.is_forced_exit)
    by_direction = {
        direction.value: trade_statistics([t for t in trades if t.direction is direction])
        for direction in TradeDirection
    }
    # 交易統計裡的 `net_profit` 是已經出場的交易的淨損益：回測裡它就是期末權益減起始資金；
    # 還持有部位時兩者不同，淨損益以權益為準
    open_view = (
        {}
        if final_equity is None
        else {"net_profit": final - initial_equity, "closed_net_profit": statistics["net_profit"]}
    )
    return {
        "costs_included": True,
        "initial_equity": initial_equity,
        "final_equity": final,
        "net_profit": final - initial_equity,
        "total_return_pct": (final - initial_equity) / initial_equity * PERCENT,
        "total_return_before_costs_pct": statistics["gross_profit_before_costs"]
        / initial_equity
        * PERCENT,
        "days": days,
        **statistics,
        **open_view,
        "average_r_interval": average_r_interval(trades),
        "best_trade_r": max((trade.r_net for trade in trades), default=None),
        "worst_trade_r": min((trade.r_net for trade in trades), default=None),
        "median_holding_seconds": median(holding) if holding else None,
        **streaks(trades),
        **worst,
        **risk_ratios(
            result.equity,
            initial_equity=initial_equity,
            final_equity=final,
            max_drawdown_pct=worst["max_drawdown_pct"],
            days=days,
        ),
        "costs": cost_contribution(trades, initial_equity),
        "long": by_direction[TradeDirection.LONG.value],
        "short": by_direction[TradeDirection.SHORT.value],
        "monthly_returns": monthly_returns(result.equity, trades, initial_equity),
        "forced_exits": forced,
        "signals": result.signals,
        "decisions": dict(result.decisions),
        "orders": dict(result.orders),
        "funding_settlements": result.funding_settlements,
        "stop_moves": result.stop_moves,
        "stop_moves_retraced": result.stop_moves_retraced,
        "halted_at": result.halted_at,
        "depleted_at": result.depleted_at,
        "unavailable": _reasons(
            statistics, REASON_NO_CLOSED_TRADES if may_hold_positions else REASON_NO_TRADES
        ),
        "warnings": _warnings(
            result, forced, NO_CLOSED_TRADES_NOTE if may_hold_positions else NO_TRADES_NOTE
        ),
    }
