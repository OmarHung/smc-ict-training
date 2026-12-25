"""Setup 引擎：把多時間框架的規則引擎與各個 Setup 模型串起來，逐根 K 線找出 Setup。

K 線必須依收盤時間送入（`merge_bars` 的順序：同時收盤時較大的時間框架在前）。
處理某個時間框架的一根 K 線時，其他時間框架的引擎裡正好只有此刻已經收盤的 K 線，
所以 HTF Bias 等跨時間框架的條件不會用到未來的資料。
"""

from collections.abc import Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime

from app.core.timeframes import Timeframe
from app.modules.setups.definition import SetupDefinition
from app.modules.setups.models.base import SetupModel
from app.modules.setups.plan import build_setup
from app.modules.setups.registry import create_model
from app.modules.setups.types import (
    DetectedSetup,
    MarketContext,
    SetupStatus,
    market_direction,
)
from app.modules.smc.config import SmcConfig
from app.modules.smc.multi_timeframe import MultiTimeframeEngine, merge_bars
from app.modules.smc.types import Bar, BreakKind, EngineEvent, StructureBreak

_INVALIDATING_KINDS = {
    "mss": (BreakKind.MSS,),
    "choch": (BreakKind.CHOCH, BreakKind.MSS),
}


@dataclass(frozen=True, slots=True)
class SetupInvalidation:
    """已成立的 Setup 在成交期限之前失效了。"""

    setup_id: str
    at: datetime
    reason: str


@dataclass(frozen=True, slots=True)
class SetupStep:
    """處理一根 K 線的結果。"""

    timeframe: Timeframe
    bar: Bar
    events: tuple[EngineEvent, ...] = ()
    setups: tuple[DetectedSetup, ...] = ()
    invalidations: tuple[SetupInvalidation, ...] = field(default=())


def required_timeframes(definitions: Sequence[SetupDefinition]) -> tuple[Timeframe, ...]:
    """這些定義需要哪些時間框架的 K 線（偵測用的加上 HTF Bias 用的），由小到大。"""
    needed = {definition.timeframe for definition in definitions}
    for definition in definitions:
        needed.update(definition.bias_timeframes)
    return tuple(sorted(needed, key=lambda timeframe: timeframe.seconds))


class SetupEngine:
    def __init__(
        self,
        symbol: str,
        definitions: Sequence[SetupDefinition],
        *,
        configs: Mapping[Timeframe, SmcConfig] | None = None,
    ) -> None:
        if not definitions:
            raise ValueError("至少需要一份 Setup 定義")
        names = [definition.name for definition in definitions]
        if len(names) != len(set(names)):
            raise ValueError("Setup 定義的名稱不可重複")
        chosen = configs or {}
        self._symbol = symbol
        self._market = MultiTimeframeEngine(
            {
                timeframe: chosen.get(timeframe, SmcConfig())
                for timeframe in required_timeframes(definitions)
            }
        )
        self._models: list[SetupModel] = [create_model(definition) for definition in definitions]
        for model in self._models:
            self._check_sessions(model)
        self._seen: set[str] = set()
        self._waiting: list[DetectedSetup] = []

    @property
    def market(self) -> MultiTimeframeEngine:
        """底下的多時間框架規則引擎（唯讀使用：例如在 Setup 成立的當下計算特徵）。"""
        return self._market

    @property
    def timeframes(self) -> tuple[Timeframe, ...]:
        return self._market.timeframes

    def _check_sessions(self, model: SetupModel) -> None:
        """定義與模型參數用到的時段名稱，必須存在於那個時間框架的規則設定裡。"""
        definition = model.definition
        known = {
            session.name
            for session in self._market.engine(definition.timeframe).config.session.sessions
        }
        unknown = sorted({*definition.sessions, *model.session_names()} - known)
        if unknown:
            raise ValueError(
                f"Setup 定義 {definition.name} 使用了規則設定裡沒有的時段：{', '.join(unknown)}"
            )

    def on_bar(self, timeframe: Timeframe, bar: Bar) -> SetupStep:
        """送入一根已收盤的 K 線；回傳因為它而成立、以及因為它而失效的 Setup。"""
        events = tuple(self._market.on_bar(timeframe, bar))
        engine = self._market.engine(timeframe)
        context = MarketContext(
            symbol=self._symbol,
            timeframe=timeframe,
            bar=bar,
            index=engine.bars_processed - 1,
            events=events,
            engine=engine,
            engines={item: self._market.engine(item) for item in self._market.timeframes},
        )
        invalidations = self._invalidate(context)
        setups = self._detect(context)
        return SetupStep(timeframe, bar, events, tuple(setups), tuple(invalidations))

    def run(self, series: Mapping[Timeframe, Iterable[Bar]]) -> Iterator[SetupStep]:
        """依收盤時間合併各時間框架的 K 線，逐根處理。只回傳有 Setup 成立或失效的那幾步。"""
        for timeframe, bar in merge_bars(series):
            step = self.on_bar(timeframe, bar)
            if step.setups or step.invalidations:
                yield step

    def _detect(self, context: MarketContext) -> list[DetectedSetup]:
        found: list[DetectedSetup] = []
        for model in self._models:
            definition = model.definition
            if definition.timeframe is not context.timeframe:
                continue
            for candidate in model.on_bar(context):
                setup = build_setup(definition, candidate, context)
                if setup is None or setup.setup_id in self._seen:
                    continue
                self._seen.add(setup.setup_id)
                found.append(setup)
                if self._can_be_invalidated(definition, setup):
                    self._waiting.append(setup)
        return found

    @staticmethod
    def _can_be_invalidated(definition: SetupDefinition, setup: DetectedSetup) -> bool:
        is_valid = setup.status is SetupStatus.VALID
        return is_valid and definition.invalidation.opposite_break != "none"

    def _invalidate(self, context: MarketContext) -> list[SetupInvalidation]:
        """還在等成交的 Setup：過期的移除；同一個時間框架出現反方向的結構突破就提前失效。"""
        definitions = {model.definition.name: model.definition for model in self._models}
        breaks = [e.subject for e in context.events if isinstance(e.subject, StructureBreak)]
        still_waiting: list[DetectedSetup] = []
        invalidations: list[SetupInvalidation] = []
        for setup in self._waiting:
            if setup.expires_at <= context.now:
                continue
            rule = definitions[setup.definition].invalidation.opposite_break
            against = market_direction(setup.direction).opposite
            is_broken = setup.timeframe is context.timeframe and any(
                found.direction is against and found.kind in _INVALIDATING_KINDS[rule]
                for found in breaks
            )
            if is_broken:
                invalidations.append(
                    SetupInvalidation(setup.setup_id, context.now, f"opposite_{rule}")
                )
            else:
                still_waiting.append(setup)
        self._waiting = still_waiting
        return invalidations
