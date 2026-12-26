"""交易記憶測試共用的建構工具。"""

from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.adapters.llm.offline import OfflineProvider
from app.models import MemoryEpisode, MemoryReflection
from app.modules.llm.provider import LLMProvider
from app.modules.memory.index import Episode, MemoryIndex, Reflection
from app.modules.tool_gateway.reflection import ReflectionContext
from app.services.reflection_jobs import create_reflection
from app.services.reflection_run import ReflectionOptions, run_reflection
from app.services.review_jobs import ProviderIdentity
from tests.fixtures.review_db import OFFLINE_IDENTITY

DECIDED = datetime.fromisoformat("2026-03-01T00:00:00+00:00")
KNOWN = DECIDED + timedelta(days=1)
LATER = DECIDED + timedelta(days=30)
SCRIPTED = ProviderIdentity("scripted", "scripted-1", None, False, None)


def episode(key: str = "a", **changes: Any) -> Episode:
    fields: dict[str, Any] = {
        "memory_id": f"mem-{key}",
        "origin": "review",
        "setup_id": f"setup-{key}",
        "symbol": "BTC-USDT-SWAP",
        "definition": "sweep_mss_fvg",
        "timeframe": "1H",
        "direction": "long",
        "trend": "bull_trend",
        "volatility": "normal",
        "sessions": ("london",),
        "decision": "approve",
        "decision_reason": "approved",
        "decision_at": DECIDED,
        "available_at": KNOWN,
        "outcome": "tp_first",
        "net_r": 1.5,
        "is_hypothetical": True,
    }
    return Episode(**{**fields, **changes})


def reflection(key: str = "r", approved_at: datetime = LATER, text: str = "檢討") -> Reflection:
    return Reflection(f"reflection-{key}", approved_at, "compliant", text)


def reflection_context(**changes: Any) -> ReflectionContext:
    fields: dict[str, Any] = {
        "trade_id": "mem-1",
        "decision_id": "decision-1",
        "outcome_id": "outcome-1",
        "as_of": LATER,
        "setup_type": "sweep_mss_fvg",
        "record": {"instrument": "BTC-USDT-SWAP"},
        "decision": {"decision": "approve", "failed_checks": []},
        "outcome": {"outcome": "sl_first", "net_r": -1.0},
        "limitations": ("單一案例",),
        "memory": MemoryIndex([episode()]),
    }
    return ReflectionContext(**{**fields, **changes})


def episodes_of(session: Session) -> list[MemoryEpisode]:
    return list(session.scalars(select(MemoryEpisode).order_by(MemoryEpisode.setup_id)))


def new_reflection(
    session: Session,
    target: MemoryEpisode,
    identity: ProviderIdentity = OFFLINE_IDENTITY,
    max_total_tokens: int = 100_000,
) -> MemoryReflection:
    record = create_reflection(
        session,
        target.id,
        identity=identity,
        max_total_tokens=max_total_tokens,
        requested_by="tester",
    )
    session.commit()
    return record


def execute_reflection(
    session: Session,
    record: MemoryReflection,
    provider: LLMProvider | None = None,
    **options: Any,
) -> MemoryReflection:
    return run_reflection(
        session,
        record.id,
        provider=provider or OfflineProvider(),
        options=ReflectionOptions(**options),
    )
