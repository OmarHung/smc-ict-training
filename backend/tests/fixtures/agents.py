"""Agent 審查測試共用的情境：固定種子的隨機走勢 → 真實的規則引擎輸出 → 審查的輸入。"""

import json
from collections.abc import Callable, Sequence
from datetime import datetime
from functools import lru_cache
from typing import Any

from app.adapters.llm.offline import OfflineProvider
from app.modules.backtesting.config import BacktestSpec
from app.modules.backtesting.signals import SymbolSignals, generate_signals
from app.modules.backtesting.simulator import preview_decision
from app.modules.backtesting.types import Signal
from app.modules.datasets.builder import LabelSettings, Sample, build_symbol
from app.modules.knowledge.index import KnowledgeChunk, KnowledgeIndex
from app.modules.llm.types import (
    AssistantTurn,
    LLMRequest,
    LLMResponse,
    StopReason,
    ToolCall,
    Usage,
)
from app.modules.setups.types import SetupStatus
from app.modules.tool_gateway.context import ReviewContext
from app.modules.tool_gateway.snapshot import record_snapshots
from tests.fixtures.backtest_db import make_backtest_spec
from tests.fixtures.backtests import CONTRACT
from tests.fixtures.bars import BAR_START
from tests.fixtures.dataset_db import BTC, five_minute_bars, series_of

RUN_ID = "33333333-3333-4333-8333-333333333333"


@lru_cache(maxsize=1)
def detected() -> tuple[BacktestSpec, dict[Any, Any], SymbolSignals, tuple[Sample, ...]]:
    spec = make_backtest_spec()
    series = series_of(five_minute_bars(11))
    found = generate_signals(BTC, series, spec=spec)
    built = build_symbol(
        BTC,
        series,
        definitions=spec.definitions,
        configs=spec.smc_configs,
        regime=spec.regime,
        label=LabelSettings(),
        start=spec.start,
        end=spec.end,
    )
    return spec, series, found, tuple(built.samples)


def valid_signals() -> list[Signal]:
    return [item for item in detected()[2].signals if item.setup.status is SetupStatus.VALID]


def knowledge_chunk(key: str = "rules@1#0", **changes: Any) -> KnowledgeChunk:
    fields: dict[str, Any] = {
        "chunk_id": key,
        "source_id": "rules",
        "source_title": "規則",
        "source_version": "1",
        "heading": "sweep mss fvg",
        "content": "Sweep 之後出現 MSS 與 FVG 才成立。sweep mss fvg",
        "content_hash": f"hash-{key}",
        "temporal_policy": "static_definition",
        "available_at": BAR_START,
    }
    return KnowledgeChunk(**{**fields, **changes})


def make_context(signal: Signal | None = None, **changes: Any) -> ReviewContext:
    """預設審查最後一個會通過規則階段的 Setup（前面有歷史可以統計）。"""
    spec, series, found, samples = detected()
    chosen = signal or eligible_signals()[-1]
    moment = chosen.setup.detected_at
    fields: dict[str, Any] = {
        "signal": chosen,
        "snapshot": record_snapshots(BTC, series, spec.smc_configs, [moment])[moment],
        "spec": spec,
        "contract": CONTRACT,
        "signals": found.signals,
        "invalidations": {item.setup_id: item for item in found.invalidations},
        "samples": samples,
        "knowledge": KnowledgeIndex([knowledge_chunk()]),
    }
    return ReviewContext(**{**fields, **changes})


@lru_cache(maxsize=1)
def eligible_signals() -> tuple[Signal, ...]:
    spec = detected()[0]
    return tuple(
        item for item in valid_signals() if preview_decision(spec, CONTRACT, item).is_order
    )


Edit = Callable[[str, dict[str, Any]], Any]


class ScriptedProvider:
    """以離線 provider 為底，讓測試竄改報告、換掉工具呼叫，或直接回傳某個停止原因。"""

    name = "scripted"
    model = "scripted-1"
    is_simulated = True
    knowledge_cutoff: datetime | None = None

    def __init__(
        self,
        *,
        edit: Edit | None = None,
        tool_calls: Sequence[ToolCall] = (),
        stop: StopReason | None = None,
        usage: Usage = Usage(100, 10),
        error: Exception | None = None,
    ) -> None:
        self._edit = edit
        self._tool_calls = tuple(tool_calls)
        self._stop = stop
        self._usage = usage
        self._error = error
        self.requests: list[LLMRequest] = []

    def generate(self, request: LLMRequest, *, timeout_seconds: float) -> LLMResponse:
        self.requests.append(request)
        if self._error is not None:
            raise self._error
        if self._stop is not None:
            return LLMResponse(self._stop, AssistantTurn(""), self.model, self._usage)
        response = OfflineProvider().generate(request, timeout_seconds=timeout_seconds)
        turn = response.turn
        if response.stop is StopReason.TOOL_USE:
            turn = AssistantTurn("", (*turn.tool_calls, *self._tool_calls))
        elif self._edit is not None:
            report = json.loads(turn.text)
            edited = self._edit(report["role"], report)
            text = edited if isinstance(edited, str) else json.dumps(edited or report)
            turn = AssistantTurn(text)
        return LLMResponse(response.stop, turn, self.model, self._usage)
