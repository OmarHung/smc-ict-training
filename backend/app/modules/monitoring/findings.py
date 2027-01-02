"""一次檢查發現的問題，以及檢查項目的名稱。"""

from collections.abc import Mapping
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any


class Severity(StrEnum):
    WARNING = "warning"
    """需要留意，系統還在運作。"""
    CRITICAL = "critical"
    """需要處理：有東西停了，或達到事先約定的停用條件。"""


class CheckName(StrEnum):
    PAPER_ACCOUNTS = "paper_accounts"
    MARKET_FEED = "market_feed"
    STRATEGY_PERFORMANCE = "strategy_performance"
    OBSERVATIONS = "observations"
    PATTERN_HEALTH = "pattern_health"
    MODEL_DRIFT = "model_drift"
    MODEL_RETRAINING = "model_retraining"


@dataclass(frozen=True, slots=True)
class Finding:
    """同一個 `code` 加 `subject_id` 就是同一個問題：持續存在時不會重複提醒。"""

    code: str
    severity: Severity
    subject_type: str
    subject_id: str
    subject_name: str
    message: str
    details: Mapping[str, Any] = field(default_factory=dict)
