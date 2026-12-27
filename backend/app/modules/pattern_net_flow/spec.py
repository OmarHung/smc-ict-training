"""資料、「成立」的定義與及格標準。正式訓練之前寫定；說明在 `docs/concepts/PATTERN_NET_FLOW.md`。

型態、要下結論的 11 組、網路、種子與切分都沿用 2.0.0。
"""

import hashlib
import json
from collections.abc import Mapping
from dataclasses import asdict, replace

from app.core.timeframes import Timeframe
from app.modules.pattern_net.spec import NET, TEST_YEARS, VALIDATION_MONTHS
from app.modules.pattern_net_all import spec as earlier
from app.modules.research.catalog import DEVELOPMENT, RESULT_VERSION

VERSION = "3.0.0"
WIN_COST = 0.00095
"""市價進場加限價停利，占價格的比例；成立要走 1 ATR 再加上它。"""
LOSS_COST = 0.0015
"""市價進場加市價停損。只用來計算扣成本後的平均 R。"""
RECENT_YEAR = 2025
SCALE_DAYS = 30
"""新資料換算成相對大小時，往回看幾天（不含當下）。"""
TOTAL_BARS = (4, 24)
PASS_RULE = replace(earlier.PASS_RULE, break_even={Timeframe.H1: 0.55, Timeframe.H4: 0.53})
SYMBOLS: Mapping[str, str] = {"BTC-USDT-SWAP": "BTCUSDT", "ETH-USDT-SWAP": "ETHUSDT"}
DIGESTS: Mapping[str, str] = {
    "BTCUSDT-candles": "a2c8c771965dbadfb1c2ca14332f159c9df187e677c69bbff3f7c115d8d4a107",
    "BTCUSDT-premium": "df816552cf4d96fbe93cede4d4bee0f62934c5a41b3b4070515d98db54e4c2c0",
    "BTCUSDT-funding": "8e986ad5f3b79948a455d2648215cd8dc49599c653ba06c3d8b3b55212a4e178",
    "BTCUSDT-open_interest": "c42fff3ad14b68eb1fdb726a15cf42d6bf17d68d49507b067d63510c255275e8",
    "ETHUSDT-candles": "bc6bdaea9f372367fb3318603e805f9fbd441935a9c857030bb9f3455ccc11a8",
    "ETHUSDT-premium": "ecb5074338441ebf30578a91280e5e2e16b75c7337a6532a1a3c497246ca3231",
    "ETHUSDT-funding": "634689305fb9fe9c2910660bb46a934a008c6128a55a19de935b4f75b4261189",
    "ETHUSDT-open_interest": "8b01c64d38fb6db5aaf909fa30a5472d401f475c3c436ad41fec40eeffaf832b",
}
"""下載並檢查後的檔案內容（SHA-256）；不同就不執行。"""


def fingerprint() -> str:
    content = {
        "version": VERSION,
        "earlier": earlier.fingerprint(),
        "costs": (WIN_COST, LOSS_COST),
        "recent_year": RECENT_YEAR,
        "scale_days": SCALE_DAYS,
        "total_bars": TOTAL_BARS,
        "pass_rule": asdict(PASS_RULE),
        "flow_digests": DIGESTS,
        "test_years": TEST_YEARS,
        "validation_months": VALIDATION_MONTHS,
        "net": asdict(NET),
        "digests": DEVELOPMENT.digests,
        "result_version": RESULT_VERSION,
    }
    return hashlib.sha256(json.dumps(content, sort_keys=True).encode()).hexdigest()[:16]
