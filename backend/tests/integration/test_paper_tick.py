"""模擬交易的一次處理：更新行情 → 算出可以處理到哪一刻 → 重算 → 確認歷史沒有變 → 寫入。

市場資料是固定種子的隨機走勢（見 `tests/fixtures/paper_db.py`），所以這裡檢查的是機制：
帳戶裡的內容與直接用同一段行情算出來的一致、分幾次處理與一次處理到底的結果相同、
停止之後與同一段範圍的回測相同、資料來源出問題或歷史被改動時如實反映——
不是策略本身賺不賺錢。
"""

import json
import uuid
from datetime import datetime, timedelta
from typing import Any

import pytest
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.models import (
    MarketCandle,
    StrategyVersion,
    TradingAccount,
    TradingEquityPoint,
    TradingOrder,
    TradingPosition,
    TradingSignal,
    TradingSymbol,
    TradingTransaction,
)
from app.modules.backtesting.config import BACKTEST_VERSION, AccountConfig
from app.modules.backtesting.types import ExitReason
from app.modules.market_data.types import FundingRate
from app.modules.paper_trading.ledger import SESSION_END
from app.modules.risk_management.limits import RiskLimits
from app.modules.risk_management.sizing import SizingConfig
from app.services.paper_sessions import (
    PaperAlreadyTickingError,
    PaperSessionNotFoundError,
    PaperStatus,
    StopReason,
)
from app.services.paper_tick import INTERNAL_ERROR_MESSAGE, TickOutcome
from tests.fixtures.backtest_db import make_backtest_spec, pipeline_result
from tests.fixtures.dataset_db import H1
from tests.fixtures.job_locks import held_by_a_worker
from tests.fixtures.paper_db import (
    BTC,
    ETH,
    M5,
    T0,
    ReplayFeed,
    assert_matches,
    at,
    expected,
    seed_market,
    spec_of,
    start_session,
    stored,
    tick,
    with_gap,
)

pytestmark = pytest.mark.integration

TOLERANCE = 1e-9
STARTED = T0 + timedelta(minutes=5)


@pytest.fixture
def market(db_session: Session, settings: Settings) -> tuple[list[TradingSymbol], ReplayFeed]:
    return seed_market(db_session, settings)


@pytest.fixture
def feed(market: tuple[list[TradingSymbol], ReplayFeed]) -> ReplayFeed:
    return market[1]


def refreshed(session: Session, account: TradingAccount) -> TradingAccount:
    session.refresh(account)
    return account


# ---- 處理到資料完整的那一刻 ----
def test_first_tick_processes_every_bar_closed_since_the_session_started(
    db_session: Session, feed: ReplayFeed
) -> None:
    account = start_session(db_session)

    result = tick(db_session, account, feed, at(days=3, minutes=7))

    assert (result.outcome, result.as_of) == (TickOutcome.ADVANCED, at(days=3, minutes=5))
    account = refreshed(db_session, account)
    assert (account.status, account.started_at, account.as_of) == (
        PaperStatus.RUNNING,
        STARTED,
        at(days=3, minutes=5),
    )
    simulation, ledger = expected(db_session, account, feed, at(days=3, minutes=5))
    assert simulation.result.trades, "這段行情應該要有交易，否則沒有檢查到任何東西"
    assert_matches(stored(db_session, account), ledger)
    assert (account.balance, account.equity) == (simulation.balance, simulation.equity)
    assert account.history_checksum == ledger.checksum()
    assert (account.ticks, account.consecutive_failures, account.error_message) == (1, 0, None)
    assert account.last_advanced_at == at(days=3, minutes=7)


def test_missing_funding_is_only_reported_once_a_settlement_was_actually_due(
    db_session: Session, feed: ReplayFeed
) -> None:
    # 資金費率每 8 小時結算一次：開始之後的前幾個小時本來就沒有結算，那不是缺資料
    account = start_session(db_session)

    tick(db_session, account, feed, at(minutes=22))

    account = refreshed(db_session, account)
    assert account.as_of == at(minutes=20)
    assert not [warning for warning in account.warnings or [] if "資金費率" in warning]

    # 過了第一次結算之後也一樣：那一筆結算在資料庫裡
    tick(db_session, account, feed, at(hours=8, minutes=12))

    account = refreshed(db_session, account)
    assert account.as_of == at(hours=8, minutes=10)
    assert not [warning for warning in account.warnings or [] if "資金費率" in warning]


