"""題目、切分、模型與及格標準。正式訓練之前寫定；說明在 `docs/concepts/PATTERN_NET.md`。

改動任何一項都要遞增 `VERSION`，而且要當成「又試了一次」記錄下來。
"""

import hashlib
import json
from dataclasses import asdict, dataclass

from app.core.timeframes import Timeframe
from app.modules.research.catalog import DEVELOPMENT, RESULT_VERSION

VERSION = "1.0.0"
PATTERN = "displacement"
TIMEFRAMES = (Timeframe.H1, Timeframe.H4)
TEST_YEARS = (2023, 2024, 2025, 2026)
VALIDATION_MONTHS = 6
"""測試年之前的最後幾個月：只用來決定何時停止訓練與分數的門檻。"""


@dataclass(frozen=True, slots=True)
class Stage:
    """一個訓練階段。驗證損失連續 `patience` 輪沒有進步就停，並回到最好的一輪。"""

    learning_rate: float
    batch_size: int
    max_epochs: int
    patience: int


@dataclass(frozen=True, slots=True)
class NetSpec:
    window: int = 128
    channels: int = 32
    kernel: int = 3
    dilations: tuple[int, ...] = (1, 2, 4, 8, 16, 32)
    dropout: float = 0.2
    weight_decay: float = 0.01
    seeds: tuple[int, ...] = (1, 2, 3, 4, 5)
    """同樣的設定換亂數種子各訓練一次，取平均機率；不挑最好的那一個。"""
    pretrain: Stage = Stage(learning_rate=1e-3, batch_size=1024, max_epochs=20, patience=3)
    """先用所有 K 線學「之後先漲還是先跌 1 ATR」。"""
    finetune: Stage = Stage(learning_rate=1e-4, batch_size=256, max_epochs=30, patience=5)
    """再只用型態成立的 K 線微調。"""


@dataclass(frozen=True, slots=True)
class PassRule:
    significance: float = 0.05
    min_positive_years: int = 3
    min_test_events: int = 200


NET = NetSpec()
PASS_RULE = PassRule()


def fingerprint() -> str:
    """設定與資料的指紋：存進結果，確認結果是用哪一版標準算的。"""
    content = {
        "version": VERSION,
        "pattern": PATTERN,
        "timeframes": [item.value for item in TIMEFRAMES],
        "test_years": TEST_YEARS,
        "validation_months": VALIDATION_MONTHS,
        "net": asdict(NET),
        "pass_rule": asdict(PASS_RULE),
        "digests": DEVELOPMENT.digests,
        "result_version": RESULT_VERSION,
    }
    return hashlib.sha256(json.dumps(content, sort_keys=True).encode()).hexdigest()[:16]
