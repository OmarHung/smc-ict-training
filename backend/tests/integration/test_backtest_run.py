"""回測的執行：讀取已收盤的市場資料 → 偵測 → 模擬 → 把逐筆交易與績效寫進資料庫。

市場資料是固定種子的隨機走勢（見 `tests/fixtures/dataset_db.py`），所以這裡檢查的是
「存下來的內容與純運算的結果一致」「可以重現」「不會用到未來或未收盤的資料」，
不是策略本身賺不賺錢。
"""

import uuid
from datetime import timedelta
from typing import Any

import pytest
from sqlalchemy import delete, func, select, update
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.jobs import JobStatus
from app.models import (
    BacktestEquityPoint,
    BacktestJob,
    BacktestMetric,
    BacktestResult,
    BacktestTrade,
    FundingRateRecord,
    MarketCandle,
    TradingSymbol,
)
from app.modules.backtesting.config import (
    BACKTEST_VERSION,
    AccountConfig,
    BacktestSpec,
    ExecutionConfig,
)
from app.modules.backtesting.report import DIMENSIONS, result_checksum
from app.repositories.backtests import TradeFilter, trades_stmt
from app.repositories.market_data import find_symbol
from app.services import backtest_api, backtest_run
from app.services.backtest_jobs import (
    BASELINE_VARIANT,
    INTERRUPTED_MESSAGE,
    BacktestAlreadyRunningError,
    BacktestJobError,
    BacktestJobNotFoundError,
    create_backtest_job,
    fail_interrupted_backtests,
)
from app.services.backtest_run import STOPPED_BY_WORKER_MESSAGE, run_backtest
from app.services.backtest_store import OVERALL_DIMENSION
from app.services.bootstrap import ensure_reference_data
from app.services.job_runner import INTERNAL_ERROR_MESSAGE, reopen
from tests.fixtures.backtest_db import (
    FUNDING_INTERVAL,
    MAX_BARS,
    execute,
    give_contract,
    make_backtest_spec,
    new_backtest,
    pipeline_result,
    results_of,
    store_funding,
)
from tests.fixtures.bars import BAR_START
from tests.fixtures.dataset_db import BTC, ETH, M5, RANGE_END, RANGE_START, store_series
from tests.fixtures.job_locks import held_by_a_worker

pytestmark = pytest.mark.integration

RESULT_MODELS = (BacktestResult, BacktestTrade, BacktestEquityPoint, BacktestMetric)
TOLERANCE = 1e-9


class SoftLimit(Exception):
    """假裝是執行環境的「時間到了」。"""


@pytest.fixture
def symbols(db_session: Session, settings: Settings) -> dict[str, TradingSymbol]:
    ensure_reference_data(db_session, settings)
    found = {name: find_symbol(db_session, settings.default_exchange, name) for name in (BTC, ETH)}
    assert all(found.values())
    return found  # type: ignore[return-value]


@pytest.fixture
def bitcoin(db_session: Session, symbols: dict[str, TradingSymbol]) -> TradingSymbol:
    """有合約規格、5m / 15m / 1H K 線與資金費率的 BTC。"""
    symbol = give_contract(db_session, symbols[BTC])
    store_series(db_session, symbol.id)
    store_funding(db_session, symbol.id)
    return symbol


def count(session: Session, model: type[Any]) -> int:
    return session.scalar(select(func.count()).select_from(model)) or 0


def trades_of(session: Session, result: BacktestResult) -> list[BacktestTrade]:
    return list(session.scalars(trades_stmt(result.id, TradeFilter(), with_detail=True)))


def baseline_of(session: Session, job: BacktestJob) -> BacktestResult:
    (result,) = results_of(session, job)
    return result


def assert_no_results(session: Session) -> None:
    for model in RESULT_MODELS:
        assert count(session, model) == 0


def candles(symbol: TradingSymbol, timeframe: str | None = None) -> Any:
    condition = MarketCandle.symbol_id == symbol.id
    return condition if timeframe is None else condition & (MarketCandle.timeframe == timeframe)