def test_account_snapshot_and_performance_describe_the_same_moment(
    db_session: Session, feed: ReplayFeed
) -> None:
    account = start_session(db_session)

    tick(db_session, account, feed, at(days=3))

    account = refreshed(db_session, account)
    simulation, ledger = expected(db_session, account, feed, at(days=3))
    snapshot, performance = account.snapshot, account.performance
    assert snapshot is not None and performance is not None
    assert snapshot["as_of"] == at(days=3).isoformat()
    assert (snapshot["balance"], snapshot["equity"]) == (simulation.balance, simulation.equity)
    assert snapshot["closed_positions"] == len(simulation.result.trades) == performance["trades"]
    assert snapshot["open_positions"] == len(simulation.open_positions)
    assert performance["costs_included"] is True
    assert "回測" not in json.dumps(performance, ensure_ascii=False)  # 原因與提醒都是模擬交易的說法
    total = sum(row["amount"] for row in ledger.transactions)
    assert account.balance == pytest.approx(account.initial_equity + total, abs=TOLERANCE)
    assert account.source_data is not None
    assert account.source_data["end"] == at(days=3).isoformat()


def test_performance_values_open_positions_the_same_way_the_account_does(
    db_session: Session, feed: ReplayFeed
) -> None:
    # 還持有部位時，績效的期末權益、淨損益與報酬率要含未實現損益：
    # 只算餘額的話，浮虧中的帳戶在績效報告裡看起來沒有虧損，也與帳戶總覽的數字對不起來
    account = start_session(db_session)
    moment = moment_with_an_open_position(db_session, account, feed)

    tick(db_session, account, feed, moment)

    account = refreshed(db_session, account)
    performance = account.performance
    assert performance is not None and account.equity != account.balance
    assert performance["final_equity"] == account.equity
    assert performance["net_profit"] == pytest.approx(account.equity - account.initial_equity)
    closed = sum(
        row["net_pnl"] for row in stored(db_session, account)["positions"] if row["net_pnl"]
    )
    assert performance["closed_net_profit"] == pytest.approx(closed)
    assert performance["total_return_pct"] == pytest.approx(
        (account.equity / account.initial_equity - 1) * 100
    )


def test_account_holding_its_first_position_is_not_reported_as_having_no_trades(
    db_session: Session, feed: ReplayFeed
) -> None:
    # 第一個部位還沒出場時權益已經在變動：報告要說「沒有已經出場的交易」，不是「沒有任何交易」
    # 從中午開始：這段行情裡，中午之後的第一筆交易持有超過一根 K 線
    account = start_session(db_session, now=at(hours=12, minutes=2))
    whole = expected(db_session, account, feed, at(hours=150))[0]
    moment = min(trade.entry_time for trade in whole.result.trades)
    held = expected(db_session, account, feed, moment)[0]
    assert held.open_positions and not held.result.trades

    tick(db_session, account, feed, moment)

    performance = refreshed(db_session, account).performance
    assert performance is not None and performance["trades"] == 0
    assert performance["warnings"] == [
        "這次模擬交易沒有任何已經出場的交易："
        "以交易計算的績效指標（勝率、獲利因子、平均 R 等）都沒有意義。"
    ]
    assert performance["unavailable"]["win_rate"] == "沒有已經出場的交易"
    assert performance["net_profit"] != 0


def test_ticking_step_by_step_gives_the_same_account_as_one_tick_to_the_end(
    db_session: Session, feed: ReplayFeed
) -> None:
    stepwise = start_session(db_session, name="stepwise")
    at_once = start_session(db_session, name="at-once")
    moments = [at(hours=hours) for hours in (0.5, 7, 26, 51.25, 80, 110.1, 144)]

    for moment in moments:
        assert tick(db_session, stepwise, feed, moment).outcome is TickOutcome.ADVANCED
    tick(db_session, at_once, feed, moments[-1])

    first, second = stored(db_session, stepwise), stored(db_session, at_once)
    assert len(first["positions"]) > 5 and len(first["signals"]) > 20
    assert first == second
    stepwise, at_once = refreshed(db_session, stepwise), refreshed(db_session, at_once)
    assert stepwise.history_checksum == at_once.history_checksum
    assert (stepwise.balance, stepwise.equity) == (at_once.balance, at_once.equity)
    assert (stepwise.snapshot, stepwise.performance) == (at_once.snapshot, at_once.performance)
    assert (stepwise.ticks, at_once.ticks) == (len(moments), 1)


