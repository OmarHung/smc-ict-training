"""登記系統之外做過的研究：試過幾組、有什麼結論。

這些數字來自 `docs/concepts/RESEARCH_LAB.md` 等文件，是已經發生的事，不會再改。
沒有它們的話，換一個資料庫就會把嘗試次數重新算起，LLM 也會提出早就有結論的想法。
"""

from dataclasses import dataclass
from datetime import UTC, datetime

OFFLINE_TRIALS = 23
"""用獨立程式做過、從來不在資料庫裡的：PO3 一組，兩版分辨所有型態的神經網路各 11 組。"""
REGISTERED_TRIALS = 31
"""第一批 20 組與第二批 11 組。當時登記在另一台電腦的資料庫。"""
REGISTERED_BEFORE = datetime(2026, 12, 28, tzinfo=UTC)
"""上面那 31 組都在這之前登記；資料庫裡有它們時不可以重複計算。"""


def total_trials(*, before: int, after: int) -> int:
    """累計試過幾組。`before`、`after` 是資料庫裡在 `REGISTERED_BEFORE` 之前、之後登記的組數。"""
    return OFFLINE_TRIALS + max(before, REGISTERED_TRIALS) + after


@dataclass(frozen=True, slots=True)
class PriorResult:
    """一項已經有結論的研究。`key` 可以被草案引用當作依據。"""

    key: str
    summary: str


PRIOR_RESULTS = (
    PriorResult(
        "past-displacement",
        "1H／4H Displacement、4H 外部 BOS 帶 Displacement 之後延續，比隨機時刻好"
        "（+4.7、+5.5、+11.6 個百分點）；效果逐年變小",
    ),
    PriorResult(
        "past-weekend",
        "1H Displacement 不在週末比在週末好（+8.6 個百分點），是唯一通過的附加條件；"
        "2025、2026 年只剩約 +2～+3",
    ),
    PriorResult(
        "past-conditions",
        "實體大小、收盤位置、順著大週期、先掃過流動性、放量、先前走勢、倫敦與紐約時段："
        "加上之後都沒有明顯更好。順著大週期的差距甚至是負的，但不顯著",
    ),
    PriorResult("past-volatility", "波動高低與波動幅度共 11 組全部沒有通過"),
    PriorResult("past-decay", "效果逐年變小，波動、成交量、實體大小都解釋不了；真正的原因還不知道"),
    PriorResult(
        "past-weak-patterns",
        "FVG、Order Block、CHoCH、單獨的流動性 Sweep：型態本身沒有證據比隨機好",
    ),
    PriorResult("past-po3", "PO3（亞洲盤整、假突破、Displacement）沒有證據，不可以換定義重試"),
    PriorResult(
        "past-networks",
        "兩版神經網路都沒有讓任何型態達到高機率；資金費率、未平倉量、主動買賣量沒有證據有用",
    ),
)
_TESTED = frozenset(
    {
        "body_atr",
        "close_strength",
        "higher_trend",
        "after_sweep",
        "volume_ratio",
        "run_up_atr",
        "session",
        "volatility_rank",
        "atr_percent",
    }
)
CLOSED_FEATURES: dict[tuple[str, str], frozenset[str]] = {
    ("displacement", "1H"): _TESTED | {"is_weekend"},
    ("displacement", "4H"): _TESTED,
    ("bos_displacement", "4H"): _TESTED,
}
"""單獨加上去已經有結論的特徵。文件沒有逐組列出每個實驗的條件，所以三種型態一律從嚴。"""