# ---- 內容 ----
class TestStoredResults:
    def test_stored_trades_are_exactly_what_the_pure_pipeline_produces(
        self, db_session: Session, bitcoin: TradingSymbol
    ) -> None:
        expected = pipeline_result(db_session, make_backtest_spec(), [bitcoin])

        job = execute(db_session, new_backtest(db_session))

        assert job.status == JobStatus.SUCCEEDED.value
        assert job.error_message is None
        result = baseline_of(db_session, job)
        assert (result.variant, result.is_baseline, result.model_id) == (
            BASELINE_VARIANT,
            True,
            None,
        )
        assert result.comparison is None
        assert result.checksum == result_checksum(expected)
        stored = trades_of(db_session, result)
        assert len(stored) == len(expected.trades) > 0
        assert [
            (t.sequence, t.setup_id, t.entry_time, t.exit_time, t.entry_price, t.exit_price)
            for t in stored
        ] == [
            (t.sequence, t.setup_id, t.entry_time, t.exit_time, t.entry_price, t.exit_price)
            for t in expected.trades
        ]
        assert [(t.contracts, t.net_pnl, t.exit_reason) for t in stored] == [
            (t.contracts, t.net_pnl, t.exit_reason.value) for t in expected.trades
        ]

    def test_summary_is_net_of_costs_and_agrees_with_the_trades(
        self, db_session: Session, bitcoin: TradingSymbol
    ) -> None:
        job = execute(db_session, new_backtest(db_session))

        result = baseline_of(db_session, job)
        stored = trades_of(db_session, result)
        initial = AccountConfig().initial_equity
        assert result.metrics["costs_included"] is True
        assert result.trade_count == len(stored) == result.metrics["trades"]
        assert result.net_profit == pytest.approx(sum(t.net_pnl for t in stored), abs=1e-6)
        assert result.metrics["final_equity"] == pytest.approx(initial + result.net_profit)
        assert result.total_return_pct == pytest.approx(result.net_profit / initial * 100)
        assert result.metrics["fees"] == pytest.approx(sum(t.fees for t in stored))
        for trade in stored:
            assert trade.fees > 0
            assert trade.slippage_cost >= 0
            assert trade.net_pnl == pytest.approx(
                trade.gross_pnl - trade.fees - trade.slippage_cost - trade.funding, abs=TOLERANCE
            )
        # 扣掉成本之後一定比不扣差
        assert result.metrics["total_return_pct"] < result.metrics["total_return_before_costs_pct"]

    def test_every_trade_can_be_traced_back_to_the_setup_that_caused_it(
        self, db_session: Session, bitcoin: TradingSymbol
    ) -> None:
        job = execute(db_session, new_backtest(db_session))

        for trade in trades_of(db_session, baseline_of(db_session, job)):
            setup = trade.setup
            assert setup["setup_id"] == trade.setup_id
            assert setup["definition"] == trade.definition
            assert setup["status"] == "valid"
            assert setup["conditions"]
            # 存下來的是成立當下的 Setup：之後才知道的失效不在裡面
            assert "invalidated_at" not in setup
            assert "invalidation_reason" not in setup
            assert trade.detected_at < trade.entry_time <= trade.exit_time
            assert trade.fills[0]["kind"] == "entry"
            assert sum(fill["contracts"] for fill in trade.fills[1:]) == pytest.approx(
                trade.contracts
            )
            assert trade.scores == {}

    def test_equity_curve_runs_from_the_initial_equity_to_the_final_balance(
        self, db_session: Session, bitcoin: TradingSymbol
    ) -> None:
        job = execute(db_session, new_backtest(db_session))

        result = baseline_of(db_session, job)
        points = list(
            db_session.scalars(
                select(BacktestEquityPoint)
                .where(BacktestEquityPoint.result_id == result.id)
                .order_by(BacktestEquityPoint.time)
            )
        )
        initial = AccountConfig().initial_equity
        assert (points[0].time, points[0].equity, points[0].drawdown_pct) == (
            RANGE_START,
            initial,
            0,
        )
        assert points[-1].time <= RANGE_END
        assert points[-1].balance == pytest.approx(result.metrics["final_equity"])
        assert points[-1].equity == pytest.approx(points[-1].balance)  # 結束時沒有持倉
        assert max(point.drawdown_pct for point in points) == pytest.approx(result.max_drawdown_pct)
        assert all(point.equity_low <= point.equity for point in points)

    def test_group_metrics_cover_every_dimension_and_add_up_to_the_total(
        self, db_session: Session, bitcoin: TradingSymbol
    ) -> None:
        job = execute(db_session, new_backtest(db_session))

        result = baseline_of(db_session, job)
        rows = list(
            db_session.scalars(select(BacktestMetric).where(BacktestMetric.result_id == result.id))
        )
        by_dimension: dict[str, list[BacktestMetric]] = {}
        for row in rows:
            by_dimension.setdefault(row.dimension, []).append(row)
        assert set(by_dimension) == {OVERALL_DIMENSION, *DIMENSIONS}
        (overall,) = by_dimension[OVERALL_DIMENSION]
        assert overall.trades == result.trade_count
        assert overall.net_profit == pytest.approx(result.net_profit, abs=1e-6)
        assert overall.is_small_sample is True
        assert overall.win_rate_low <= overall.win_rate <= overall.win_rate_high
        for dimension in ("direction", "symbol", "definition", "month", "exit_reason"):
            assert sum(row.trades for row in by_dimension[dimension]) == result.trade_count
            assert sum(row.net_profit for row in by_dimension[dimension]) == pytest.approx(
                result.net_profit, abs=1e-6
            )

    def test_dimensions_offered_by_the_api_match_the_ones_that_are_stored(self) -> None:
        stored = (OVERALL_DIMENSION, *DIMENSIONS)

        assert stored == backtest_api.DIMENSIONS

    def test_job_records_which_data_it_used(
        self, db_session: Session, bitcoin: TradingSymbol
    ) -> None:
        job = execute(db_session, new_backtest(db_session))

        assert job.backtest_version == BACKTEST_VERSION
        assert job.stage == "saving"
        assert job.attempts == 1
        assert job.started_at is not None and job.finished_at is not None
        assert len(job.source_data_version or "") == 64
        assert job.warnings == []
        source = job.source_data
        assert source is not None
        assert source["execution_timeframe"] == "5m"
        used = source["symbols"][BTC]
        assert set(used["series"]) == {"5m", "15m", "1H"}
        assert all(len(series["checksum"]) == 64 for series in used["series"].values())
        # 撮合用的 5 分鐘 K 線只讀回測範圍之內的；規則引擎用的從暖機期間讀起
        assert used["series"]["5m"]["first_bar_time"] == RANGE_START.isoformat()
        assert used["series"]["15m"]["first_bar_time"] == BAR_START.isoformat()
        assert used["series"]["5m"]["last_bar_time"] == (RANGE_END - M5.delta).isoformat()
        assert used["funding_rates"]["count"] > 0
        assert used["contract"] == {
            "contract_size": 0.01,
            "tick_size": 0.01,
            "lot_size": 0.01,
            "min_order_size": 0.01,
            "max_leverage": 100.0,
        }
        assert source["bars_processed"][BTC]["15m"] > 0

    def test_two_symbols_are_traded_from_one_account(
        self, db_session: Session, bitcoin: TradingSymbol, symbols: dict[str, TradingSymbol]
    ) -> None:
        ether = give_contract(db_session, symbols[ETH])
        store_series(db_session, ether.id, seed=23)
        store_funding(db_session, ether.id)
        spec = make_backtest_spec((BTC, ETH))

        job = execute(db_session, new_backtest(db_session, spec))

        result = baseline_of(db_session, job)
        traded = {trade.symbol for trade in trades_of(db_session, result)}
        assert traded == {BTC, ETH}
        assert set(job.source_data["symbols"]) == {BTC, ETH}  # type: ignore[index]
        assert result.checksum == result_checksum(
            pipeline_result(db_session, spec, [bitcoin, ether])
        )

    def test_order_sizes_follow_the_contract_specification(
        self, db_session: Session, bitcoin: TradingSymbol
    ) -> None:
        give_contract(db_session, bitcoin, lot_size=5.0, min_order_size=10.0, contract_value=0.1)

        job = execute(db_session, new_backtest(db_session))

        stored = trades_of(db_session, baseline_of(db_session, job))
        assert stored
        for trade in stored:
            assert trade.contracts >= 10.0
            assert trade.contracts % 5.0 == 0
            assert trade.notional == pytest.approx(trade.contracts * 0.1 * trade.entry_price)
            # 價格落在 tick 的格線上（吃單成交的滑價除外，所以看掛單價）
            assert round(trade.stop_loss, 2) == trade.stop_loss
            assert round(trade.take_profit, 2) == trade.take_profit


