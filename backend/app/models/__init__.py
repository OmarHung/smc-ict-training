"""ORM models。

所有 model 必須在這裡匯入，Alembic autogenerate 才看得到完整的 metadata。
"""

from app.database.base import Base
from app.models.market import (
    DataQualityReport,
    DataSyncJob,
    FundingRateRecord,
    MarketCandle,
    OpenInterestRecord,
    OrderBookSnapshotRecord,
)
from app.models.reference import Exchange, TradingSymbol
from app.models.system import AuditLog, SystemEvent

__all__ = [
    "AuditLog",
    "Base",
    "DataQualityReport",
    "DataSyncJob",
    "Exchange",
    "FundingRateRecord",
    "MarketCandle",
    "OpenInterestRecord",
    "OrderBookSnapshotRecord",
    "SystemEvent",
    "TradingSymbol",
]
