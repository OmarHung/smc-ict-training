"""部位大小：由帳戶權益、風險設定、進場價、停損與合約規格算出要下幾張。

「風險」指的是**在停損出場時預計虧掉的金額**：每單位標的虧「進場價到停損的距離」加上
預估的來回成本（手續費、滑價、點差），所以 1% 的風險代表停損那一筆連成本大約虧掉權益的 1%。
跳空越過停損時實際虧損會更大，這是部位大小控制不了的。

張數一律無條件捨去到數量的格線上，再受保證金限制：名目價值不可超過「可用保證金 × 槓桿」。
捨去之後不到最小下單數量就不下單——不會為了能下單而放大風險。
"""

import math
from dataclasses import dataclass
from enum import StrEnum

from app.modules.risk_management.contract import ContractSpec

MAX_RISK_PCT = 100.0


class SizingMethod(StrEnum):
    FIXED_FRACTIONAL = "fixed_fractional"
    """每一筆的風險是帳戶權益的固定比例（賺了部位變大，虧了變小）。"""
    FIXED_RISK = "fixed_risk"
    """每一筆的風險是固定金額，與權益無關。"""


def _is_positive(value: float | None) -> bool:
    return value is not None and math.isfinite(value) and value > 0


@dataclass(frozen=True, slots=True)
class SizingConfig:
    method: SizingMethod = SizingMethod.FIXED_FRACTIONAL
    risk_pct: float = 1.0
    """`fixed_fractional`：每一筆風險占權益的百分比。"""
    risk_amount: float | None = None
    """`fixed_risk`：每一筆風險的金額（報價幣）。"""

    def __post_init__(self) -> None:
        if not _is_positive(self.risk_pct) or self.risk_pct > MAX_RISK_PCT:
            raise ValueError(f"risk_pct 必須大於 0 而且不超過 {MAX_RISK_PCT:g}")
        if self.risk_amount is not None and not _is_positive(self.risk_amount):
            raise ValueError("risk_amount 必須是大於 0 的有限數值")
        if self.method is SizingMethod.FIXED_RISK and self.risk_amount is None:
            raise ValueError("method 是 fixed_risk 時必須提供 risk_amount")

    def risk_budget(self, equity: float) -> float:
        """這一筆最多可以虧多少（報價幣）。"""
        if self.method is SizingMethod.FIXED_RISK and self.risk_amount is not None:
            return self.risk_amount
        return equity * self.risk_pct / 100.0

    def to_dict(self) -> dict[str, object]:
        return {
            "method": self.method.value,
            "risk_pct": self.risk_pct,
            "risk_amount": self.risk_amount,
        }


@dataclass(frozen=True, slots=True)
class SizeRequest:
    equity: float
    """帳戶權益（含未實現損益）。"""
    available_margin: float
    """還沒被其他部位與掛單占用的保證金。"""
    entry_price: float
    stop_price: float
    leverage: float
    cost_per_unit: float = 0.0
    """預估每單位標的的來回成本（報價幣）：進場與停損出場的手續費、滑價、點差。"""

    def __post_init__(self) -> None:
        if not _is_positive(self.leverage):
            raise ValueError("leverage 必須是大於 0 的有限數值")
        if not math.isfinite(self.cost_per_unit) or self.cost_per_unit < 0:
            raise ValueError("cost_per_unit 必須是 >= 0 的有限數值")


@dataclass(frozen=True, slots=True)
class PositionSize:
    contracts: float
    notional: float
    """以進場價計算的名目價值。"""
    margin: float
    """這個部位占用的保證金（名目價值 ÷ 槓桿）。"""
    risk_amount: float
    """取整之後，在停損出場預計虧掉的金額（含預估成本）。不會超過 `risk_budget`。"""
    risk_budget: float
    is_capped_by_margin: bool
    """張數是被保證金壓低的：實際風險比預算小。"""


@dataclass(frozen=True, slots=True)
class SizingRejection:
    code: str
    detail: str


def size_position(
    spec: ContractSpec, config: SizingConfig, request: SizeRequest
) -> PositionSize | SizingRejection:
    """算出這一筆要下幾張；不能下單時回傳原因，不丟例外（這是正常的決策結果）。"""
    prices = (request.entry_price, request.stop_price)
    if not all(_is_positive(price) for price in prices) or prices[0] == prices[1]:
        return SizingRejection("invalid_prices", "進場價與停損必須是不相同的有限正數")
    if not _is_positive(request.equity):
        return SizingRejection("no_equity", "帳戶權益不是正數，不能再承擔風險")
    if not _is_positive(request.available_margin):
        return SizingRejection("no_margin", "沒有可用的保證金")

    budget = config.risk_budget(request.equity)
    loss_per_contract = (
        abs(request.entry_price - request.stop_price) + request.cost_per_unit
    ) * spec.contract_size
    by_risk = budget / loss_per_contract
    by_margin = request.available_margin * request.leverage / spec.notional(1, request.entry_price)
    contracts = spec.round_quantity_down(min(by_risk, by_margin))
    if contracts < spec.min_order_size:
        limit = "保證金" if by_margin < by_risk else "風險預算"
        return SizingRejection(
            "below_min_order",
            f"依{limit}只能下 {min(by_risk, by_margin):.6g} 張，"
            f"不到最小下單數量 {spec.min_order_size:g} 張",
        )
    notional = spec.notional(contracts, request.entry_price)
    return PositionSize(
        contracts=contracts,
        notional=notional,
        margin=notional / request.leverage,
        risk_amount=contracts * loss_per_contract,
        risk_budget=budget,
        is_capped_by_margin=by_margin < by_risk,
    )


def cap_to_risk(
    spec: ContractSpec, contracts: float, *, planned_distance: float, actual_distance: float
) -> float:
    """成交價比下單時預計的更遠離停損時，把張數減到讓停損的虧損不超過原本的預算。

    市價與觸價進場的張數是用下單當下的價格算的；真正成交的價格（下一根的開盤、跳空）可能離停損更遠，
    同樣的張數就會虧得比預算多。這裡只會減少張數，不會因為成交價比較近就放大部位。
    取整之後可能不到最小下單數量，由呼叫端決定要不要放棄這一筆。
    """
    if actual_distance <= planned_distance:
        return contracts
    return spec.round_quantity_down(contracts * planned_distance / actual_distance)
