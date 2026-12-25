"""分析的執行：讀取已收盤 K 線 → 規則引擎 → 把結果與可追溯資訊寫進資料庫。"""

import uuid
from collections import Counter
from datetime import timedelta

import pytest
from sqlalchemy import event, func, select, text, update
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.jobs import JobStatus
from app.core.timeframes import Timeframe
from app.database.base import Base
from app.database.locks import uuid_lock_key
from app.models import (
    AnalysisRun,
    DisplacementRecord,
    FairValueGapRecord,
    LiquidityEventRecord,
    LiquidityZoneRecord,
    MarketCandle,
    MarketStructureRecord,
    OpeningPriceRecord,
    OrderBlockRecord,
    PremiumDiscountZoneRecord,
    SwingPointRecord,
    TradingSessionRecord,
    TradingSymbol,
)
from app.modules.smc.config import RULE_VERSION, SmcConfig
from app.modules.smc.engine import SmcEngine
from app.modules.smc.premium_discount import ote_bounds
from app.modules.smc.types import EventType, ZoneKind
from app.repositories import analysis_rows
from app.repositories.analysis import iter_closed_bars
from app.repositories.market_data import find_symbol
from app.services.analysis_run import (
    AnalysisAlreadyRunningError,
    AnalysisError,
    AnalysisRunNotFoundError,
    create_analysis_run,
    fail_interrupted_runs,
    run_analysis,
)
from app.services.bootstrap import ensure_reference_data
from app.services.job_runner import reopen
from tests.fixtures.analysis import engine_output, priced_bars, store_bars
from tests.fixtures.bars import bar_time, close_time, ohlc_bars
from tests.unit.test_smc_engine import SCENARIO, SMALL

pytestmark = pytest.mark.integration

MAX_BARS = 10_000
RESULT_MODELS: tuple[type[Base], ...] = (
    SwingPointRecord,
    MarketStructureRecord,
    DisplacementRecord,
    FairValueGapRecord,
    OrderBlockRecord,
    LiquidityZoneRecord,
    LiquidityEventRecord,
    PremiumDiscountZoneRecord,
    TradingSessionRecord,
    OpeningPriceRecord,
)


@pytest.fixture
def symbol(db_session: Session, settings: Settings) -> TradingSymbol:
    ensure_reference_data(db_session, settings)
    found = find_symbol(db_session, settings.default_exchange, settings.default_symbols[0])
    assert found is not None
    return found


def new_run(
    session: Session, symbol: TradingSymbol, config: SmcConfig = SMALL, **overrides: object
) -> AnalysisRun:
    arguments: dict[str, object] = {
        "symbol_id": symbol.id,
        "timeframe": Timeframe.M15,
        "config": config,
        "requested_by": "test",
        **overrides,
    }
    return create_analysis_run(session, **arguments)  # type: ignore[arg-type]


def execute(session: Session, run: AnalysisRun, max_bars: int = MAX_BARS) -> AnalysisRun:
    return run_analysis(session, run.id, max_bars=max_bars)


def rows(session: Session, model: type[Base], run: AnalysisRun) -> list:
    stmt = select(model).where(model.run_id == run.id).order_by(model.id)  # type: ignore[attr-defined]
    return list(session.scalars(stmt))


def row_counts(session: Session, run: AnalysisRun) -> dict[str, int]:
    return {
        model.__tablename__: session.scalar(
            select(func.count()).select_from(model).where(model.run_id == run.id)  # type: ignore[attr-defined]
        )
        for model in RESULT_MODELS
    }


# ---- 寫入的內容 ----
def test_run_records_which_data_and_definitions_were_used(
    db_session: Session, symbol: TradingSymbol
) -> None:
    store_bars(db_session, symbol.id, ohlc_bars(SCENARIO))
    run = new_run(db_session, symbol)

    finished = execute(db_session, run)

    assert finished.status == JobStatus.SUCCEEDED
    assert finished.bars_processed == len(SCENARIO)
    assert (finished.first_bar_time, finished.last_bar_time) == (bar_time(0), bar_time(8))
    assert finished.analysed_until == close_time(8)
    assert finished.missing_bars == 0
    assert finished.rule_version == RULE_VERSION
    assert finished.config_fingerprint == SMALL.fingerprint()
    assert finished.config == SMALL.to_dict()
    assert finished.input_checksum is not None and len(finished.input_checksum) == 64
    assert finished.error_message is None
    assert finished.attempts == 1
    assert finished.started_at is not None and finished.finished_at is not None


