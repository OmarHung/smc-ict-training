"""一筆交易扣除成本之後的報酬與風險。由程式計算，Agent 不需要（也不應該）自己估成本。

費率與回測引擎相同：停損與到期出場是吃單（手續費、滑價、一半的點差），停利是掛單，只有掛單手續費。
不含資金費率；設定了分批停利、保本或移動停損時，實際的結果會不同。
"""

from dataclasses import dataclass

from app.modules.backtesting.config import EntryOrderType, ExecutionConfig
from app.modules.labels.types import LabelOutcome, LabelResult
from app.modules.setups.types import DetectedSetup

PERCENT = 100.0


@dataclass(frozen=True, slots=True)
class CostRates:
    """每一種成交的成本，占成交價的百分比。"""

    entry_pct: float
    stop_exit_pct: float
    target_exit_pct: float


@dataclass(frozen=True, slots=True)
class TradeEconomics:
    gross_reward_risk: float
    net_reward_risk: float
    """停利時的淨獲利 ÷ 停損時的淨虧損。可能小於 0：停利也不夠付成本。"""
    break_even_win_rate: float | None
    """只有停利與停損兩種結果時，不賺不賠需要的勝率；停利也會賠時沒有這種勝率。"""
    net_loss_per_unit: float
    net_profit_per_unit: float


def cost_rates(execution: ExecutionConfig, *, is_marketable: bool = False) -> CostRates:
    taker = execution.taker_fee_pct + execution.taker_slip * PERCENT
    if execution.entry_order is not EntryOrderType.LIMIT:
        entry = taker
    else:
        entry = execution.taker_fee_pct if is_marketable else execution.maker_fee_pct
    return CostRates(entry, taker, execution.maker_fee_pct)


def trade_economics(entry: float, stop: float, target: float, rates: CostRates) -> TradeEconomics:
    risk, reward = abs(entry - stop), abs(target - entry)
    entry_cost = entry * rates.entry_pct / PERCENT
    loss = risk + entry_cost + stop * rates.stop_exit_pct / PERCENT
    profit = reward - entry_cost - target * rates.target_exit_pct / PERCENT
    return TradeEconomics(
        gross_reward_risk=reward / risk,
        net_reward_risk=profit / loss,
        break_even_win_rate=loss / (loss + profit) if profit > 0 else None,
        net_loss_per_unit=loss,
        net_profit_per_unit=profit,
    )


def net_r(setup: DetectedSetup, label: LabelResult, rates: CostRates) -> float | None:
    """歷史 Setup 扣除成本後的 R：與 `trade_economics` 用同一組費率，兩者才能互相比較。"""
    if label.realized_r is None or label.exit_price is None:
        return None
    is_target = label.outcome is LabelOutcome.TP_FIRST
    exit_pct = rates.target_exit_pct if is_target else rates.stop_exit_pct
    cost = (setup.entry_price * rates.entry_pct + label.exit_price * exit_pct) / PERCENT
    return label.realized_r - cost / abs(setup.entry_price - setup.stop_loss)
