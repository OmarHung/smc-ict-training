"""ORM models。

所有 model 必須在這裡匯入，Alembic autogenerate 才看得到完整的 metadata。
"""

from app.database.base import Base
from app.models.analysis import (
    AnalysisRun,
    DisplacementRecord,
    FairValueGapRecord,
    LiquidityEventRecord,
    LiquidityZoneRecord,
    MarketStructureRecord,
    OpeningPriceRecord,
    OrderBlockRecord,
    PremiumDiscountZoneRecord,
    SwingPointRecord,
    TradingSessionRecord,
)
from app.models.dataset import (
    DatasetVersion,
    DetectedSetupRecord,
    FeatureDataset,
    FeatureRecord,
    LabelRecord,
)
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
    "AnalysisRun",
    "AuditLog",
    "Base",
    "DataQualityReport",
    "DataSyncJob",
    "DatasetVersion",
    "DetectedSetupRecord",
    "DisplacementRecord",
    "Exchange",
    "FairValueGapRecord",
    "FeatureDataset",
    "FeatureRecord",
    "FundingRateRecord",
    "LabelRecord",
    "LiquidityEventRecord",
    "LiquidityZoneRecord",
    "MarketCandle",
    "MarketStructureRecord",
    "OpenInterestRecord",
    "OpeningPriceRecord",
    "OrderBlockRecord",
    "OrderBookSnapshotRecord",
    "PremiumDiscountZoneRecord",
    "SwingPointRecord",
    "SystemEvent",
    "TradingSessionRecord",
    "TradingSymbol",
]