def test_scenario_results_are_stored(db_session: Session, symbol: TradingSymbol) -> None:
    store_bars(db_session, symbol.id, ohlc_bars(SCENARIO))

    run = execute(db_session, new_run(db_session, symbol))

    swings = rows(db_session, SwingPointRecord, run)
    assert [(s.kind, s.price, s.candle_time, s.confirmed_at) for s in swings[:2]] == [
        ("high", 103.0, bar_time(2), close_time(3)),
        ("low", 100.5, bar_time(3), close_time(4)),
    ]
    breaks = rows(db_session, MarketStructureRecord, run)
    assert [(b.kind, b.direction, b.level, b.candle_time, b.confirmed_at) for b in breaks] == [
        ("bos", "bullish", 103.0, bar_time(4), close_time(4)),
        ("choch", "bearish", 100.5, bar_time(8), close_time(8)),
        ("mss", "bearish", 100.5, bar_time(8), close_time(8)),
    ]
    gaps = rows(db_session, FairValueGapRecord, run)
    assert [(g.zone_id, g.kind, g.status) for g in gaps] == [
        (2, "fvg", "invalidated"),
        (3, "inverse_fvg", "mitigated"),
        (5, "fvg", "active"),
    ]
    blocks = rows(db_session, OrderBlockRecord, run)
    assert [(b.zone_id, b.kind, b.status, b.origin_zone_id) for b in blocks] == [
        (1, "order_block", "invalidated", None),
        (4, "breaker", "active", 1),
        (6, "order_block", "active", None),
    ]
    levels = rows(db_session, LiquidityZoneRecord, run)
    assert [(level.price, level.status) for level in levels] == [
        (103.0, "raided"),
        (100.5, "raided"),
        (108.5, "intact"),
    ]
    events = rows(db_session, LiquidityEventRecord, run)
    assert [(e.event_type, e.price, e.confirmed_at) for e in events] == [
        ("raid", 103.0, close_time(4)),
        ("raid", 100.5, close_time(8)),
    ]


def test_stored_results_are_exactly_what_the_engine_produced(
    db_session: Session, symbol: TradingSymbol
) -> None:
    bars = priced_bars(600, seed=11)
    config = SmcConfig()
    store_bars(db_session, symbol.id, bars)
    engine, events = engine_output(bars, config)
    emitted = Counter(event.type for event in events)

    run = execute(db_session, new_run(db_session, symbol, config))

    counts = row_counts(db_session, run)
    gap_kinds = (ZoneKind.FVG, ZoneKind.INVERSE_FVG)
    assert counts == {
        "swing_points": emitted[EventType.SWING],
        "market_structures": emitted[EventType.STRUCTURE_BREAK],
        "displacements": emitted[EventType.DISPLACEMENT],
        "fair_value_gaps": sum(zone.kind in gap_kinds for zone in engine.zones()),
        "order_blocks": sum(zone.kind not in gap_kinds for zone in engine.zones()),
        "liquidity_zones": len(engine.liquidity_levels()),
        "liquidity_events": emitted[EventType.LIQUIDITY_RAID] + emitted[EventType.LIQUIDITY_SWEEP],
        "premium_discount_zones": emitted[EventType.DEALING_RANGE],
        "trading_sessions": emitted[EventType.SESSION_CLOSED],
        "opening_prices": emitted[EventType.OPEN_PRICE],
    }
    assert run.result_counts == counts
    assert all(count > 0 for count in counts.values()), counts
    assert run.summary == engine.summary().to_dict()

    stored_zones = {
        zone.zone_id: zone
        for model in (FairValueGapRecord, OrderBlockRecord)
        for zone in rows(db_session, model, run)
    }
    for zone in engine.zones():
        stored = stored_zones[zone.id]
        assert (stored.status, stored.confirmed_at, stored.candle_time) == (
            zone.status.value,
            zone.created_at,
            zone.time,
        )
        assert (
            stored.mitigated_at,
            stored.filled_at,
            stored.invalidated_at,
            stored.expired_at,
        ) == (
            zone.mitigated_at,
            zone.filled_at,
            zone.invalidated_at,
            zone.expired_at,
        )
        assert stored.invalidation_price == pytest.approx(zone.invalidation_price)
        assert stored.fill_ratio == pytest.approx(zone.fill_ratio)
    for level, stored in zip(
        engine.liquidity_levels(), rows(db_session, LiquidityZoneRecord, run), strict=True
    ):
        assert (stored.level_id, stored.status, stored.raided_at, stored.swept_at) == (
            level.id,
            level.status.value,
            level.raided_at,
            level.swept_at,
        )
        assert (stored.upper, stored.lower) == pytest.approx((level.upper, level.lower))