def test_nothing_happens_when_no_new_bar_has_closed(db_session: Session, feed: ReplayFeed) -> None:
    account = start_session(db_session)
    tick(db_session, account, feed, at(days=1, minutes=1))
    before = stored(db_session, account)
    checksum = refreshed(db_session, account).history_checksum
    feed.requests.clear()

    result = tick(db_session, account, feed, at(days=1, minutes=4))

    assert (result.outcome, result.as_of) == (TickOutcome.WAITING, at(days=1))
    assert feed.requests == [], "下一根還沒到收盤時間，不應該向資料來源要資料"
    account = refreshed(db_session, account)
    assert (account.ticks, account.history_checksum) == (2, checksum)
    assert account.last_tick_at == at(days=1, minutes=4)
    assert account.last_advanced_at == at(days=1, minutes=1)
    assert stored(db_session, account) == before


def test_session_waits_until_its_first_bar_has_closed(
    db_session: Session, feed: ReplayFeed
) -> None:
    account = start_session(db_session)

    result = tick(db_session, account, feed, T0 + timedelta(minutes=9))

    assert (result.outcome, result.as_of) == (TickOutcome.WAITING, None)
    account = refreshed(db_session, account)
    assert (account.as_of, account.history_checksum, account.snapshot) == (None, None, None)
    assert all(rows == [] for rows in stored(db_session, account).values())


def test_bar_that_is_still_forming_is_never_used(db_session: Session, feed: ReplayFeed) -> None:
    account = start_session(db_session)

    tick(db_session, account, feed, at(days=2, minutes=3))

    account = refreshed(db_session, account)
    assert account.as_of == at(days=2)
    forming = db_session.scalars(
        select(MarketCandle).where(
            MarketCandle.timeframe == M5.value, MarketCandle.open_time == at(days=2)
        )
    ).one()
    assert forming.is_closed is False
    _, ledger = expected(db_session, account, feed, at(days=2))
    assert_matches(stored(db_session, account), ledger)
    assert (forming.high, forming.low, forming.close) == (forming.open,) * 3
    # 那一根收盤之後才被處理，用的是收盤的價格
    tick(db_session, account, feed, at(days=2, minutes=5))
    db_session.refresh(forming)
    final = next(bar for bar in feed.series[BTC][M5] if bar.open_time == at(days=2))
    assert forming.is_closed is True
    assert (forming.high, forming.low, forming.close) == (final.high, final.low, final.close)
    _, later = expected(db_session, account, feed, at(days=2, minutes=5))
    assert_matches(stored(db_session, account), later)
    assert later.equity[-1]["time"] == at(days=2, minutes=5)


# ---- 資料還沒到 ----
def test_session_does_not_pass_a_larger_timeframe_bar_that_has_not_arrived(
    db_session: Session, feed: ReplayFeed
) -> None:
    account = start_session(db_session)
    hourly = next(timeframe for timeframe in feed.series[BTC] if timeframe.value == "1H")
    feed.withheld[hourly] = at(days=1)

    result = tick(db_session, account, feed, at(days=1, hours=2, minutes=20))

    # 1H 在第 1 天 01:00 收盤的那一根還沒到：只能處理到 00:55
    assert result.as_of == at(days=1, minutes=55)
    account = refreshed(db_session, account)
    assert account.waiting_for is not None
    assert account.waiting_for.startswith(f"等待 {BTC} 1H 在 ")
    _, ledger = expected(db_session, account, feed, at(days=1, minutes=55))
    assert_matches(stored(db_session, account), ledger)

    feed.withheld.clear()
    tick(db_session, account, feed, at(days=1, hours=2, minutes=21))
    assert refreshed(db_session, account).as_of == at(days=1, hours=2, minutes=20)
    assert account.waiting_for is None


def test_session_does_not_pass_a_funding_settlement_that_has_not_arrived(
    db_session: Session, feed: ReplayFeed
) -> None:
    account = start_session(db_session)
    feed.funding_until = at(hours=8)

    result = tick(db_session, account, feed, at(hours=17))

    # 16:00 的結算紀錄還沒到：只能處理到 15:55
    assert result.as_of == at(hours=15, minutes=55)
    waiting = refreshed(db_session, account).waiting_for
    assert waiting is not None and waiting.startswith(f"等待 {BTC} 在 ")
    assert "結算的資金費率" in waiting


