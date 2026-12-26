"""模擬交易的 AI 過濾：在同一批 K 線上建資料集、訓練模型，再拿那個模型當門檻來模擬交易。

這裡檢查的是機制——每個 Setup 的分數在它第一次出現時算一次、之後沿用；模型只會擋下 Setup；
模型不能用時帳戶如實反映——不是模型有沒有用（隨機走勢上本來就學不到東西）。
"""

from collections.abc import Sequence
from statistics import median
from typing import Any

import pytest
from sqlalchemy import delete
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.models import (
    ModelArtifact,
    ModelRecord,
    StrategyVersion,
    TradingAccount,
    TradingPosition,
    TradingSignal,
)
from app.modules.backtesting.simulator import ModelFilter
from app.modules.backtesting.types import Signal
from app.services import paper_tick
from app.services.backtest_model_rules import model_name
from app.services.backtest_models import load_models, score_signals
from app.services.paper_sessions import PaperStatus
from app.services.paper_tick import TickOutcome
from tests.fixtures.backtest_db import make_backtest_spec, with_filters
from tests.fixtures.model_db import CLASSIFIER, build_market_dataset, train
from tests.fixtures.paper_db import (
    BTC,
    DATA_END,
    ETH,
    ReplayFeed,
    at,
    expected,
    seed_market,
    spec_of,
    start_session,
    stored_rows,
    tick,
)

pytestmark = pytest.mark.integration

MARKET = (BTC, ETH)


@pytest.fixture
def feed(db_session: Session, settings: Settings) -> ReplayFeed:
    """BTC 與 ETH 的整段行情都已經在資料庫裡（資料集要用），所以這裡的資料來源不會被問到新資料。"""
    _, source = seed_market(db_session, settings, MARKET, until=DATA_END)
    return source


@pytest.fixture
def classifier(db_session: Session, feed: ReplayFeed) -> ModelRecord:
    return train(db_session, build_market_dataset(db_session, MARKET), CLASSIFIER, "tp-filter")


def scorer(session: Session, account: TradingAccount, as_of: Any) -> Any:
    """直接用模型替 Setup 評分（不經過模擬交易），作為對照。"""
    (loaded,) = load_models(session, spec_of(session, account, as_of))

    def scores(signals: Sequence[Signal]) -> ModelFilter:
        return score_signals(loaded, signals)[0]

    return scores


def start_with(
    session: Session, model: ModelRecord, threshold: float, name: str = "paper-test"
) -> TradingAccount:
    spec = with_filters(make_backtest_spec(MARKET), (str(model.id), threshold))
    return start_session(session, spec=spec, name=name)


def typical_score(session: Session, feed: ReplayFeed, model: ModelRecord) -> float:
    """這段行情裡 Setup 分數的中位數：拿來當門檻，通過與沒通過的都會有。"""
    probe = start_with(session, model, 0.5, name="probe")
    tick(session, probe, feed, at(days=4))
    return median(row["score"] for row in signals_of(session, probe) if row["score"] is not None)


def signals_of(session: Session, account: TradingAccount) -> list[dict[str, Any]]:
    return stored_rows(session, TradingSignal, account, "detected_at")


def test_each_setup_is_scored_and_those_below_the_threshold_are_not_traded(
    db_session: Session, feed: ReplayFeed, classifier: ModelRecord
) -> None:
    threshold = typical_score(db_session, feed, classifier)
    account = start_with(db_session, classifier, threshold)

    result = tick(db_session, account, feed, at(days=4))

    assert result.outcome is TickOutcome.ADVANCED
    signals = signals_of(db_session, account)
    scored = [row for row in signals if row["score"] is not None]
    blocked = [row for row in scored if row["score"] < threshold]
    assert len(blocked) > 3 and len(scored) - len(blocked) > 3
    assert {row["scored_by"] for row in scored} == {model_name(classifier)}
    assert {row["threshold"] for row in scored} == {threshold}
    assert all(row["action"] in ("reject", "wait") for row in blocked)
    positions = stored_rows(db_session, TradingPosition, account, "entry_time")
    traded = {row["setup_id"] for row in positions}
    assert traded, "門檻取中位數，應該要有通過門檻而成交的 Setup"
    assert traded.isdisjoint(row["setup_id"] for row in blocked)
    assert traded <= {row["setup_id"] for row in scored}