def test_no_result_is_confirmed_after_the_last_analysed_candle(
    db_session: Session, symbol: TradingSymbol
) -> None:
    store_bars(db_session, symbol.id, priced_bars(600, seed=5))

    run = execute(db_session, new_run(db_session, symbol, SmcConfig()))

    for model in RESULT_MODELS:
        latest = db_session.scalar(
            select(func.max(model.confirmed_at)).where(model.run_id == run.id)  # type: ignore[attr-defined]
        )
        assert latest is not None and latest <= run.analysed_until, model.__tablename__


def test_dealing_range_rows_carry_equilibrium_and_ote(
    db_session: Session, symbol: TradingSymbol
) -> None:
    bars = priced_bars(600, seed=11)
    config = SmcConfig()
    store_bars(db_session, symbol.id, bars)
    _, events = engine_output(bars, config)
    expected = [event.subject for event in events if event.type is EventType.DEALING_RANGE]

    run = execute(db_session, new_run(db_session, symbol, config))

    stored = rows(db_session, PremiumDiscountZoneRecord, run)
    for dealing_range, row in zip(expected, stored, strict=True):
        assert (row.low, row.high, row.direction) == (
            pytest.approx(dealing_range.low),
            pytest.approx(dealing_range.high),
            dealing_range.direction.value,
        )
        assert row.equilibrium == pytest.approx(dealing_range.equilibrium)
        ote_top, ote_bottom = ote_bounds(dealing_range, config.premium_discount)
        assert (row.ote_high, row.ote_low) == pytest.approx((ote_top, ote_bottom))


def test_session_rows_carry_the_category_from_the_config(
    db_session: Session, symbol: TradingSymbol
) -> None:
    store_bars(db_session, symbol.id, priced_bars(300, seed=3))

    run = execute(db_session, new_run(db_session, symbol, SmcConfig()))

    categories = {row.name: row.category for row in rows(db_session, TradingSessionRecord, run)}
    assert categories["london"] == "session"
    assert categories["london_killzone"] == "killzone"
    assert categories["silver_bullet_london"] == "macro"


# ---- 哪些 K 線會被分析 ----
def test_unclosed_candles_are_never_analysed(db_session: Session, symbol: TradingSymbol) -> None:
    bars = ohlc_bars([*SCENARIO, (96.5, 99.0, 90.0, 91.0)])
    store_bars(db_session, symbol.id, bars[:-1])
    store_bars(db_session, symbol.id, bars[-1:], is_closed=False)

    run = execute(db_session, new_run(db_session, symbol))

    assert run.bars_processed == len(SCENARIO)
    assert run.analysed_until == close_time(8)


def test_range_limits_which_candles_are_analysed(
    db_session: Session, symbol: TradingSymbol
) -> None:
    store_bars(db_session, symbol.id, ohlc_bars(SCENARIO))
    run = new_run(db_session, symbol, range_start=bar_time(2), range_end=bar_time(6))

    finished = execute(db_session, run)

    # 開盤時間落在 [第 2 根, 第 6 根) → 第 2、3、4、5 根
    assert finished.bars_processed == 4
    assert (finished.first_bar_time, finished.last_bar_time) == (bar_time(2), bar_time(5))


def test_candles_of_other_timeframes_are_not_mixed_in(
    db_session: Session, symbol: TradingSymbol
) -> None:
    store_bars(db_session, symbol.id, ohlc_bars(SCENARIO))
    hourly = ohlc_bars(SCENARIO[:3], timeframe=Timeframe.H1)
    store_bars(db_session, symbol.id, hourly, timeframe=Timeframe.H1)

    run = execute(db_session, new_run(db_session, symbol))

    assert run.bars_processed == len(SCENARIO)


def test_missing_candles_are_counted(db_session: Session, symbol: TradingSymbol) -> None:
    bars = ohlc_bars(SCENARIO)
    store_bars(db_session, symbol.id, [*bars[:4], *bars[6:]])  # 缺第 4、5 根

    run = execute(db_session, new_run(db_session, symbol))

    assert (run.bars_processed, run.missing_bars) == (7, 2)


