"""旁觀模擬交易測試共用的建構工具。行情在過去，所以「現在」由測試決定。"""

from collections.abc import Sequence
from datetime import datetime
from typing import Any

from sqlalchemy.orm import Session

from app.adapters.llm.offline import OfflineProvider
from app.models import ReviewSet, TradingAccount
from app.modules.agents.types import EvidenceSource, Pipeline
from app.modules.llm.provider import LLMProvider
from app.services.observation_run import ObservationOptions, observe
from app.services.observations import create_observation
from tests.fixtures.backtest_db import MAX_BARS
from tests.fixtures.paper_db import at
from tests.fixtures.review_db import OFFLINE_IDENTITY

DECISIVE = at(days=1, hours=1)
"""這一刻剛成立一個 Setup（之後會成交並出場）；還有一個一個半小時前成立、尚未到期的。"""
NOW = at(days=1, hours=1, minutes=2)


def new_observation(
    session: Session,
    account: TradingAccount,
    *,
    since: datetime | None = None,
    disabled_sources: Sequence[EvidenceSource] = (),
    **changes: Any,
) -> ReviewSet:
    """`since`：假裝旁觀從這一刻開始（預設帳戶開始的時刻）。"""
    fields: dict[str, Any] = {
        "name": "test-observation",
        "pipeline": Pipeline.SINGLE_AGENT,
        "identity": OFFLINE_IDENTITY,
        "max_setups": 100,
        "max_total_tokens": 1_000_000,
        "requested_by": "tester",
        **changes,
    }
    record = create_observation(session, account.id, disabled_sources=disabled_sources, **fields)
    record.started_at = since or account.started_at
    session.commit()
    return record


def look(
    session: Session,
    record: ReviewSet,
    now: datetime = NOW,
    provider: LLMProvider | None = None,
    **options: Any,
) -> str:
    """在 `now` 檢查一次。"""
    found = observe(
        session,
        record.id,
        provider_for=lambda: provider or OfflineProvider(),
        options=ObservationOptions(**{"max_bars": MAX_BARS, "clock": lambda: now, **options}),
    )
    session.refresh(record)
    return found
