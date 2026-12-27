"""用新行情模擬交易的規則。開始之前寫定；說明在 `docs/concepts/PATTERN_NET_FORWARD.md`。"""

import hashlib
import json
from dataclasses import asdict, dataclass
from datetime import UTC, datetime

from app.modules.pattern_net_trade import spec

VERSION = "1.0.0"
MODEL_YEAR = 2027
"""模型依「測試這一年」的切法訓練：只用這一年之前的資料。"""
VALID_UNTIL = datetime(2028, 1, 1, tzinfo=UTC)


@dataclass(frozen=True, slots=True)
class StopRule:
    max_loss_r: float = 15.0
    review_trades: int = 100
    final_trades: int = 400
    significance: float = 0.05


RULE = StopRule()


def fingerprint() -> str:
    content = {
        "version": VERSION,
        "trade": spec.fingerprint(),
        "model_year": MODEL_YEAR,
        "valid_until": VALID_UNTIL.isoformat(),
        "rule": asdict(RULE),
    }
    return hashlib.sha256(json.dumps(content, sort_keys=True).encode()).hexdigest()[:16]