def test_same_data_and_definitions_give_the_same_checksum_and_results(
    db_session: Session, symbol: TradingSymbol
) -> None:
    store_bars(db_session, symbol.id, priced_bars(300, seed=7))

    first = execute(db_session, new_run(db_session, symbol, SmcConfig()))
    second = execute(db_session, new_run(db_session, symbol, SmcConfig()))

    assert first.id != second.id
    assert first.input_checksum == second.input_checksum
    assert first.result_counts == second.result_counts
    assert first.summary == second.summary


def test_checksum_changes_when_the_input_candles_differ(
    db_session: Session, symbol: TradingSymbol
) -> None:
    store_bars(db_session, symbol.id, ohlc_bars(SCENARIO))
    longer = new_run(db_session, symbol)
    shorter = new_run(db_session, symbol, range_end=bar_time(8))

    execute(db_session, longer)
    execute(db_session, shorter)

    assert longer.input_checksum != shorter.input_checksum


# ---- 失敗與重複執行 ----
def test_run_without_any_closed_candle_fails_with_a_clear_message(
    db_session: Session, symbol: TradingSymbol
) -> None:
    run = new_run(db_session, symbol)

    with pytest.raises(AnalysisError, match="沒有已收盤的 K 線"):
        execute(db_session, run)

    assert run.status == JobStatus.FAILED
    assert "沒有已收盤的 K 線" in (run.error_message or "")
    assert run.finished_at is not None
    assert sum(row_counts(db_session, run).values()) == 0


def test_run_over_the_bar_limit_fails_before_analysing(
    db_session: Session, symbol: TradingSymbol
) -> None:
    store_bars(db_session, symbol.id, ohlc_bars(SCENARIO))
    run = new_run(db_session, symbol)

    with pytest.raises(AnalysisError, match="上限"):
        execute(db_session, run, max_bars=len(SCENARIO) - 1)

    assert run.status == JobStatus.FAILED
    assert run.bars_processed == 0
    assert sum(row_counts(db_session, run).values()) == 0


def test_failed_run_can_be_retried_after_the_data_arrives(
    db_session: Session, symbol: TradingSymbol
) -> None:
    run = new_run(db_session, symbol)
    with pytest.raises(AnalysisError):
        execute(db_session, run)
    store_bars(db_session, symbol.id, ohlc_bars(SCENARIO))
    reopen(run)
    db_session.flush()

    retried = execute(db_session, run)

    assert (retried.status, retried.attempts) == (JobStatus.SUCCEEDED, 2)
    assert retried.error_message is None
    assert retried.bars_processed == len(SCENARIO)


def test_failed_run_is_not_executed_again_by_another_message(
    db_session: Session, symbol: TradingSymbol
) -> None:
    """同一個分析的訊息多送了幾則（重複按 retry、佇列重新投遞）：失敗的分析不會因此重跑。"""
    run = new_run(db_session, symbol)
    with pytest.raises(AnalysisError):
        execute(db_session, run)
    failure = (run.error_message, run.finished_at)
    store_bars(db_session, symbol.id, ohlc_bars(SCENARIO))

    again = execute(db_session, run)

    assert (again.status, again.attempts) == (JobStatus.FAILED, 1)
    assert (again.error_message, again.finished_at) == failure


def test_finished_run_is_not_executed_again(db_session: Session, symbol: TradingSymbol) -> None:
    store_bars(db_session, symbol.id, ohlc_bars(SCENARIO))
    run = execute(db_session, new_run(db_session, symbol))
    before = row_counts(db_session, run)

    again = execute(db_session, run)

    assert again.attempts == 1
    assert row_counts(db_session, run) == before


def test_unexpected_error_leaves_no_partial_results_and_hides_internal_details(
    db_session: Session, symbol: TradingSymbol, monkeypatch: pytest.MonkeyPatch
) -> None:
    store_bars(db_session, symbol.id, priced_bars(300, seed=7))
    run = new_run(db_session, symbol, SmcConfig())
    monkeypatch.setattr(analysis_rows, "BATCH_SIZE", 5)  # 失敗之前就已經有結果送進資料庫
    original = SmcEngine.on_bar
    calls = {"count": 0}

    def failing_on_bar(self: SmcEngine, bar: object) -> list:
        calls["count"] += 1
        if calls["count"] > 250:  # 已經累積了一些結果之後才失敗
            raise RuntimeError("postgresql://user:hunter2@db/internal")
        return original(self, bar)  # type: ignore[arg-type]

    monkeypatch.setattr(SmcEngine, "on_bar", failing_on_bar)

    with pytest.raises(RuntimeError):
        execute(db_session, run)

    assert run.status == JobStatus.FAILED
    assert run.error_message is not None and run.error_message.startswith("RuntimeError")
    assert "hunter2" not in run.error_message
    assert sum(row_counts(db_session, run).values()) == 0


