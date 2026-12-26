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
from app.models.backtest import (
    BacktestEquityPoint,
    BacktestJob,
    BacktestMetric,
    BacktestResult,
    BacktestTrade,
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
from app.models.trading import (
    StrategyVersion,
    TradingAccount,
    TradingEquityPoint,
    TradingOrder,
    TradingPosition,
    TradingSignal,
    TradingStrategy,
    TradingTransaction,
)
from app.models.training import (
    ModelArtifact,
    ModelEvaluation,
    ModelRecord,
    PredictionRecord,
    TrainingJob,
)

__all__ = [
    "AnalysisRun",
    "AuditLog",
    "BacktestEquityPoint",
    "BacktestJob",
    "BacktestMetric",
    "BacktestResult",
    "BacktestTrade",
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
    "ModelArtifact",
    "ModelEvaluation",
    "ModelRecord",
    "OpenInterestRecord",
    "OpeningPriceRecord",
    "OrderBlockRecord",
    "OrderBookSnapshotRecord",
    "PredictionRecord",
    "PremiumDiscountZoneRecord",
    "StrategyVersion",
    "SwingPointRecord",
    "SystemEvent",
    "TradingAccount",
    "TradingEquityPoint",
    "TradingOrder",
    "TradingPosition",
    "TradingSessionRecord",
    "TradingSignal",
    "TradingStrategy",
    "TradingSymbol",
    "TradingTransaction",
    "TrainingJob",
]