def test_data_source_outage_keeps_the_session_running_and_is_reported(
    db_session: Session, feed: ReplayFeed
) -> None:
    account = start_session(db_session)
    tick(db_session, account, feed, at(days=1))
    before = stored(db_session, account)
    feed.is_down = True

    result = tick(db_session, account, feed, at(days=1, hours=3))

    assert result.outcome is TickOutcome.WAITING
    account = refreshed(db_session, account)
    assert (account.status, account.as_of) == (PaperStatus.RUNNING, at(days=1))
    assert account.error_message == "更新行情失敗：模擬連線中斷"
    assert account.consecutive_failures == 0  # 行情來源連不上不算處理失敗
    assert stored(db_session, account) == before

    feed.is_down = False
    recovered = tick(db_session, account, feed, at(days=1, hours=3, minutes=1))
    assert (recovered.outcome, recovered.as_of) == (TickOutcome.ADVANCED, at(days=1, hours=3))
    account = refreshed(db_session, account)
    assert (account.error_message, account.consecutive_failures) == (None, 0)


def test_data_source_outage_never_counts_towards_the_failure_limit(
    db_session: Session, feed: ReplayFeed
) -> None:
    account = start_session(db_session)
    tick(db_session, account, feed, at(days=1))
    feed.is_down = True

    outcomes = [
        tick(db_session, account, feed, at(days=1, hours=index), max_consecutive_failures=2).outcome
        for index in range(1, 5)
    ]

    assert outcomes == [TickOutcome.WAITING] * 4
    account = refreshed(db_session, account)
    assert (account.status, account.consecutive_failures) == (PaperStatus.RUNNING, 0)


def test_session_waits_at_a_funding_settlement_the_source_gets_wrong(
    db_session: Session, feed: ReplayFeed
) -> None:
    class Broken(ReplayFeed):
        """16:00 那一次結算的費率不是有限的數值。"""

        def fetch_funding_rates(
            self, symbol: str, *, end: datetime | None, limit: int
        ) -> list[FundingRate]:
            rates = super().fetch_funding_rates(symbol, end=end, limit=limit)
            return [
                (
                    FundingRate(r.funding_time, float("nan"), None)
                    if r.funding_time == at(hours=16)
                    else r
                )
                for r in rates
            ]

    account = start_session(db_session)

    result = tick(db_session, account, Broken(feed.series), at(days=1))

    # 壞掉的那一次結算沒有存下來，它之後的也沒有：帳戶停在它之前，並說明原因
    assert result.as_of == at(hours=15, minutes=55)
    account = refreshed(db_session, account)
    assert account.status == PaperStatus.RUNNING
    assert account.error_message is not None and "資金費率不合理" in account.error_message
    assert account.waiting_for is not None and "結算的資金費率" in account.waiting_for


def test_far_behind_feed_catches_up_over_several_ticks(
    db_session: Session, feed: ReplayFeed
) -> None:
    account = start_session(db_session)

    # 每個序列一次只補 2 段（每段 100 根）：5 分鐘 K 線落後 3 天，要分幾次補
    first = tick(db_session, account, feed, at(days=3), feed_max_pages=2)
    assert first.as_of is not None and first.as_of < at(days=1)
    results = [tick(db_session, account, feed, at(days=3), feed_max_pages=2) for _ in range(4)]

    assert results[-1].as_of == at(days=3)
    _, ledger = expected(db_session, account, feed, at(days=3))
    assert_matches(stored(db_session, account), ledger)


# ---- 停止 ----
def request_stop(session: Session, account: TradingAccount) -> None:
    account.status = PaperStatus.STOPPING.value
    session.commit()


def moment_with_an_open_position(
    session: Session, account: TradingAccount, feed: ReplayFeed
) -> datetime:
    """帳戶在這一刻還有部位：在這裡停止才看得到強制平倉。"""
    return next(
        at(hours=hours)
        for hours in range(24, 150)
        if expected(session, account, feed, at(hours=hours))[0].open_positions
    )


def test_stopping_closes_positions_and_cancels_orders_at_the_last_processed_bar(
    db_session: Session, feed: ReplayFeed
) -> None:
    account = start_session(db_session)
    moment = moment_with_an_open_position(db_session, account, feed)
    tick(db_session, account, feed, moment)
    request_stop(db_session, account)

    result = tick(db_session, account, feed, moment + timedelta(minutes=2))

    assert (result.outcome, result.as_of) == (TickOutcome.STOPPED, moment)
    account = refreshed(db_session, account)
    assert (account.status, account.stop_reason) == (PaperStatus.STOPPED, StopReason.REQUESTED)
    assert account.stopped_at == moment + timedelta(minutes=2)
    closed, ledger = expected(db_session, account, feed, moment, is_final=True)
    found = stored(db_session, account)
    assert_matches(found, ledger)
    assert all(row["status"] == "closed" for row in found["positions"])
    assert found["positions"][-1]["exit_reason"] == SESSION_END
    assert all(row["status"] != "pending" for row in found["orders"])
    assert account.equity == account.balance == closed.balance
    assert account.snapshot is not None and account.snapshot["open_positions"] == 0