def test_run_in_progress_elsewhere_is_not_started_twice(
    db_session: Session, symbol: TradingSymbol
) -> None:
    store_bars(db_session, symbol.id, ohlc_bars(SCENARIO))
    run = new_run(db_session, symbol)
    other_worker = db_session.get_bind().engine.connect()
    try:
        other_worker.execute(text("SELECT pg_advisory_lock(:key)"), {"key": uuid_lock_key(run.id)})

        with pytest.raises(AnalysisAlreadyRunningError):
            execute(db_session, run)
    finally:
        other_worker.close()

    assert (run.status, run.attempts) == (JobStatus.PENDING, 0)


def test_unknown_run_is_reported(db_session: Session) -> None:
    with pytest.raises(AnalysisRunNotFoundError):
        run_analysis(db_session, uuid.uuid4(), max_bars=MAX_BARS)


def test_settings_stored_for_another_rule_version_are_refused(
    db_session: Session, symbol: TradingSymbol
) -> None:
    store_bars(db_session, symbol.id, ohlc_bars(SCENARIO))
    run = new_run(db_session, symbol)
    run.config = {**run.config, "rule_version": "0.9.0"}
    db_session.flush()

    with pytest.raises(AnalysisError, match="規則版本"):
        execute(db_session, run)

    assert run.status == JobStatus.FAILED


# ---- 建立 ----
def test_new_run_starts_as_pending_with_the_full_settings(
    db_session: Session, symbol: TradingSymbol
) -> None:
    run = new_run(db_session, symbol, range_start=bar_time(0), range_end=bar_time(8))

    assert run.status == JobStatus.PENDING
    assert (run.range_start, run.range_end) == (bar_time(0), bar_time(8))
    assert run.config == SMALL.to_dict()
    assert run.config_fingerprint == SMALL.fingerprint()
    assert run.requested_by == "test"


def test_range_end_must_be_after_range_start(db_session: Session, symbol: TradingSymbol) -> None:
    with pytest.raises(ValueError, match="range_end"):
        new_run(db_session, symbol, range_start=bar_time(4), range_end=bar_time(4))


def test_range_must_be_timezone_aware(db_session: Session, symbol: TradingSymbol) -> None:
    naive = bar_time(0).replace(tzinfo=None)

    with pytest.raises(ValueError, match="時區"):
        new_run(db_session, symbol, range_start=naive)


def test_deleting_a_run_removes_its_results(db_session: Session, symbol: TradingSymbol) -> None:
    store_bars(db_session, symbol.id, ohlc_bars(SCENARIO))
    run = execute(db_session, new_run(db_session, symbol))
    kept = execute(db_session, new_run(db_session, symbol))

    db_session.delete(run)
    db_session.flush()

    assert sum(row_counts(db_session, run).values()) == 0
    assert sum(row_counts(db_session, kept).values()) > 0


def test_time_between_candles_uses_the_timeframe_of_the_run(
    db_session: Session, symbol: TradingSymbol
) -> None:
    hourly = ohlc_bars(SCENARIO, timeframe=Timeframe.H1)
    store_bars(db_session, symbol.id, hourly, timeframe=Timeframe.H1)
    run = new_run(db_session, symbol, timeframe=Timeframe.H1)

    finished = execute(db_session, run)

    assert finished.missing_bars == 0
    assert finished.analysed_until == hourly[-1].open_time + timedelta(hours=1)


@pytest.mark.parametrize("chunk_size", [1, 3, 4, 9, 50])
def test_candles_are_read_in_batches_without_skipping_or_repeating(
    db_session: Session, symbol: TradingSymbol, chunk_size: int
) -> None:
    bars = ohlc_bars(SCENARIO)  # 9 根：批次大小 3 與 9 剛好整除，是最容易出錯的邊界
    store_bars(db_session, symbol.id, bars)

    loaded = list(
        iter_closed_bars(
            db_session, symbol.id, Timeframe.M15, start=None, end=None, chunk_size=chunk_size
        )
    )

    assert loaded == bars