# ---- 可重現、不使用未來資料 ----
class TestReproducibility:
    def test_same_spec_and_same_data_give_the_same_result(
        self, db_session: Session, bitcoin: TradingSymbol
    ) -> None:
        first = execute(db_session, new_backtest(db_session, name="first"))
        second = execute(db_session, new_backtest(db_session, name="second"))

        assert first.id != second.id
        assert first.spec_fingerprint == second.spec_fingerprint
        assert first.source_data_version == second.source_data_version
        assert baseline_of(db_session, first).checksum == baseline_of(db_session, second).checksum
        assert baseline_of(db_session, first).metrics == baseline_of(db_session, second).metrics

    def test_different_market_data_is_a_different_data_version(
        self, db_session: Session, bitcoin: TradingSymbol
    ) -> None:
        first = execute(db_session, new_backtest(db_session))
        db_session.execute(
            update(MarketCandle)
            .where(candles(bitcoin, "5m"), MarketCandle.open_time == RANGE_START + M5.delta)
            .values(volume=MarketCandle.volume + 1)
        )

        second = execute(db_session, new_backtest(db_session))

        assert second.source_data_version != first.source_data_version
        assert second.spec_fingerprint == first.spec_fingerprint

    def test_different_contract_specification_is_a_different_data_version(
        self, db_session: Session, bitcoin: TradingSymbol
    ) -> None:
        first = execute(db_session, new_backtest(db_session))
        give_contract(db_session, bitcoin, contract_value=0.1)

        second = execute(db_session, new_backtest(db_session))

        assert second.source_data_version != first.source_data_version

    def test_changed_costs_change_the_result_but_not_the_data_version(
        self, db_session: Session, bitcoin: TradingSymbol
    ) -> None:
        cheap = execute(db_session, new_backtest(db_session))
        expensive_spec = make_backtest_spec(
            execution=ExecutionConfig(timeframe=M5, max_holding_bars=48, taker_fee_pct=0.2)
        )

        expensive = execute(db_session, new_backtest(db_session, expensive_spec))

        assert expensive.source_data_version == cheap.source_data_version
        assert expensive.spec_fingerprint != cheap.spec_fingerprint
        assert (
            baseline_of(db_session, expensive).checksum != baseline_of(db_session, cheap).checksum
        )

    def test_nothing_after_the_end_of_the_range_is_read(
        self, db_session: Session, bitcoin: TradingSymbol
    ) -> None:
        end = RANGE_END - timedelta(days=2)
        spec = make_backtest_spec(end=end)
        first = execute(db_session, new_backtest(db_session, spec))
        # 把回測範圍之後的市場整個換掉：價格翻倍、資金費率變成 100 倍
        db_session.execute(
            update(MarketCandle)
            .where(candles(bitcoin), MarketCandle.open_time >= end)
            .values(
                open=MarketCandle.open * 2,
                high=MarketCandle.high * 2,
                low=MarketCandle.low * 2,
                close=MarketCandle.close * 2,
            )
        )
        db_session.execute(
            update(FundingRateRecord)
            .where(FundingRateRecord.symbol_id == bitcoin.id, FundingRateRecord.funding_time > end)
            .values(funding_rate=0.01)
        )

        second = execute(db_session, new_backtest(db_session, spec))

        assert second.source_data_version == first.source_data_version
        assert baseline_of(db_session, second).checksum == baseline_of(db_session, first).checksum
        assert baseline_of(db_session, second).trade_count > 0

    def test_candle_that_closes_after_the_end_is_not_read_even_if_it_opened_before(
        self, db_session: Session, bitcoin: TradingSymbol
    ) -> None:
        # 結束時間在整點過 30 分：那一根 1 小時 K 線在結束之前開盤、之後才收盤
        hour = RANGE_END - timedelta(days=2)
        spec = make_backtest_spec(end=hour + timedelta(minutes=30))
        first = execute(db_session, new_backtest(db_session, spec))
        db_session.execute(
            update(MarketCandle)
            .where(candles(bitcoin, "1H"), MarketCandle.open_time == hour)
            .values(high=MarketCandle.high * 2, close=MarketCandle.close * 2)
        )

        second = execute(db_session, new_backtest(db_session, spec))

        series = first.source_data["symbols"][BTC]["series"]  # type: ignore[index]
        assert series["1H"]["last_bar_time"] == (hour - timedelta(hours=1)).isoformat()
        assert series["15m"]["last_bar_time"] == (hour + timedelta(minutes=15)).isoformat()
        assert second.source_data_version == first.source_data_version
        assert baseline_of(db_session, second).checksum == baseline_of(db_session, first).checksum

    def test_candles_that_have_not_closed_are_treated_as_if_they_did_not_exist(
        self, db_session: Session, bitcoin: TradingSymbol
    ) -> None:
        still_open = MarketCandle.open_time >= RANGE_END - timedelta(hours=6)
        db_session.execute(
            update(MarketCandle).where(candles(bitcoin), still_open).values(is_closed=False)
        )
        with_open_candles = execute(db_session, new_backtest(db_session))
        db_session.execute(delete(MarketCandle).where(candles(bitcoin), still_open))

        without_them = execute(db_session, new_backtest(db_session))

        assert with_open_candles.source_data_version == without_them.source_data_version
        assert (
            baseline_of(db_session, with_open_candles).checksum
            == baseline_of(db_session, without_them).checksum
        )
        last = with_open_candles.source_data["symbols"][BTC]["series"]["5m"]["last_bar_time"]  # type: ignore[index]
        assert last == (RANGE_END - timedelta(hours=6) - M5.delta).isoformat()


