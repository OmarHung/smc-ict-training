"""合約規格：一張合約代表多少標的，以及價格與數量的最小單位。

只支援**正向（U 本位）合約**：面值以標的資產計價、損益以報價幣結算，
所以「名目價值 = 張數 × 一張代表的標的數量 × 價格」。反向（幣本位）合約的損益不是線性的，
不能用這裡的算式。

數量與價格都必須落在交易所的格線上；取整一律用十進位運算，不留下浮點數的誤差。
"""

import math
from dataclasses import dataclass, fields
from decimal import ROUND_HALF_UP, Decimal

# 算出來「幾乎剛好」在格線上的數量（例如 0.29 + 0.01）不可以因為浮點誤差被多扣一格
_GRID_TOLERANCE = 1e-9


def _decimal(value: float) -> Decimal:
    return Decimal(repr(value))


@dataclass(frozen=True, slots=True)
class ContractSpec:
    symbol: str
    contract_size: float
    """一張合約代表多少標的資產（交易所的面值 × 乘數）。"""
    tick_size: float
    """價格的最小變動單位。"""
    lot_size: float
    """下單張數的最小變動單位。"""
    min_order_size: float
    """最少要下幾張。"""
    max_leverage: float
    """交易所允許的最高槓桿。"""

    def __post_init__(self) -> None:
        for item in fields(self):
            if item.name == "symbol":
                continue
            value = getattr(self, item.name)
            is_number = isinstance(value, int | float) and not isinstance(value, bool)
            if not is_number or not math.isfinite(value) or value <= 0:
                raise ValueError(f"{item.name} 必須是大於 0 的有限數值（收到 {value!r}）")

    def notional(self, contracts: float, price: float) -> float:
        """名目價值（報價幣）。"""
        return contracts * self.contract_size * price

    def round_quantity_down(self, contracts: float) -> float:
        """無條件捨去到數量的格線上：取整之後的部位只會比算出來的小，風險不會變大。"""
        steps = math.floor(contracts / self.lot_size + _GRID_TOLERANCE)
        return float(Decimal(max(steps, 0)) * _decimal(self.lot_size))

    def round_price(self, price: float) -> float:
        """四捨五入到價格的格線上。"""
        tick = _decimal(self.tick_size)
        steps = (_decimal(price) / tick).to_integral_value(rounding=ROUND_HALF_UP)
        return float(steps * tick)