def test_orders_cancelled_by_stopping_are_called_session_end_in_the_performance_too(
    db_session: Session, feed: ReplayFeed
) -> None:
    account = start_session(db_session)
    moment = next(
        at(hours=hours)
        for hours in range(24, 150)
        if expected(db_session, account, feed, at(hours=hours))[0].pending_orders
    )
    tick(db_session, account, feed, moment)
    request_stop(db_session, account)

    tick(db_session, account, feed, moment + timedelta(minutes=2))

    account = refreshed(db_session, account)
    found = stored(db_session, account)
    cancelled = sum(1 for row in found["orders"] if row["status"] == SESSION_END)
    assert cancelled > 0
    assert account.performance is not None
    assert account.performance["orders"][SESSION_END] == cancelled
    assert "end_of_backtest" not in json.dumps(account.performance)


def without_bar(feed: ReplayFeed, closes_at: datetime) -> ReplayFeed:
    """同一份行情，但交易所沒有在 `closes_at` 收盤的那一根 5 分鐘 K 線。"""
    bars = [bar for bar in feed.series[BTC][M5] if bar.close_time != closes_at]
    assert len(bars) == len(feed.series[BTC][M5]) - 1
    return ReplayFeed({BTC: {**feed.series[BTC], M5: bars}})


def test_stopping_closes_everything_even_when_no_bar_closed_at_the_last_processed_moment(
    db_session: Session, feed: ReplayFeed
) -> None:
    # 資料完整到 `moment`，但在那一刻收盤的 5 分鐘 K 線缺漏：最後一個事件比 `moment` 早。
    # 停止時的平倉必須記在 `moment`，資料庫裡不可以留下還開著的部位
    account = start_session(db_session)
    moment, gapped = next(
        (candidate, trial)
        for candidate in (at(hours=hours, minutes=55) for hours in range(24, 150))
        for trial in [without_bar(feed, candidate)]
        if expected(db_session, account, trial, candidate)[0].open_positions
    )
    gapped.withheld[H1] = moment  # 下一根 1 小時 K 線還沒到：資料只完整到 `moment`
    now = moment + timedelta(minutes=6)
    first = tick(db_session, account, gapped, now)
    assert (first.outcome, first.as_of) == (TickOutcome.ADVANCED, moment)
    request_stop(db_session, account)

    result = tick(db_session, account, gapped, now + timedelta(minutes=1))

    assert (result.outcome, result.as_of) == (TickOutcome.STOPPED, moment)
    account = refreshed(db_session, account)
    closed, ledger = expected(db_session, account, gapped, moment, is_final=True)
    found = stored(db_session, account)
    assert_matches(found, ledger)
    assert all(row["status"] == "closed" for row in found["positions"])
    assert found["positions"][-1]["exit_time"] == moment
    assert all(row["status"] != "pending" for row in found["orders"])
    paid = sum(row["amount"] for row in found["transactions"])
    assert paid == pytest.approx(account.balance - account.initial_equity, abs=TOLERANCE)
    assert account.balance == closed.balance


def test_stopped_session_has_the_trades_and_equity_of_a_backtest_of_the_same_range(
    db_session: Session, market: tuple[list[TradingSymbol], ReplayFeed]
) -> None:
    symbols, feed = market
    account = start_session(db_session)
    end = moment_with_an_open_position(db_session, account, feed)
    for moment in (end - timedelta(hours=20), end - timedelta(hours=7, minutes=35), end):
        tick(db_session, account, feed, moment)
    request_stop(db_session, account)
    tick(db_session, account, feed, end + timedelta(minutes=1))

    backtest = pipeline_result(db_session, spec_of(db_session, account, end), symbols)

    assert backtest.trades[-1].exit_reason is ExitReason.END_OF_BACKTEST
    positions = stored(db_session, account)["positions"]
    assert [(row["setup_id"], row["sequence"]) for row in positions if row["sequence"]] == [
        (trade.setup_id, trade.sequence)
        for trade in sorted(backtest.trades, key=lambda trade: (trade.entry_time, trade.setup_id))
    ]
    by_setup = {row["setup_id"]: row for row in positions}
    for trade in backtest.trades:
        row = by_setup[trade.setup_id]
        assert (row["entry_price"], row["exit_price"], row["net_pnl"], row["fees"]) == (
            trade.entry_price,
            trade.exit_price,
            trade.net_pnl,
            trade.fees,
        )
    equity = stored(db_session, account)["equity"]
    assert [(row["time"], row["balance"], row["equity"]) for row in equity] == [
        (point.time, point.balance, point.equity) for point in backtest.equity
    ]
    assert refreshed(db_session, account).balance == backtest.final_balance


