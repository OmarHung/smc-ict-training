"""型態、要下結論的組別與及格標準。正式訓練之前寫定；說明在 `docs/concepts/PATTERN_NET_ALL.md`。

網路大小、學習速度、亂數種子與切分沿用 1.0.0，不搜尋設定。
"""

import hashlib
import json
from collections.abc import Mapping
from dataclasses import asdict, dataclass, field
from enum import StrEnum

from app.core.timeframes import Timeframe
from app.modules.pattern_net.spec import NET, TEST_YEARS, VALIDATION_MONTHS
from app.modules.pattern_study import hypotheses
from app.modules.research.catalog import DEVELOPMENT, RESULT_VERSION

VERSION = "2.0.0"
TIMEFRAMES = (Timeframe.H1, Timeframe.H4)
RETURN_BARS = 48
"""FVG、OB 形成後，最多等幾根讓價格第一次回來；和先前的檢驗相同。"""


class Kind(StrEnum):
    DISPLACEMENT = "displacement"
    FVG = "fvg"
    ORDER_BLOCK = "order_block"
    BOS = "bos_displacement"
    CHOCH = "choch"
    SWEEP_MSS = "sweep_mss"
    SWEEP = "sweep"
    PO3 = "po3"


KINDS = tuple(Kind)
HYPOTHESES: Mapping[str, Kind] = {
    hypotheses.DISPLACEMENT: Kind.DISPLACEMENT,
    hypotheses.FVG: Kind.FVG,
    hypotheses.ORDER_BLOCK: Kind.ORDER_BLOCK,
    hypotheses.BOS_DISPLACEMENT: Kind.BOS,
    hypotheses.CHOCH: Kind.CHOCH,
    hypotheses.SWEEP_MSS: Kind.SWEEP_MSS,
    hypotheses.SWEEP: Kind.SWEEP,
}
JUDGED: Mapping[Timeframe, tuple[Kind, ...]] = {
    Timeframe.H1: tuple(kind for kind in KINDS if kind is not Kind.PO3),
    Timeframe.H4: (Kind.DISPLACEMENT, Kind.FVG, Kind.SWEEP_MSS, Kind.SWEEP),
}
"""只看次數就先決定的 11 組，一起修正多重比較；其他的只列數字。"""


@dataclass(frozen=True, slots=True)
class PassRule:
    significance: float = 0.05
    min_positive_years: int = 3
    min_test_events: int = 200
    top_quantile: float = 0.8
    """分數最高的兩成。"""
    min_hit_rate: float = 0.60
    break_even: Mapping[Timeframe, float] = field(
        default_factory=lambda: {Timeframe.H1: 0.59, Timeframe.H4: 0.55}
    )


PASS_RULE = PassRule()


def fingerprint() -> str:
    """設定與資料的指紋：確認結果是用哪一版標準算的。"""
    content = {
        "version": VERSION,
        "kinds": KINDS,
        "judged": JUDGED,
        "return_bars": RETURN_BARS,
        "test_years": TEST_YEARS,
        "validation_months": VALIDATION_MONTHS,
        "net": asdict(NET),
        "pass_rule": asdict(PASS_RULE),
        "digests": DEVELOPMENT.digests,
        "result_version": RESULT_VERSION,
    }
    return hashlib.sha256(json.dumps(content, sort_keys=True).encode()).hexdigest()[:16]