# ---- 寫入效率 ----
def test_results_are_written_in_batches_not_row_by_row(
    db_session: Session, symbol: TradingSymbol
) -> None:
    """區域與流動性價位有許多選填的時間欄位；不可以因為每一列空值的位置不同就拆成逐列寫入。"""
    store_bars(db_session, symbol.id, priced_bars(400, seed=11))
    run = new_run(db_session, symbol, SmcConfig())
    inserts: Counter[str] = Counter()

    def record(conn, cursor, statement, parameters, context, executemany) -> None:  # type: ignore[no-untyped-def]
        if statement.startswith("INSERT INTO"):
            inserts[statement.split()[2]] += 1

    connection = db_session.connection()
    event.listen(connection, "before_cursor_execute", record)
    try:
        execute(db_session, run)
    finally:
        event.remove(connection, "before_cursor_execute", record)

    stored = row_counts(db_session, run)
    assert stored["fair_value_gaps"] > 50 and stored["liquidity_zones"] > 50
    for model in RESULT_MODELS:
        assert inserts[model.__tablename__] <= 2, (model.__tablename__, inserts)


# ---- 輸入的防護 ----
def test_candle_whose_close_time_does_not_match_the_timeframe_stops_the_run(
    db_session: Session, symbol: TradingSymbol
) -> None:
    store_bars(db_session, symbol.id, ohlc_bars(SCENARIO))
    db_session.execute(
        update(MarketCandle)
        .where(MarketCandle.symbol_id == symbol.id, MarketCandle.open_time == bar_time(4))
        .values(close_time=close_time(4) - timedelta(milliseconds=1))
    )
    run = new_run(db_session, symbol)

    with pytest.raises(AnalysisError, match="收盤時間"):
        execute(db_session, run)

    assert run.status == JobStatus.FAILED
    assert sum(row_counts(db_session, run).values()) == 0


def test_settings_that_no_longer_match_their_fingerprint_are_refused(
    db_session: Session, symbol: TradingSymbol
) -> None:
    """儲存的設定被改過（或損毀）時，結果就不再是識別碼所代表的那一套定義。"""
    store_bars(db_session, symbol.id, ohlc_bars(SCENARIO))
    run = new_run(db_session, symbol)
    run.config = {**run.config, "history_size": 400}
    db_session.flush()

    with pytest.raises(AnalysisError, match="識別碼"):
        execute(db_session, run)

    assert run.status == JobStatus.FAILED


def test_run_that_exceeds_the_time_limit_fails_with_a_clear_message(
    db_session: Session, symbol: TradingSymbol
) -> None:
    store_bars(db_session, symbol.id, ohlc_bars(SCENARIO))
    run = new_run(db_session, symbol)

    with pytest.raises(AnalysisError, match="時間上限"):
        run_analysis(db_session, run.id, max_bars=MAX_BARS, time_limit_seconds=0)

    assert run.status == JobStatus.FAILED
    assert "時間上限" in (run.error_message or "")
    assert sum(row_counts(db_session, run).values()) == 0


# ---- 執行到一半就中斷的分析 ----
def test_run_left_running_by_a_dead_worker_is_marked_failed(
    db_session: Session, symbol: TradingSymbol
) -> None:
    run = new_run(db_session, symbol)
    untouched = new_run(db_session, symbol)
    run.status = JobStatus.RUNNING.value
    db_session.flush()

    marked = fail_interrupted_runs(db_session)

    assert marked == [run.id]
    assert run.status == JobStatus.FAILED
    assert "中斷" in (run.error_message or "")
    assert run.finished_at is not None
    assert untouched.status == JobStatus.PENDING


def test_run_that_is_still_being_executed_is_left_alone(
    db_session: Session, symbol: TradingSymbol
) -> None:
    run = new_run(db_session, symbol)
    run.status = JobStatus.RUNNING.value
    db_session.flush()
    worker = db_session.get_bind().engine.connect()
    try:
        worker.execute(text("SELECT pg_advisory_lock(:key)"), {"key": uuid_lock_key(run.id)})

        marked = fail_interrupted_runs(db_session)
    finally:
        worker.close()

    assert marked == []
    assert run.status == JobStatus.RUNNING


def test_interrupted_run_can_be_executed_again(db_session: Session, symbol: TradingSymbol) -> None:
    store_bars(db_session, symbol.id, ohlc_bars(SCENARIO))
    run = new_run(db_session, symbol)
    run.status = JobStatus.RUNNING.value
    run.attempts = 1
    db_session.flush()
    fail_interrupted_runs(db_session)
    reopen(run)
    db_session.flush()

    execute(db_session, run)

    assert (run.status, run.attempts, run.error_message) == (JobStatus.SUCCEEDED, 2, None)