def test_session_stopped_before_its_first_bar_ends_with_nothing_recorded(
    db_session: Session, feed: ReplayFeed
) -> None:
    account = start_session(db_session)
    request_stop(db_session, account)

    result = tick(db_session, account, feed, T0 + timedelta(minutes=3))

    assert result.outcome is TickOutcome.STOPPED
    account = refreshed(db_session, account)
    assert (account.status, account.stop_reason, account.as_of) == (
        PaperStatus.STOPPED,
        StopReason.REQUESTED,
        None,
    )
    assert account.balance == account.equity == account.initial_equity
    assert all(rows == [] for rows in stored(db_session, account).values())


def test_session_stops_by_itself_when_it_reaches_its_time_limit(
    db_session: Session, feed: ReplayFeed
) -> None:
    account = start_session(db_session, max_days=2)

    result = tick(db_session, account, feed, at(days=3))

    limit = STARTED + timedelta(days=2)
    assert (result.outcome, result.as_of) == (TickOutcome.STOPPED, limit)
    account = refreshed(db_session, account)
    assert (account.status, account.stop_reason) == (PaperStatus.STOPPED, StopReason.EXPIRED)
    _, ledger = expected(db_session, account, feed, limit, is_final=True)
    assert_matches(stored(db_session, account), ledger)


def test_account_that_loses_everything_is_stopped_as_depleted(
    db_session: Session, feed: ReplayFeed
) -> None:
    # 每筆押上 10% 的權益（部位大到把保證金用滿）；進場後的下一根跳空到對部位最不利的價位
    spec = make_backtest_spec(
        account=AccountConfig(sizing=SizingConfig(risk_pct=10.0)),
        risk=RiskLimits(max_correlated_risk_pct=None),
    )
    account = start_session(db_session, spec=spec)
    _, calm = expected(db_session, account, feed, at(days=6))
    first = next(
        row
        for row in calm.positions
        if (row["exit_time"] or at(days=6)) - row["entry_time"] >= timedelta(minutes=15)
    )
    wipeout = first["entry_price"] * (0.05 if first["direction"] == "long" else 3.0)
    gapped = with_gap(feed, BTC, first["entry_time"], round(wipeout, 2))

    result = tick(db_session, account, gapped, at(days=6))

    depleted_at = first["entry_time"] + M5.delta
    assert result.outcome is TickOutcome.STOPPED
    account = refreshed(db_session, account)
    assert (account.status, account.stop_reason) == (PaperStatus.STOPPED, StopReason.DEPLETED)
    assert account.equity == account.balance < 0  # 沒有強平機制：虧損可以超過全部資金
    assert account.performance is not None
    assert account.performance["depleted_at"] == depleted_at.isoformat()
    simulation, ledger = expected(db_session, account, gapped, at(days=6))
    assert simulation.result.depleted_at == depleted_at
    found = stored(db_session, account)
    assert_matches(found, ledger)
    assert all(row["status"] == "closed" for row in found["positions"])
    assert all(row["status"] != "pending" for row in found["orders"])
    assert found["equity"][-1]["time"] == depleted_at


def test_finished_session_is_left_alone(db_session: Session, feed: ReplayFeed) -> None:
    account = start_session(db_session)
    tick(db_session, account, feed, at(days=1))
    request_stop(db_session, account)
    tick(db_session, account, feed, at(days=1, minutes=1))
    before = stored(db_session, account)
    ticks = refreshed(db_session, account).ticks
    feed.requests.clear()

    result = tick(db_session, account, feed, at(days=4))

    assert result.outcome is TickOutcome.SKIPPED
    assert feed.requests == []
    assert refreshed(db_session, account).ticks == ticks
    assert stored(db_session, account) == before


# ---- 歷史不可以被改寫 ----
def _revise_a_candle_that_mattered(session: Session, account: TradingAccount) -> datetime:
    """把一根「當時持有部位」的 5 分鐘 K 線的收盤價改掉；回傳那一根的收盤時間。"""
    points = stored(session, account)["equity"]
    held = next(row["time"] for row in points if row["equity"] != row["balance"])
    candle = session.scalars(
        select(MarketCandle).where(
            MarketCandle.timeframe == M5.value, MarketCandle.open_time == held - M5.delta
        )
    ).one()
    target = candle.high if candle.close != candle.high else candle.low
    session.execute(
        update(MarketCandle)
        .where(
            MarketCandle.symbol_id == candle.symbol_id,
            MarketCandle.timeframe == M5.value,
            MarketCandle.open_time == candle.open_time,
        )
        .values(close=target)
    )
    session.commit()
    return held