# ---- 資金費率 ----
class TestFunding:
    def test_funding_is_charged_only_to_positions_open_at_a_recorded_settlement(
        self, db_session: Session, bitcoin: TradingSymbol
    ) -> None:
        settlements = list(
            db_session.scalars(
                select(FundingRateRecord.funding_time).where(
                    FundingRateRecord.symbol_id == bitcoin.id
                )
            )
        )

        job = execute(db_session, new_backtest(db_session))

        stored = trades_of(db_session, baseline_of(db_session, job))
        charged = [trade for trade in stored if trade.funding != 0]
        assert charged
        for trade in stored:
            # 進場那一根收盤時剛好結算：部位已經存在，要付；出場那一根收盤時結算：已經沒有部位
            held_through = [m for m in settlements if trade.entry_time <= m < trade.exit_time]
            assert (trade.funding != 0) == bool(held_through)
        result = baseline_of(db_session, job)
        assert result.metrics["funding"] == pytest.approx(sum(t.funding for t in stored))
        assert result.metrics["funding_settlements"] >= len(charged)

    def test_settlement_uses_the_realised_rate_when_the_exchange_reported_one(
        self, db_session: Session, bitcoin: TradingSymbol
    ) -> None:
        # 交易所事後回報的實際結算費率可能與結算前公布的不同：收付要照實際的那一個
        published = execute(db_session, new_backtest(db_session))
        db_session.execute(
            update(FundingRateRecord)
            .where(FundingRateRecord.symbol_id == bitcoin.id)
            .values(realized_rate=FundingRateRecord.funding_rate * 3)
        )

        realised = execute(db_session, new_backtest(db_session))

        before = baseline_of(db_session, published).metrics["funding"]
        after = baseline_of(db_session, realised).metrics["funding"]
        assert before != 0
        # 不會剛好是三倍：資金費率改變了權益，之後的部位大小會跟著有一點不同
        assert after == pytest.approx(3 * before, rel=0.05)
        assert published.source_data_version != realised.source_data_version

    def test_missing_funding_data_is_reported_and_never_assumed(
        self, db_session: Session, bitcoin: TradingSymbol
    ) -> None:
        db_session.execute(
            delete(FundingRateRecord).where(FundingRateRecord.symbol_id == bitcoin.id)
        )

        job = execute(db_session, new_backtest(db_session))

        result = baseline_of(db_session, job)
        assert result.metrics["funding_settlements"] == 0
        assert result.metrics["funding"] == 0
        (warning,) = job.warnings or []
        assert f"{BTC} 在回測範圍內沒有資金費率資料" in warning
        assert "不會計入資金費率" in warning

    def test_range_with_no_settlement_due_is_not_reported_as_missing_funding(
        self, db_session: Session, bitcoin: TradingSymbol
    ) -> None:
        # 範圍夾在兩次結算之間：範圍裡沒有資金費率的紀錄，是因為本來就沒有結算
        start = RANGE_START + timedelta(hours=1)
        spec = make_backtest_spec(start=start, end=start + timedelta(hours=6))

        job = execute(db_session, new_backtest(db_session, spec))

        assert not [warning for warning in job.warnings or [] if "資金費率" in warning]

    def test_settlement_that_was_due_but_is_not_stored_is_reported(
        self, db_session: Session, bitcoin: TradingSymbol
    ) -> None:
        # 範圍之前有紀錄、範圍之內卻一筆都沒有：照平常的間隔早就該結算了
        db_session.execute(
            delete(FundingRateRecord).where(
                FundingRateRecord.symbol_id == bitcoin.id,
                FundingRateRecord.funding_time > RANGE_START,
            )
        )

        job = execute(db_session, new_backtest(db_session))

        (warning,) = job.warnings or []
        assert f"{BTC} 在回測範圍內沒有資金費率資料" in warning

    def test_funding_that_starts_late_or_has_holes_is_reported(
        self, db_session: Session, bitcoin: TradingSymbol
    ) -> None:
        first_kept = RANGE_START + timedelta(days=3)
        hole = first_kept + 6 * FUNDING_INTERVAL
        db_session.execute(
            delete(FundingRateRecord).where(
                FundingRateRecord.symbol_id == bitcoin.id,
                (FundingRateRecord.funding_time < first_kept)
                | (FundingRateRecord.funding_time == hole),
            )
        )

        job = execute(db_session, new_backtest(db_session))

        (warning,) = job.warnings or []
        assert f"{BTC} 的資金費率從 {first_kept.isoformat()} 才有" in warning
        assert "有 1 段間隔異常地長" in warning

    def test_turning_funding_off_is_stated_in_the_warnings(
        self, db_session: Session, bitcoin: TradingSymbol
    ) -> None:
        spec = make_backtest_spec(
            execution=ExecutionConfig(timeframe=M5, max_holding_bars=48, apply_funding=False)
        )

        job = execute(db_session, new_backtest(db_session, spec))

        result = baseline_of(db_session, job)
        assert result.metrics["funding"] == 0
        assert any("不計入資金費率" in warning for warning in job.warnings or [])


