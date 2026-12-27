"""型態現在還準不準：最近兩年比隨機好多少，和當初通過檢驗時相比有沒有明顯變差。

所有標準都在開始監控之前寫定（校準見 `scripts/calibrate_pattern_health.py`）。
只看得出「明顯」的變差：型態出現的次數有限，小幅的變化要好幾年才分得出來。
"""

import math
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from enum import StrEnum

from app.core.timeframes import Timeframe
from app.modules.monitoring.findings import Finding, Severity
from app.modules.pattern_study.scoring import Effect

PATTERN = "pattern"
POLICY_VERSION = "1.0.0"
"""標準、基準或評分方式有任何改變都要遞增；不同版本的結果分開存。"""
BASELINE_RULE_VERSION = "1.0.0"
"""基準是用哪一版的規則引擎算的。規則改變之後基準要重算，否則是拿兩種不同的型態相比。"""
BASELINE_END = datetime(2025, 2, 1, tzinfo=UTC)
WINDOW = timedelta(days=730)
WORSE_LIMIT = -2.9
"""低於基準幾個標準誤才提醒。每週看一次、三種型態、三年內任何一次誤報約 5%。"""
MIN_EVENTS = 30
STALE_AFTER = timedelta(days=11)
"""每週一更新；再晚幾天還沒有新結果就提醒。"""
_CI_WIDTH = 2 * 1.96


class HealthStatus(StrEnum):
    HOLDING = "holding"
    """仍然比隨機好。"""
    UNCLEAR = "unclear"
    """區間包含 0：看不出還有沒有比隨機好，也沒有明顯變差。"""
    WORSE = "worse"
    """明顯比當初差。"""
    INSUFFICIENT = "insufficient"


@dataclass(frozen=True, slots=True)
class Baseline:
    pattern: str
    label: str
    timeframe: Timeframe
    count: int
    difference: float
    error: float

    @property
    def key(self) -> str:
        return f"{self.timeframe.value}:{self.pattern}"

    @property
    def name(self) -> str:
        return f"{self.timeframe.value} {self.label}"


BASELINES = (
    Baseline("displacement", "Displacement 後延續", Timeframe.H1, 3276, 0.0547, 0.0099),
    Baseline("displacement", "Displacement 後延續", Timeframe.H4, 897, 0.0841, 0.0187),
    Baseline(
        "bos_displacement", "外部 BOS 帶 Displacement 後延續", Timeframe.H4, 186, 0.1448, 0.0412
    ),
)
"""2020-03～2025-01：型態通過檢驗的那一段，不含之後才看到的行情。"""


@dataclass(frozen=True, slots=True)
class Health:
    status: HealthStatus
    z_score: float | None


def week_of(now: datetime) -> datetime:
    """最近一個星期一 00:00 UTC。每週只算一次：看得越勤，碰巧過門檻的機會越多。"""
    today = now.astimezone(UTC).replace(hour=0, minute=0, second=0, microsecond=0)
    return today - timedelta(days=today.weekday())


def standard_error(effect: Effect) -> float | None:
    if effect.low is None or effect.high is None or effect.high <= effect.low:
        return None
    return (effect.high - effect.low) / _CI_WIDTH


def judge(baseline: Baseline, recent: Effect | None) -> Health:
    error = standard_error(recent) if recent else None
    if recent is None or error is None or recent.count < MIN_EVENTS:
        return Health(HealthStatus.INSUFFICIENT, None)
    score = (recent.difference - baseline.difference) / math.hypot(error, baseline.error)
    if score <= WORSE_LIMIT:
        return Health(HealthStatus.WORSE, score)
    is_holding = recent.low is not None and recent.low > 0
    return Health(HealthStatus.HOLDING if is_holding else HealthStatus.UNCLEAR, score)


def _points(value: float) -> str:
    return f"{100 * value:+.1f}"


def worse_finding(baseline: Baseline, difference: float, z_score: float | None) -> Finding:
    message = (
        f"{baseline.name} 明顯變差：最近兩年的命中率比隨機 {_points(difference)} 個百分點，"
        f"當初是 {_points(baseline.difference)}。使用它的策略要重新評估"
    )
    details = {
        "difference": difference,
        "baseline_difference": baseline.difference,
        "z_score": z_score,
    }
    return Finding(
        "pattern_worse", Severity.WARNING, PATTERN, baseline.key, baseline.name, message, details
    )


def stale_finding(as_of: datetime, now: datetime) -> Finding | None:
    if now - as_of <= STALE_AFTER:
        return None
    message = (
        f"型態準度從 {as_of:%Y-%m-%d} 之後沒有更新：BTC、ETH 的 5 分鐘行情沒有跟上，"
        "或研究資料的檔案不見了。沒有進行中的模擬交易時，行情不會自動更新"
    )
    return Finding("pattern_health_stale", Severity.WARNING, PATTERN, "all", "型態準度", message)


def baseline_of(pattern: str, timeframe: str) -> Baseline | None:
    return next(
        (
            item
            for item in BASELINES
            if (item.pattern, item.timeframe.value) == (pattern, timeframe)
        ),
        None,
    )


def is_ready(data_ends: Sequence[datetime | None], as_of: datetime) -> bool:
    """每個商品的行情都到了 `as_of` 才計算，否則最近的部分會缺一塊。"""
    return bool(data_ends) and all(end is not None and end >= as_of for end in data_ends)