def test_session_fails_instead_of_rewriting_history_when_past_data_changes(
    db_session: Session, feed: ReplayFeed
) -> None:
    account = start_session(db_session)
    tick(db_session, account, feed, at(days=3))
    before = stored(db_session, account)
    recorded = refreshed(db_session, account)
    checksum, balance, as_of = recorded.history_checksum, recorded.balance, recorded.as_of
    _revise_a_candle_that_mattered(db_session, account)

    result = tick(db_session, account, feed, at(days=3, hours=1))

    assert result.outcome is TickOutcome.FAILED
    account = refreshed(db_session, account)
    assert account.status == PaperStatus.FAILED
    assert account.error_message is not None
    assert "與已經記錄的歷史不一致" in account.error_message
    assert (account.history_checksum, account.balance, account.as_of) == (checksum, balance, as_of)
    assert stored(db_session, account) == before
    assert account.stopped_at == at(days=3, hours=1)


def test_failed_session_is_not_processed_again(db_session: Session, feed: ReplayFeed) -> None:
    account = start_session(db_session)
    tick(db_session, account, feed, at(days=3))
    _revise_a_candle_that_mattered(db_session, account)
    tick(db_session, account, feed, at(days=3, hours=1))

    result = tick(db_session, account, feed, at(days=4))

    assert result.outcome is TickOutcome.SKIPPED


def test_session_whose_strategy_was_saved_by_another_engine_version_fails(
    db_session: Session, feed: ReplayFeed
) -> None:
    account = start_session(db_session)
    version = db_session.get(StrategyVersion, account.strategy_version_id)
    assert version is not None
    version.spec = {**version.spec, "versions": {**version.spec["versions"], "backtest": "0.9.0"}}
    db_session.commit()

    result = tick(db_session, account, feed, at(days=1))

    assert result.outcome is TickOutcome.FAILED
    account = refreshed(db_session, account)
    assert account.status == PaperStatus.FAILED
    assert account.error_message is not None
    assert f"目前是 {BACKTEST_VERSION}" in account.error_message
    assert all(rows == [] for rows in stored(db_session, account).values())


# ---- 這一次沒有成功 ----
def test_problem_the_user_can_fix_is_reported_and_retried_next_time(
    db_session: Session, market: tuple[list[TradingSymbol], ReplayFeed]
) -> None:
    symbols, feed = market
    account = start_session(db_session)
    symbols[0].tick_size = None
    db_session.commit()

    result = tick(db_session, account, feed, at(days=1))

    assert result.outcome is TickOutcome.ERROR
    account = refreshed(db_session, account)
    assert (account.status, account.as_of, account.ticks) == (PaperStatus.RUNNING, None, 1)
    assert account.error_message is not None and "尚未同步合約規格" in account.error_message
    assert account.consecutive_failures == 1

    symbols[0].tick_size = 0.01
    db_session.commit()
    assert tick(db_session, account, feed, at(days=1, minutes=1)).outcome is TickOutcome.ADVANCED
    account = refreshed(db_session, account)
    assert (account.error_message, account.consecutive_failures) == (None, 0)


def test_session_that_keeps_failing_is_marked_failed_instead_of_holding_its_slot_forever(
    db_session: Session, market: tuple[list[TradingSymbol], ReplayFeed]
) -> None:
    symbols, feed = market
    account = start_session(db_session)
    symbols[0].tick_size = None
    db_session.commit()

    results = [
        tick(db_session, account, feed, at(days=1, minutes=index), max_consecutive_failures=3)
        for index in range(3)
    ]

    assert [result.outcome for result in results] == [
        TickOutcome.ERROR,
        TickOutcome.ERROR,
        TickOutcome.FAILED,
    ]
    account = refreshed(db_session, account)
    assert (account.status, account.consecutive_failures) == (PaperStatus.FAILED, 3)
    assert account.stopped_at == at(days=1, minutes=2)
    assert account.error_message is not None
    assert "連續 3 次處理失敗" in account.error_message
    assert "尚未同步合約規格" in account.error_message  # 最後一次失敗的原因也留著
    later = tick(db_session, account, feed, at(days=1, minutes=3))
    assert later.outcome is TickOutcome.SKIPPED


