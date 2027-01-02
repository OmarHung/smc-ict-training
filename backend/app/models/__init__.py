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
from app.models.knowledge import KnowledgeChunkRecord, KnowledgeSource
from app.models.llm_evaluation import LlmEvaluation
from app.models.market import (
    DataQualityReport,
    DataSyncJob,
    FundingRateRecord,
    MarketCandle,
    OpenInterestRecord,
    OrderBookSnapshotRecord,
)
from app.models.memory import MemoryEpisode, MemoryReflection
from app.models.model_lifecycle import ModelActivation, ModelChallenge
from app.models.monitoring import MonitoringAlert, MonitoringCheck, PatternHealthResult
from app.models.reference import Exchange, TradingSymbol
from app.models.research import ResearchExperiment, ResearchHoldoutRun, ResearchProposal
from app.models.review import AgentRun, AgentStepRecord, ReviewSet, ToolCallRow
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
    "AgentRun",
    "AgentStepRecord",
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
    "KnowledgeChunkRecord",
    "KnowledgeSource",
    "LabelRecord",
    "LiquidityEventRecord",
    "LiquidityZoneRecord",
    "LlmEvaluation",
    "MarketCandle",
    "MarketStructureRecord",
    "MemoryEpisode",
    "MemoryReflection",
    "ModelActivation",
    "ModelArtifact",
    "ModelChallenge",
    "ModelEvaluation",
    "ModelRecord",
    "MonitoringAlert",
    "MonitoringCheck",
    "OpenInterestRecord",
    "OpeningPriceRecord",
    "OrderBlockRecord",
    "OrderBookSnapshotRecord",
    "PatternHealthResult",
    "PredictionRecord",
    "PremiumDiscountZoneRecord",
    "ResearchExperiment",
    "ResearchHoldoutRun",
    "ResearchProposal",
    "ReviewSet",
    "StrategyVersion",
    "SwingPointRecord",
    "SystemEvent",
    "ToolCallRow",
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
