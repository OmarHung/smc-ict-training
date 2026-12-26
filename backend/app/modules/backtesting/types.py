"""回測的型別：訊號、成交、交易與權益。全部不可變。

時間的界線：`Signal` 裡的每一個值都是 Setup 成立當下已經知道的事；Setup 之後才發生的
「提前失效」另外放在 `Invalidation`，由事件迴圈在時間走到那一刻時才送進來。
"""

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from typing import Any

from app.core.timeframes import Timeframe
from app.core.trading import TradeDirection
from app.modules.datasets.regime import Regime
from app.modules.features.extractor import Features
from app.modules.setups.types import DetectedSetup

ENTRY = "entry"


class ExitReason(StrEnum):
    STOP_LOSS = "stop_loss"
    BREAK_EVEN_STOP = "break_even_stop"
    """停損已經移到保本的位置之後被碰到。"""
    TRAILING_STOP = "trailing_stop"
    TAKE_PROFIT = "take_profit"
    PARTIAL_TARGET = "partial_target"
    TIME_LIMIT = "time_limit"
    """持有到時間上限，以收盤價出場。"""
    END_OF_BACKTEST = "end_of_backtest"
    """回測結束時還沒出場，以當時的價格強制平倉。這不是策略自己的出場。"""


class OrderOutcome(StrEnum):
    """一張進場單最後怎麼了。"""

    FILLED = "filled"
    PARTIALLY_FILLED = "partially_filled"
    """受成交量限制只成交一部分，其餘取消。"""
    EXPIRED = "expired"
    TARGET_BEFORE_ENTRY = "target_before_entry"
    """還沒成交價格就先到了停利。"""
    STOP_BEFORE_ENTRY = "stop_before_entry"
    """觸價進場單還沒觸發，價格就先到了停損。"""
    PRICE_MOVED = "price_moved"
    """要成交時，價格已經在停損或停利的另一邊。"""
    INVALIDATED = "invalidated"
    """Setup 在成交之前提前失效。"""
    INSUFFICIENT_MARGIN = "insufficient_margin"
    RISK_LIMIT = "risk_limit"
    """帳戶層級的風險限制（最大回撤、單日虧損、連續虧損）成立，掛著的進場單一併取消。"""
    END_OF_BACKTEST = "end_of_backtest"


@dataclass(frozen=True, slots=True)
class Signal:
    """規則引擎在 `setup.detected_at` 發出的一個 Setup，以及當下的市場狀態與特徵。"""

    setup: DetectedSetup
    """`invalidated_at` 一律是 None：那是之後才知道的事，見 `Invalidation`。"""
    sessions: tuple[str, ...]
    regime: Regime
    features: Features | None


@dataclass(frozen=True, slots=True)
class Invalidation:
    """Setup 成立之後提前失效。`at` 之前沒有人知道這件事。"""

    setup_id: str
    symbol: str
    at: datetime
    reason: str | None


@dataclass(frozen=True, slots=True)
class Fill:
    time: datetime
    """成交那一根撮合 K 線的收盤時間（K 線之內的確切時刻不知道）。"""
    kind: str
    """`entry`，或出場的原因（`ExitReason` 的值）。"""
    contracts: float
    price: float
    """實際成交價（已含滑價與點差）。"""
    reference_price: float
    """沒有滑價與點差時的價格：掛單價、觸發價、開盤價或收盤價。"""
    fee: float
    is_taker: bool
    note: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "time": self.time.isoformat(),
            "kind": self.kind,
            "contracts": self.contracts,
            "price": self.price,
            "reference_price": self.reference_price,
            "fee": self.fee,
            "is_taker": self.is_taker,
            "note": self.note,
        }


@dataclass(frozen=True, slots=True)
class Trade:
    """一筆完整的交易：一次進場，以及把它全部出場的一次或多次成交。"""

    sequence: int
    """依出場的先後編號，從 1 開始。"""
    setup_id: str
    symbol: str
    definition: str
    model: str
    timeframe: Timeframe
    direction: TradeDirection
    detected_at: datetime
    entry_time: datetime
    exit_time: datetime
    entry_price: float
    exit_price: float
    """各次出場依張數加權的平均成交價。"""
    contracts: float
    notional: float
    """以進場成交價計算的名目價值。"""
    stop_loss: float
    """進場時的停損。"""
    take_profit: float
    initial_risk: float
    """1R 的金額：進場成交價到最初停損的距離 × 部位大小，不含成本。"""
    gross_pnl: float
    """只看價格的損益：用沒有滑價與點差的價格計算，不扣任何成本。"""
    fees: float
    slippage_cost: float
    """滑價與點差讓成交價變差的金額（進場與出場合計）。"""
    funding: float
    """資金費率的淨支出（收到的是負數）。"""
    net_pnl: float
    """`gross_pnl − fees − slippage_cost − funding`：帳戶餘額實際的變化。"""
    r_gross: float
    r_net: float
    exit_reason: ExitReason
    """最後一次出場的原因。"""
    fills: tuple[Fill, ...]
    sessions: tuple[str, ...]
    regime: Regime
    scores: Mapping[str, float | None]
    """模型名稱 → 進場決策當下的分數。沒有使用模型時是空的。"""
    notes: tuple[str, ...] = ()

    @property
    def is_win(self) -> bool:
        """扣掉所有成本之後有沒有賺。

        與資料集標籤的 `is_win` 不同：標籤只把「先到停利」算成勝，到期出場即使賺錢也不算。
        """
        return self.net_pnl > 0

    @property
    def holding_seconds(self) -> float:
        return (self.exit_time - self.entry_time).total_seconds()

    @property
    def is_forced_exit(self) -> bool:
        return self.exit_reason is ExitReason.END_OF_BACKTEST


@dataclass(frozen=True, slots=True)
class EquityPoint:
    time: datetime
    balance: float
    """已實現的餘額（扣掉所有成本）。"""
    equity: float
    """餘額加上持倉的未實現損益（以撮合 K 線的收盤價計算）。"""