def test_stop_request_that_cannot_be_completed_ends_as_failed_after_a_few_attempts(
    db_session: Session, market: tuple[list[TradingSymbol], ReplayFeed]
) -> None:
    # 要求停止之後每一次重算都失敗：不可以永遠停在 stopping，佔著名額與名稱
    symbols, feed = market
    account = start_session(db_session)
    assert tick(db_session, account, feed, at(days=1)).outcome is TickOutcome.ADVANCED
    before = stored(db_session, account)
    symbols[0].tick_size = None
    request_stop(db_session, account)

    outcomes = [
        tick(db_session, account, feed, at(days=1, minutes=index)).outcome for index in range(1, 4)
    ]

    assert outcomes == [TickOutcome.ERROR, TickOutcome.ERROR, TickOutcome.FAILED]
    account = refreshed(db_session, account)
    assert (account.status, account.stop_reason) == (PaperStatus.FAILED, None)
    assert account.error_message is not None and "沒有完成" in account.error_message
    assert stored(db_session, account) == before  # 已經記錄的內容保持原樣


def test_session_past_its_time_limit_that_keeps_failing_ends_as_failed_after_a_few_attempts(
    db_session: Session, market: tuple[list[TradingSymbol], ReplayFeed]
) -> None:
    symbols, feed = market
    account = start_session(db_session, max_days=2)
    assert tick(db_session, account, feed, at(days=1)).outcome is TickOutcome.ADVANCED
    symbols[0].tick_size = None
    db_session.commit()

    outcomes = [
        tick(db_session, account, feed, at(days=3, minutes=index)).outcome for index in range(3)
    ]

    assert outcomes == [TickOutcome.ERROR, TickOutcome.ERROR, TickOutcome.FAILED]
    account = refreshed(db_session, account)
    assert account.status == PaperStatus.FAILED
    assert account.error_message is not None and "沒有完成" in account.error_message


def test_unexpected_error_leaves_nothing_half_written_and_hides_the_details(
    db_session: Session, feed: ReplayFeed, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.services import paper_tick

    account = start_session(db_session)
    tick(db_session, account, feed, at(days=1))
    before = stored(db_session, account)
    checksum = refreshed(db_session, account).history_checksum

    def explode(*args: Any, **kwargs: Any) -> None:
        raise RuntimeError("password=hunter2 host=db.internal")

    monkeypatch.setattr(paper_tick, "account_snapshot", explode)

    result = tick(db_session, account, feed, at(days=2))

    assert result.outcome is TickOutcome.ERROR
    account = refreshed(db_session, account)
    assert account.error_message == f"RuntimeError：{INTERNAL_ERROR_MESSAGE}"
    assert (account.status, account.as_of, account.history_checksum) == (
        PaperStatus.RUNNING,
        at(days=1),
        checksum,
    )
    assert stored(db_session, account) == before


# ---- 同時只有一個執行者 ----
def test_session_being_processed_by_another_worker_is_not_touched(
    db_session: Session, feed: ReplayFeed
) -> None:
    account = start_session(db_session)

    with held_by_a_worker(account.id), pytest.raises(PaperAlreadyTickingError):
        tick(db_session, account, feed, at(days=1))

    assert refreshed(db_session, account).ticks == 0


def test_unknown_session_is_reported(db_session: Session, feed: ReplayFeed) -> None:
    missing = TradingAccount(id=uuid.uuid4())

    with pytest.raises(PaperSessionNotFoundError):
        tick(db_session, missing, feed, at(days=1))


# ---- 多個商品 ----
def test_two_symbols_share_one_account(db_session: Session, settings: Settings) -> None:
    _, feed = seed_market(db_session, settings, (BTC, ETH))
    account = start_session(db_session, spec=make_backtest_spec((BTC, ETH)))

    tick(db_session, account, feed, at(days=2))
    tick(db_session, account, feed, at(days=5))

    _, ledger = expected(db_session, account, feed, at(days=5))
    found = stored(db_session, account)
    assert {row["symbol"] for row in found["positions"]} == {BTC, ETH}
    assert_matches(found, ledger)


def test_rows_are_counted_once(db_session: Session, feed: ReplayFeed) -> None:
    account = start_session(db_session)
    for days in (1, 1.5, 2, 2.01, 3):
        tick(db_session, account, feed, at(days=days))

    for model, key in (
        (TradingSignal, TradingSignal.setup_id),
        (TradingOrder, TradingOrder.setup_id),
        (TradingPosition, TradingPosition.setup_id),
        (TradingTransaction, TradingTransaction.sequence),
        (TradingEquityPoint, TradingEquityPoint.time),
    ):
        total, distinct = db_session.execute(
            select(func.count(), func.count(key.distinct())).where(model.account_id == account.id)
        ).one()
        assert total == distinct > 0, model.__tablename__