def test_account_matches_a_direct_run_of_the_same_model(
    db_session: Session, feed: ReplayFeed, classifier: ModelRecord
) -> None:
    account = start_with(db_session, classifier, typical_score(db_session, feed, classifier))

    tick(db_session, account, feed, at(days=4))

    _, ledger = expected(
        db_session, account, feed, at(days=4), scores=scorer(db_session, account, at(days=4))
    )
    db_session.refresh(account)
    assert account.history_checksum == ledger.checksum()
    assert signals_of(db_session, account) == sorted(
        ledger.signals, key=lambda row: (row["detected_at"], row["setup_id"])
    )


def test_strategy_version_records_which_model_and_threshold_were_used(
    db_session: Session, feed: ReplayFeed, classifier: ModelRecord
) -> None:
    account = start_with(db_session, classifier, 0.4)

    version = db_session.get(StrategyVersion, account.strategy_version_id)

    assert version is not None
    assert (version.model_id, version.threshold) == (classifier.id, 0.4)
    assert version.spec["ai_filters"] == [{"model_id": str(classifier.id), "threshold": 0.4}]


def test_score_recorded_when_a_setup_first_appeared_is_reused_on_later_ticks(
    db_session: Session,
    feed: ReplayFeed,
    classifier: ModelRecord,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    account = start_with(db_session, classifier, typical_score(db_session, feed, classifier))
    tick(db_session, account, feed, at(days=2))
    first = {row["setup_id"]: row["score"] for row in signals_of(db_session, account)}
    asked: list[str] = []

    def spying(model: Any, signals: Sequence[Signal]) -> Any:
        asked.extend(signal.setup.setup_id for signal in signals)
        return score_signals(model, signals)

    monkeypatch.setattr(paper_tick, "score_signals", spying)

    result = tick(db_session, account, feed, at(days=4))

    assert result.outcome is TickOutcome.ADVANCED
    later = {row["setup_id"]: row["score"] for row in signals_of(db_session, account)}
    assert len(later) > len(first) > 5
    assert asked and set(asked).isdisjoint(first), "已經記錄過的 Setup 不應該再被評分"
    assert set(asked) == set(later) - set(first)
    assert {setup_id: later[setup_id] for setup_id in first} == first


def test_model_warnings_are_shown_on_the_account(
    db_session: Session, feed: ReplayFeed, classifier: ModelRecord
) -> None:
    account = start_with(db_session, classifier, 0.5)

    tick(db_session, account, feed, at(days=1))

    db_session.refresh(account)
    (loaded,) = load_models(db_session, spec_of(db_session, account, at(days=1)))
    assert loaded.warnings, "隨機走勢上訓練的模型應該帶著提醒（例如沒有通過啟用門檻）"
    assert account.warnings is not None
    for warning in loaded.warnings:
        assert warning.replace("回測", "模擬交易") in account.warnings
    assert not any("回測" in warning for warning in account.warnings)


def test_model_that_can_no_longer_be_loaded_pauses_the_account_and_is_reported(
    db_session: Session, feed: ReplayFeed, classifier: ModelRecord
) -> None:
    account = start_with(db_session, classifier, 0.5)
    tick(db_session, account, feed, at(days=1))
    before = signals_of(db_session, account)
    db_session.execute(delete(ModelArtifact).where(ModelArtifact.model_id == classifier.id))
    db_session.commit()

    result = tick(db_session, account, feed, at(days=2))

    assert result.outcome is TickOutcome.ERROR
    db_session.refresh(account)
    assert (account.status, account.as_of) == (PaperStatus.RUNNING, at(days=1))
    assert account.error_message is not None and "沒有模型檔" in account.error_message
    assert account.consecutive_failures == 1
    assert signals_of(db_session, account) == before
