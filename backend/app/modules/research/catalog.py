"""研究可以使用的型態、條件、資料與檢驗標準。實驗只能從這裡選，不能自己帶程式或資料進來。

改動任何一項都要遞增 `CATALOG_VERSION`。會讓既有條件算出不同結果的改動，還要遞增
`RESULT_VERSION`：不同結果版本的實驗不能放在一起比較，也不能一起送驗。只新增特徵時不用。
"""

from dataclasses import dataclass
from datetime import UTC, datetime
from enum import StrEnum

from app.core.timeframes import Timeframe
from app.modules.pattern_study import hypotheses

CATALOG_VERSION = "1.1.0"
RESULT_VERSION = "1.0.0"


class FeatureKind(StrEnum):
    NUMBER = "number"
    CHOICE = "choice"
    FLAG = "flag"


@dataclass(frozen=True, slots=True)
class Pattern:
    key: str
    label: str
    hypothesis: str


@dataclass(frozen=True, slots=True)
class Feature:
    """型態成立的那根 K 線收盤時就知道的事。"""

    key: str
    label: str
    description: str
    kind: FeatureKind
    low: float | None = None
    high: float | None = None
    choices: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class DataWindow:
    """一段固定的行情；`digests` 是每個商品 K 線內容的雜湊。"""

    key: str
    label: str
    start: datetime
    end: datetime
    digests: tuple[tuple[str, str], ...]


@dataclass(frozen=True, slots=True)
class Policy:
    """在看到任何結果之前訂好的標準。"""

    significance: float = 0.05
    min_events: int = 100
    min_year_events: int = 10
    min_positive_year_share: float = 2 / 3
    min_holdout_events: int = 30
    max_variants: int = 10
    max_conditions: int = 3
    max_trials: int = 200
    """同一份開發資料總共可以試幾組：試得越多，碰巧看起來有效的就越多。"""


PATTERNS = {
    item.key: item
    for item in (
        Pattern("displacement", "Displacement 後延續", hypotheses.DISPLACEMENT),
        Pattern("bos_displacement", "外部 BOS 帶 Displacement 後延續", hypotheses.BOS_DISPLACEMENT),
        Pattern("choch", "外部 CHoCH 後反轉成立", hypotheses.CHOCH),
        Pattern("sweep_mss", "先 Sweep 再 MSS 後反轉成立", hypotheses.SWEEP_MSS),
        Pattern("sweep", "主要流動性 Sweep 後反轉", hypotheses.SWEEP),
        Pattern("fvg", "FVG 回測後反應", hypotheses.FVG),
        Pattern("order_block", "Order Block 回測後反應", hypotheses.ORDER_BLOCK),
    )
}
FEATURES = {
    item.key: item
    for item in (
        Feature(
            "body_atr",
            "實體大小",
            "那根 K 線的實體是 ATR 的幾倍",
            FeatureKind.NUMBER,
            0.0,
            10.0,
        ),
        Feature(
            "close_strength",
            "收盤位置",
            "收盤在整根 K 線的哪裡：1 是完全收在型態預測的那一端",
            FeatureKind.NUMBER,
            0.0,
            1.0,
        ),
        Feature(
            "volume_ratio",
            "成交量",
            "成交量是之前 20 根平均的幾倍",
            FeatureKind.NUMBER,
            0.0,
            50.0,
        ),
        Feature(
            "volatility_rank",
            "波動高低",
            "ATR 在之前 180 根裡的排名：0 最平靜、1 最劇烈",
            FeatureKind.NUMBER,
            0.0,
            1.0,
        ),
        Feature(
            "atr_percent",
            "波動幅度",
            "ATR 是收盤價的百分之幾；和「波動高低」不同，可以跨年份比較",
            FeatureKind.NUMBER,
            0.0,
            50.0,
        ),
        Feature(
            "range_position",
            "區間位置",
            "收盤在最近 50 根高低區間的哪裡：1 是型態預測的那一端",
            FeatureKind.NUMBER,
            0.0,
            1.0,
        ),
        Feature(
            "run_up_atr",
            "先前的走勢",
            "型態之前 20 根，已經往預測方向走了幾個 ATR（負的代表反方向）",
            FeatureKind.NUMBER,
            -50.0,
            50.0,
        ),
        Feature(
            "higher_trend",
            "大週期趨勢",
            "1H 看 4H、4H 看 1D、1D 看自己的外部結構",
            FeatureKind.CHOICE,
            choices=("aligned", "against", "none"),
        ),
        Feature(
            "session",
            "時段",
            "型態那根 K 線開盤的 UTC 時間（1D 沒有意義）",
            FeatureKind.CHOICE,
            choices=("asia", "london", "new_york", "late"),
        ),
        Feature(
            "direction",
            "方向",
            "型態預測的方向",
            FeatureKind.CHOICE,
            choices=("bullish", "bearish"),
        ),
        Feature(
            "after_sweep",
            "先掃過流動性",
            "最近 10 根內掃過反方向的主要流動性（外部 Swing、前日／週／月高低點）",
            FeatureKind.FLAG,
        ),
        Feature("is_weekend", "週末", "型態那根 K 線在 UTC 的星期六或星期日", FeatureKind.FLAG),
    )
}
TIMEFRAMES = (Timeframe.H1, Timeframe.H4, Timeframe.D1)
POLICY = Policy()
DEVELOPMENT = DataWindow(
    key="swap_2020_2026",
    label="永續合約 2020-03～2026-12（已經看過）",
    start=datetime(2020, 3, 1, tzinfo=UTC),
    end=datetime(2026, 12, 26, tzinfo=UTC),
    digests=(
        ("BTC-USDT-SWAP", "9e4aaf1bf6eff7663f826d1a9e012564ba59ee544813f4e6e0865b54e2c80780"),
        ("ETH-USDT-SWAP", "bf3677cfb3708c8d1646bf5fa0b3847173002be7df9222f93e1e4c0839349f78"),
    ),
)
HOLDOUT = DataWindow(
    key="spot_2018_2019",
    label="現貨 2018-03～2019-12（從來沒有看過）",
    start=datetime(2018, 3, 1, tzinfo=UTC),
    end=datetime(2020, 1, 1, tzinfo=UTC),
    digests=(
        ("BTC-USDT", "8b5413b99e12f7344bc898ac9319ead9e7b510e670a4b1904970ac21ba800166"),
        ("ETH-USDT", "baceba90f81dbd91aa86fc2a356dc057a08f41812146315ce9d108c38f68727a"),
    ),
)
