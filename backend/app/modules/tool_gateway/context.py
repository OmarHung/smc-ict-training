"""一次審查的輸入：工具能看到的東西全部在這裡，而且全部截止於 `as_of`。"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Protocol

from app.modules.backtesting.config import BacktestSpec
from app.modules.backtesting.simulator import is_marketable_entry, preview_decision
from app.modules.backtesting.types import Invalidation, Signal
from app.modules.datasets.builder import Sample
from app.modules.decision.engine import Decision
from app.modules.knowledge.index import KnowledgeIndex
from app.modules.memory.index import MemoryIndex
from app.modules.risk_management.contract import ContractSpec
from app.modules.tool_gateway.economics import CostRates, cost_rates
from app.modules.tool_gateway.snapshot import MarketSnapshot


class SetupPredictor(Protocol):
    """一個已登錄、確認過可以用在這份設定上的模型。"""

    model_id: str
    name: str
    task: str
    out_of_sample_from: datetime | None
    """模型在訓練、校準、挑選門檻時看過的期間到此為止；不知道時是 None。"""

    def predict(self, signal: Signal) -> float | None: ...


@dataclass(frozen=True, slots=True, eq=False)
class ReviewContext:
    """一個要審查的 Setup，以及它成立當下可以知道的事。"""

    signal: Signal
    snapshot: MarketSnapshot
    spec: BacktestSpec
    contract: ContractSpec
    signals: Sequence[Signal] = ()
    """同一個商品的 Setup。可以包含之後才成立的：`visible_signals` 會擋掉。"""
    invalidations: Mapping[str, Invalidation] = field(default_factory=dict)
    samples: Sequence[Sample] = ()
    """有標籤的歷史 Setup；統計只會用在 `as_of` 之前已經有結果的。"""
    history_start: datetime | None = None
    """`samples` 從哪一刻開始收集；可以早於回測的 `start`。"""
    knowledge: KnowledgeIndex = field(default_factory=lambda: KnowledgeIndex(()))
    memory: MemoryIndex = field(default_factory=MemoryIndex)
    predictors: Mapping[str, SetupPredictor] = field(default_factory=dict)

    def __post_init__(self) -> None:
        setup = self.signal.setup
        if self.snapshot.as_of != setup.detected_at or self.snapshot.symbol != setup.symbol:
            raise ValueError("快照的商品與時刻必須和要審查的 Setup 相同")

    @property
    def as_of(self) -> datetime:
        return self.snapshot.as_of

    @property
    def visible_signals(self) -> tuple[Signal, ...]:
        """`as_of` 當下已經成立、還沒到期的 Setup。"""
        return tuple(
            signal
            for signal in self.signals
            if signal.setup.detected_at <= self.as_of < signal.setup.expires_at
        )

    def invalidated_at(self, setup_id: str) -> datetime | None:
        """在 `as_of` 之前就已經失效的時刻；之後才失效的不會透露。"""
        found = self.invalidations.get(setup_id)
        return found.at if found is not None and found.at <= self.as_of else None

    def preview(self) -> Decision:
        """用一個全新的帳戶，讓既有的決策引擎與風險引擎評估這個 Setup。"""
        return preview_decision(self.spec, self.contract, self.signal)

    def cost_rates(self) -> CostRates:
        """這個 Setup 的交易成本，與回測引擎的假設相同。"""
        setup, execution = self.signal.setup, self.spec.execution
        is_marketable = is_marketable_entry(setup, self.contract, execution)
        return cost_rates(execution, is_marketable=is_marketable)

    def brief(self) -> dict[str, Any]:
        """放進每個 Agent 對話開頭的背景：要審查什麼、可以查哪些東西。"""
        setup = self.signal.setup
        regime = self.signal.regime
        return {
            "as_of": self.as_of.isoformat(),
            "snapshot_id": self.snapshot.snapshot_id,
            "instrument": setup.symbol,
            "timeframes": list(self.snapshot.timeframes),
            "candidate_setup_id": setup.setup_id,
            "candidate_definition": setup.definition,
            "candidate_direction": setup.direction.value,
            "sessions": list(self.signal.sessions),
            "regime": {
                "trend": regime.trend.value if regime.trend else None,
                "volatility": regime.volatility.value if regime.volatility else None,
            },
            "registered_model_ids": sorted(self.predictors),
        }