# ---- 對資料的提醒 ----
class TestDataWarnings:
    def test_gaps_in_the_candles_are_reported(
        self, db_session: Session, bitcoin: TradingSymbol
    ) -> None:
        hole = RANGE_START + timedelta(days=4)
        db_session.execute(
            delete(MarketCandle).where(
                candles(bitcoin, "5m"),
                MarketCandle.open_time >= hole,
                MarketCandle.open_time < hole + 7 * M5.delta,
            )
        )

        job = execute(db_session, new_backtest(db_session))

        assert job.source_data["symbols"][BTC]["series"]["5m"]["missing_bars"] == 7  # type: ignore[index]
        (warning,) = job.warnings or []
        assert f"{BTC} 5m 缺 7 根" in warning

    def test_range_that_extends_past_the_data_is_reported(
        self, db_session: Session, bitcoin: TradingSymbol
    ) -> None:
        spec = make_backtest_spec(end=BAR_START + timedelta(days=20))

        job = execute(db_session, new_backtest(db_session, spec))

        assert job.status == JobStatus.SUCCEEDED.value
        coverage = next(w for w in job.warnings or [] if "沒有涵蓋整個回測範圍" in w)
        assert f"{BTC} 5m 的資料只到" in coverage


# ---- 失敗 ----
class TestFailures:
    def fail(self, session: Session, job: BacktestJob, match: str, **options: Any) -> BacktestJob:
        with pytest.raises(BacktestJobError, match=match):
            execute(session, job, **options)
        assert job.status == JobStatus.FAILED.value
        assert job.finished_at is not None
        assert_no_results(session)
        return job

    def test_unknown_job_is_reported(self, db_session: Session) -> None:
        with pytest.raises(BacktestJobNotFoundError):
            run_backtest(db_session, uuid.uuid4(), max_bars=MAX_BARS)

    def test_symbol_without_candles_fails_with_the_reason(
        self, db_session: Session, symbols: dict[str, TradingSymbol]
    ) -> None:
        give_contract(db_session, symbols[BTC])

        job = self.fail(db_session, new_backtest(db_session), "沒有已收盤的 K 線")

        assert job.stage == "loading"
        assert "請先同步市場資料" in (job.error_message or "")

    def test_execution_timeframe_without_data_fails_with_the_reason(
        self, db_session: Session, symbols: dict[str, TradingSymbol]
    ) -> None:
        symbol = give_contract(db_session, symbols[BTC])
        store_series(db_session, symbol.id, skip=(M5,))

        job = self.fail(db_session, new_backtest(db_session), f"{BTC} 5m .*沒有已收盤的 K 線")

        assert "execution.timeframe" in (job.error_message or "")

    def test_symbol_without_a_contract_specification_is_refused(
        self, db_session: Session, symbols: dict[str, TradingSymbol]
    ) -> None:
        store_series(db_session, symbols[BTC].id)

        job = self.fail(db_session, new_backtest(db_session), "尚未同步合約規格")

        assert "不會自行假設合約面值" in (job.error_message or "")

    def test_inverse_contract_is_refused(self, db_session: Session, bitcoin: TradingSymbol) -> None:
        give_contract(db_session, bitcoin, contract_value_currency="USD", settle_asset="BTC")

        self.fail(db_session, new_backtest(db_session), "只支援正向（U 本位）合約")

    def test_range_before_any_data_fails_with_the_reason(
        self, db_session: Session, bitcoin: TradingSymbol
    ) -> None:
        early = BAR_START - timedelta(days=30)
        spec = make_backtest_spec(start=early, end=early + timedelta(days=5))

        self.fail(db_session, new_backtest(db_session, spec), "沒有已收盤的 K 線")

    def test_too_many_bars_are_refused_before_anything_is_loaded(
        self, db_session: Session, bitcoin: TradingSymbol
    ) -> None:
        job = self.fail(db_session, new_backtest(db_session), "超過上限 100 根", max_bars=100)

        assert job.stage == "loading"

    def test_time_limit_stops_the_backtest(
        self, db_session: Session, bitcoin: TradingSymbol
    ) -> None:
        self.fail(
            db_session, new_backtest(db_session), "超過時間上限（0 秒）", time_limit_seconds=0
        )

    @pytest.mark.parametrize(
        ("step", "stage"),
        [
            ("generate_signals", "detecting"),
            ("simulate", "simulating"),
            ("store_results", "saving"),
        ],
    )
    def test_stage_shows_where_the_backtest_stopped(
        self,
        db_session: Session,
        bitcoin: TradingSymbol,
        monkeypatch: pytest.MonkeyPatch,
        step: str,
        stage: str,
    ) -> None:
        def interrupted(*_: Any, **__: Any) -> None:
            raise SoftLimit

        monkeypatch.setattr(backtest_run, step, interrupted)

        job = self.fail(
            db_session, new_backtest(db_session), "超過時間上限", stop_errors=(SoftLimit,)
        )

        assert job.error_message == STOPPED_BY_WORKER_MESSAGE
        assert job.stage == stage

    def test_unexpected_error_is_not_shown_to_the_user(
        self, db_session: Session, bitcoin: TradingSymbol, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        def broken(*_: Any, **__: Any) -> None:
            raise RuntimeError("secret internal detail")

        monkeypatch.setattr(backtest_run, "simulate", broken)
        job = new_backtest(db_session)

        with pytest.raises(RuntimeError):
            execute(db_session, job)

        assert job.status == JobStatus.FAILED.value
        assert job.error_message == f"RuntimeError：{INTERNAL_ERROR_MESSAGE}"
        assert "secret" not in job.error_message
        assert_no_results(db_session)

    def test_spec_changed_after_creation_is_refused(
        self, db_session: Session, bitcoin: TradingSymbol
    ) -> None:
        job = new_backtest(db_session)
        job.spec = {**job.spec, "account": {**job.spec["account"], "leverage": 2.0}}
        db_session.commit()

        self.fail(db_session, job, "與它的識別碼不符")

    def test_spec_that_can_no_longer_be_read_is_refused(
        self, db_session: Session, bitcoin: TradingSymbol
    ) -> None:
        job = new_backtest(db_session)
        job.spec = {**job.spec, "versions": {**job.spec["versions"], "backtest": "0.0.1"}}
        db_session.commit()

        self.fail(db_session, job, "回測設定無法使用")


# ---- 建立 ----
class TestCreate:
    def spec_with(self, **execution: Any) -> BacktestSpec:
        return make_backtest_spec(
            execution=ExecutionConfig(timeframe=M5, max_holding_bars=48, **execution)
        )

    def test_backtest_without_fees_cannot_be_created(self, db_session: Session) -> None:
        with pytest.raises(ValueError, match="回測必須包含手續費"):
            create_backtest_job(
                db_session, name="free", spec=self.spec_with(taker_fee_pct=0.0), requested_by="t"
            )

    def test_backtest_without_slippage_cannot_be_created(self, db_session: Session) -> None:
        with pytest.raises(ValueError, match="回測必須包含滑價"):
            create_backtest_job(
                db_session,
                name="frictionless",
                spec=self.spec_with(slippage_pct=0.0, spread_pct=0.0),
                requested_by="t",
            )

    def test_zero_maker_fee_is_allowed(self, db_session: Session) -> None:
        job = create_backtest_job(
            db_session, name="maker", spec=self.spec_with(maker_fee_pct=0.0), requested_by="t"
        )

        assert job.status == JobStatus.PENDING.value
        assert job.spec["execution"]["maker_fee_pct"] == 0.0

    @pytest.mark.parametrize("name", ["", "-leading", "has space", "x" * 65, "名稱"])
    def test_malformed_name_is_refused(self, db_session: Session, name: str) -> None:
        with pytest.raises(ValueError, match="回測名稱"):
            create_backtest_job(db_session, name=name, spec=make_backtest_spec(), requested_by="t")

    def test_job_keeps_the_complete_spec(self, db_session: Session) -> None:
        spec = make_backtest_spec()

        job = create_backtest_job(db_session, name="kept", spec=spec, requested_by="tester")

        assert job.spec == spec.to_dict()
        assert job.spec_fingerprint == spec.fingerprint()
        assert (job.exchange, job.symbols) == ("okx", [BTC])
        assert (job.range_start, job.range_end) == (RANGE_START, RANGE_END)
        assert (job.requested_by, job.attempts, job.stage) == ("tester", 0, None)


# ---- 重跑與中斷 ----
class TestRerun:
    def test_finished_backtest_is_not_run_again(
        self, db_session: Session, bitcoin: TradingSymbol
    ) -> None:
        job = execute(db_session, new_backtest(db_session))

        again = execute(db_session, job)

        assert again.attempts == 1
        assert count(db_session, BacktestResult) == 1

    def test_failed_backtest_runs_again_after_being_reopened(
        self, db_session: Session, symbols: dict[str, TradingSymbol]
    ) -> None:
        job = new_backtest(db_session)
        with pytest.raises(BacktestJobError):
            execute(db_session, job)
        symbol = give_contract(db_session, symbols[BTC])
        store_series(db_session, symbol.id)
        reopen(job)
        db_session.commit()

        execute(db_session, job)

        assert job.status == JobStatus.SUCCEEDED.value
        assert job.error_message is None
        assert job.attempts == 2
        assert count(db_session, BacktestResult) == 1

    def test_failed_backtest_is_not_run_again_without_being_reopened(
        self, db_session: Session, symbols: dict[str, TradingSymbol]
    ) -> None:
        job = new_backtest(db_session)
        with pytest.raises(BacktestJobError):
            execute(db_session, job)

        again = execute(db_session, job)

        assert again.status == JobStatus.FAILED.value
        assert again.attempts == 1

    def test_backtest_held_by_another_worker_is_not_run_twice(
        self, db_session: Session, bitcoin: TradingSymbol
    ) -> None:
        job = new_backtest(db_session)

        with held_by_a_worker(job.id), pytest.raises(BacktestAlreadyRunningError):
            execute(db_session, job)

        assert job.status == JobStatus.PENDING.value
        assert_no_results(db_session)

    def test_backtest_left_running_by_a_dead_worker_is_marked_failed(
        self, db_session: Session, bitcoin: TradingSymbol
    ) -> None:
        job = new_backtest(db_session)
        job.status = JobStatus.RUNNING.value
        db_session.commit()

        marked = fail_interrupted_backtests(db_session)

        assert marked == [job.id]
        db_session.refresh(job)
        assert job.status == JobStatus.FAILED.value
        assert job.error_message == INTERRUPTED_MESSAGE

    def test_backtest_still_held_by_a_worker_is_left_alone(
        self, db_session: Session, bitcoin: TradingSymbol
    ) -> None:
        job = new_backtest(db_session)
        job.status = JobStatus.RUNNING.value
        db_session.commit()

        with held_by_a_worker(job.id):
            marked = fail_interrupted_backtests(db_session)

        assert marked == []
        db_session.refresh(job)
        assert job.status == JobStatus.RUNNING.value
