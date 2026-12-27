"""交易規則、成本與及格標準。正式執行之前寫定；說明在 `docs/concepts/PATTERN_NET_TRADE.md`。

模型的設定完全沿用 `pattern_net.spec`。改動任何一項都要遞增 `VERSION`，而且要當成「又試了一次」。
"""

import hashlib
import json
from dataclasses import asdict, dataclass, replace

from app.core.timeframes import Timeframe
from app.modules.pattern_net import spec as net_spec

VERSION = "1.0.0"
TIMEFRAME = Timeframe.H4
DISTANCE_ATR = 1.0
"""停損與停利離進場價幾個 ATR；與模型學的答案相同。"""
HORIZON_BARS = 48


@dataclass(frozen=True, slots=True)
class Costs:
    """占成交金額的百分比。預設值與系統回測相同（有測試確認）。"""

    taker_fee_pct: float = 0.05
    maker_fee_pct: float = 0.02
    slip_pct: float = 0.025
    """吃單的滑價加上一半的價差。"""
    funding_pct: float = 0.0
    """每 8 小時的資金費率：正的時候做多付、做空收。沒有歷史資料，主要結果不計入。"""

    def scaled(self, times: float) -> "Costs":
        return replace(
            self,
            taker_fee_pct=self.taker_fee_pct * times,
            maker_fee_pct=self.maker_fee_pct * times,
            slip_pct=self.slip_pct * times,
        )


@dataclass(frozen=True, slots=True)
class PassRule:
    significance: float = 0.05
    min_positive_years: int = 3
    min_high_trades: int = 100


COSTS = Costs()
PASS_RULE = PassRule()
SCENARIOS = {
    "成本 1.5 倍": COSTS.scaled(1.5),
    "資金費率每 8 小時 0.01%": replace(COSTS, funding_pct=0.01),
}
"""只列出來參考，不影響結論。"""


def fingerprint() -> str:
    """設定的指紋：確認結果是用哪一版標準算的。模型與資料的部分取自 `pattern_net`。"""
    content = {
        "version": VERSION,
        "model": net_spec.fingerprint(),
        "timeframe": TIMEFRAME.value,
        "distance_atr": DISTANCE_ATR,
        "horizon_bars": HORIZON_BARS,
        "costs": asdict(COSTS),
        "pass_rule": asdict(PASS_RULE),
    }
    return hashlib.sha256(json.dumps(content, sort_keys=True).encode()).hexdigest()[:16]
