"""LLM 審查（服務 + 資料庫）測試共用的建構工具。不呼叫真的 LLM。"""

from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.adapters.llm.offline import OfflineProvider
from app.core.config import Settings
from app.models import AgentRun, ReviewSet, TradingSymbol
from app.modules.agents.types import Pipeline
from app.modules.backtesting.config import BacktestSpec, LlmReview
from app.modules.llm.provider import LLMProvider
from app.repositories.market_data import find_symbol
from app.services.bootstrap import ensure_reference_data
from app.services.review_jobs import OFFLINE, OFFLINE_MODEL, ProviderIdentity, create_review_set
from app.services.review_run import ReviewOptions, run_review
from tests.fixtures.backtest_db import MAX_BARS, give_contract, make_backtest_spec, store_funding
from tests.fixtures.dataset_db import BTC, store_series

OFFLINE_IDENTITY = ProviderIdentity(OFFLINE, OFFLINE_MODEL, None, True, None)


def store_bitcoin(session: Session, settings: Settings) -> TradingSymbol:
    ensure_reference_data(session, settings)
    symbol = find_symbol(session, settings.default_exchange, BTC)
    assert symbol is not None
    give_contract(session, symbol)
    store_series(session, symbol.id)
    store_funding(session, symbol.id)
    session.commit()
    return symbol


def new_review(session: Session, spec: BacktestSpec | None = None, **changes: Any) -> ReviewSet:
    fields: dict[str, Any] = {
        "name": "test-review",
        "pipeline": Pipeline.SINGLE_AGENT,
        "identity": OFFLINE_IDENTITY,
        "max_setups": 500,
        "max_total_tokens": 1_000_000,
        "requested_by": "tester",
        **changes,
    }
    record = create_review_set(session, spec=spec or make_backtest_spec(), **fields)
    session.commit()
    return record


def execute_review(
    session: Session, record: ReviewSet, provider: LLMProvider | None = None, **options: Any
) -> ReviewSet:
    return run_review(
        session,
        record.id,
        provider=provider or OfflineProvider(),
        options=ReviewOptions(**{"max_bars": MAX_BARS, **options}),
    )


def runs_of(session: Session, record: ReviewSet) -> list[AgentRun]:
    stmt = select(AgentRun).where(AgentRun.review_set_id == record.id).order_by(AgentRun.setup_id)
    return list(session.scalars(stmt))


def spec_with_review(record: ReviewSet, **changes: Any) -> BacktestSpec:
    return make_backtest_spec(llm_reviews=(LlmReview(str(record.id)),), **changes)
