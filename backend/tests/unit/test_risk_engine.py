"""風險引擎：帳戶層級的風險狀態，以及每一筆新單要通過的限制。

除非另外說明，帳戶從 2026-03-02 00:00 UTC 以權益 10,000 開始，
新單是「BTC 多單、名目 10,000、風險 100、槓桿 5 倍」，限制用預設值。
"""

from dataclasses import replace
from datetime import UTC, datetime, timedelta

import pytest

from app.core.trading import TradeDirection
from app.modules.risk_management.engine import (
    Exposure,
    OrderProposal,
    RiskEngine,
    RiskVerdict,
)
from app.modules.risk_management.limits import RiskLimits
from app.modules.risk_management.state import RiskState

pytestmark = pytest.mark.unit

START = datetime(2026, 3, 2, tzinfo=UTC)
BTC, ETH, SOL = "BTC-USDT-SWAP", "ETH-USDT-SWAP", "SOL-USDT-SWAP"
EXCHANGE_MAX_LEVERAGE = 100.0


def proposal(**overrides: object) -> OrderProposal:
    values: dict[str, object] = {
        "symbol": BTC,
        "direction": TradeDirection.LONG,
        "notional": 10_000.0,
        "risk_amount": 100.0,
        "leverage": 5.0,
    }
    return OrderProposal(**{**values, **overrides})  # type: ignore[arg-type]


def exposure(symbol: str = ETH, **overrides: object) -> Exposure:
    values: dict[str, object] = {
        "symbol": symbol,
        "direction": TradeDirection.LONG,
        "notional": 10_000.0,
        "risk_amount": 100.0,
    }
    return Exposure(**{**values, **overrides})  # type: ignore[arg-type]


def evaluate(
    limits: RiskLimits = RiskLimits(),
    *,
    order: OrderProposal | None = None,
    state: RiskState | None = None,
    equity: float = 10_000.0,
    now: datetime = START,
    exposures: tuple[Exposure, ...] = (),
) -> RiskVerdict:
    return RiskEngine(limits).evaluate(
        order or proposal(),
        now=now,
        equity=equity,
        state=state or RiskState.start(START, 10_000.0),
        exposures=exposures,
        exchange_max_leverage=EXCHANGE_MAX_LEVERAGE,
    )


def failed(verdict: RiskVerdict) -> list[str]:
    return [check.name for check in verdict.checks if not check.passed]


# ---- 全部通過 ----
def test_order_within_every_limit_is_approved() -> None:
    verdict = evaluate()

    assert verdict.approved
    assert failed(verdict) == []
    assert verdict.first_failure is None


def test_every_limit_is_reported_even_when_it_passes() -> None:
    names = [check.name for check in evaluate().checks]

    assert names == [
        "max_drawdown",
        "max_daily_loss",
        "consecutive_losses",
        "max_open_positions",
        "symbol_exposure",
        "max_total_exposure",
        "max_leverage",
        "correlated_risk",
    ]


# ---- 每日最大虧損 ----
def test_daily_loss_at_the_limit_blocks_new_orders() -> None:
    # 預設 3%：今天從 10,000 開始，現在 9,700
    state = RiskState.start(START, 10_000.0).observe(START + timedelta(hours=5), 9_700.0)

    verdict = evaluate(state=state, equity=9_700.0, now=START + timedelta(hours=5))

    assert failed(verdict) == ["max_daily_loss"]
    assert verdict.first_failure is not None
    assert verdict.first_failure.scope == "account"


def test_daily_loss_resets_on_the_next_utc_day() -> None:
    state = RiskState.start(START, 10_000.0).observe(START + timedelta(hours=5), 9_700.0)
    tomorrow = START + timedelta(days=1)
    state = state.observe(tomorrow, 9_700.0)

    verdict = evaluate(state=state, equity=9_700.0, now=tomorrow)

    assert verdict.approved
    assert state.day_start_equity == 9_700.0


def test_daily_loss_counts_unrealised_losses_too() -> None:
    # 權益（含未實現損益）才是當下真正剩下的錢
    state = RiskState.start(START, 10_000.0)

    verdict = evaluate(state=state, equity=9_650.0, now=START + timedelta(hours=1))

    assert "max_daily_loss" in failed(verdict)


def test_daily_loss_block_stays_for_the_rest_of_the_day_after_equity_recovers() -> None:
    # 持倉的浮動虧損縮小之後權益回升，但今天已經碰過上限：今天不再開新倉
    hit = START + timedelta(hours=5)
    state = RiskState.start(START, 10_000.0).observe(hit, 9_650.0, max_daily_loss_pct=3.0)
    later = hit + timedelta(hours=1)
    state = state.observe(later, 9_950.0, max_daily_loss_pct=3.0)

    verdict = evaluate(state=state, equity=9_950.0, now=later)

    assert failed(verdict) == ["max_daily_loss"]


def test_daily_loss_block_is_lifted_on_the_next_utc_day() -> None:
    hit = START + timedelta(hours=5)
    state = RiskState.start(START, 10_000.0).observe(hit, 9_650.0, max_daily_loss_pct=3.0)
    tomorrow = START + timedelta(days=1)
    state = state.observe(tomorrow, 9_950.0, max_daily_loss_pct=3.0)

    verdict = evaluate(state=state, equity=9_950.0, now=tomorrow)

    assert verdict.approved


def test_daily_loss_is_not_latched_when_the_limit_is_disabled() -> None:
    hit = START + timedelta(hours=5)

    state = RiskState.start(START, 10_000.0).observe(hit, 5_000.0, max_daily_loss_pct=None)

    assert state.daily_loss_locked_on is None


# ---- 帳戶層級的停止：與個別的單無關，連已經掛著的進場單也不可以再成交 ----
def test_account_within_its_limits_is_not_blocked() -> None:
    state = RiskState.start(START, 10_000.0)

    block = RiskEngine(RiskLimits()).account_block(now=START, equity=10_000.0, state=state)

    assert block is None


def test_account_block_names_the_drawdown_halt() -> None:
    now = START + timedelta(days=3)
    state = RiskState.start(START, 10_000.0).observe(now, 7_900.0, max_drawdown_pct=20.0)

    block = RiskEngine(RiskLimits()).account_block(now=now, equity=7_900.0, state=state)

    assert block is not None
    assert (block.name, block.passed, block.scope) == ("max_drawdown", False, "account")


def test_account_block_names_the_daily_loss_limit() -> None:
    now = START + timedelta(hours=5)
    state = RiskState.start(START, 10_000.0).observe(now, 9_650.0, max_daily_loss_pct=3.0)

    block = RiskEngine(RiskLimits()).account_block(now=now, equity=9_650.0, state=state)

    assert block is not None
    assert block.name == "max_daily_loss"


def test_account_block_names_the_losing_streak_during_the_cooldown() -> None:
    state = RiskState.start(START, 10_000.0)
    for hour in range(4):
        state = state.record_trade(START + timedelta(hours=hour), -10.0)
    now = START + timedelta(hours=6)

    block = RiskEngine(RiskLimits()).account_block(now=now, equity=9_960.0, state=state)

    assert block is not None
    assert block.name == "consecutive_losses"


def test_account_block_ends_with_the_cooldown() -> None:
    state = RiskState.start(START, 10_000.0)
    for hour in range(4):
        state = state.record_trade(START + timedelta(hours=hour), -10.0)
    now = START + timedelta(hours=3 + 24)

    block = RiskEngine(RiskLimits()).account_block(now=now, equity=9_960.0, state=state)

    assert block is None


# ---- 最大回撤 ----
def test_drawdown_from_the_peak_halts_trading() -> None:
    state = RiskState.start(START, 10_000.0)
    later = START + timedelta(days=30)
    state = state.observe(later, 12_000.0, max_drawdown_pct=20.0)
    crash = later + timedelta(days=5)
    state = state.observe(crash, 9_600.0, max_drawdown_pct=20.0)

    verdict = evaluate(state=state, equity=9_600.0, now=crash)

    assert state.halted_at == crash
    assert "max_drawdown" in failed(verdict)


def test_drawdown_halt_stays_latched_after_equity_recovers() -> None:
    # 停機是「這個策略在這個帳戶上不該再交易」的訊號，不會因為部位反彈就自動恢復
    state = RiskState.start(START, 10_000.0).observe(
        START + timedelta(days=1), 7_900.0, max_drawdown_pct=20.0
    )
    recovered = state.observe(START + timedelta(days=9), 9_900.0, max_drawdown_pct=20.0)

    verdict = evaluate(state=recovered, equity=9_900.0, now=START + timedelta(days=9))

    assert recovered.halted_at == START + timedelta(days=1)
    assert "max_drawdown" in failed(verdict)


def test_drawdown_is_measured_from_the_highest_equity_seen() -> None:
    state = RiskState.start(START, 10_000.0).observe(START + timedelta(days=1), 11_000.0)

    assert state.peak_equity == 11_000.0
    assert state.drawdown_pct(9_900.0) == pytest.approx(10.0)


# ---- 連續虧損 ----
def losing_streak(count: int, *, at: datetime = START) -> RiskState:
    state = RiskState.start(START, 10_000.0)
    for index in range(count):
        state = state.record_trade(at + timedelta(minutes=index), -50.0)
    return state


def test_consecutive_losses_block_new_orders_during_the_cooldown() -> None:
    state = losing_streak(4)

    verdict = evaluate(state=state, now=START + timedelta(hours=23))

    assert failed(verdict) == ["consecutive_losses"]


def test_consecutive_loss_block_lifts_after_the_cooldown() -> None:
    state = losing_streak(4)

    verdict = evaluate(state=state, now=START + timedelta(hours=24, minutes=4))

    assert verdict.approved


def test_another_loss_after_the_cooldown_blocks_again() -> None:
    # 冷卻結束不會把連敗歸零：下一筆再虧，就再停一次
    state = losing_streak(4).record_trade(START + timedelta(days=2), -50.0)

    verdict = evaluate(state=state, now=START + timedelta(days=2, hours=1))

    assert state.consecutive_losses == 5
    assert failed(verdict) == ["consecutive_losses"]


def test_a_winning_trade_resets_the_losing_streak() -> None:
    state = losing_streak(3).record_trade(START + timedelta(hours=1), 80.0)

    assert state.consecutive_losses == 0
    assert state.last_loss_at is None


def test_a_breakeven_trade_neither_extends_nor_resets_the_streak() -> None:
    state = losing_streak(2).record_trade(START + timedelta(hours=1), 0.0)

    assert state.consecutive_losses == 2


# ---- 持倉數、同商品、總曝險 ----
def test_open_positions_and_pending_orders_both_count_toward_the_position_limit() -> None:
    held = (
        exposure(ETH),
        exposure(SOL, direction=TradeDirection.SHORT),
        exposure("XRP-USDT-SWAP", is_pending=True, direction=TradeDirection.SHORT),
    )

    verdict = evaluate(replace(RiskLimits(), max_total_exposure_pct=None), exposures=held)

    assert failed(verdict) == ["max_open_positions"]


def test_second_exposure_on_the_same_symbol_is_blocked() -> None:
    held = (exposure(BTC, direction=TradeDirection.SHORT),)

    verdict = evaluate(exposures=held)

    assert failed(verdict) == ["symbol_exposure"]


def test_total_exposure_includes_the_new_order() -> None:
    # 預設 300%：已有 25,000，再加 10,000 = 350%
    held = (exposure(ETH, notional=25_000.0, direction=TradeDirection.SHORT),)

    verdict = evaluate(exposures=held)

    assert failed(verdict) == ["max_total_exposure"]


def test_total_exposure_exactly_at_the_limit_is_allowed() -> None:
    held = (exposure(ETH, notional=20_000.0, direction=TradeDirection.SHORT),)

    assert evaluate(exposures=held).approved


# ---- 槓桿 ----
def test_leverage_above_the_account_limit_is_an_order_level_failure() -> None:
    verdict = evaluate(order=proposal(leverage=6.0))

    assert failed(verdict) == ["max_leverage"]
    assert verdict.first_failure is not None
    assert verdict.first_failure.scope == "order"


def test_leverage_above_the_exchange_limit_is_rejected() -> None:
    limits = replace(RiskLimits(), max_leverage=200.0)

    verdict = evaluate(limits, order=proposal(leverage=125.0))

    assert failed(verdict) == ["max_leverage"]


# ---- 相關部位風險 ----
def test_same_direction_risk_across_correlated_symbols_is_limited() -> None:
    # 預設：所有商品視為同一組、同方向合計風險不超過權益的 2%
    held = (exposure(ETH, risk_amount=100.0), exposure(SOL, risk_amount=50.0, is_pending=True))

    verdict = evaluate(exposures=held)

    assert failed(verdict) == ["correlated_risk"]


def test_opposite_direction_exposure_does_not_count_as_correlated_risk() -> None:
    held = (exposure(ETH, risk_amount=150.0, direction=TradeDirection.SHORT),)

    assert evaluate(exposures=held).approved


def test_symbols_in_different_correlation_groups_do_not_add_up() -> None:
    limits = replace(RiskLimits(), correlation_groups=((BTC, ETH), (SOL,)))
    held = (exposure(SOL, risk_amount=150.0),)

    assert evaluate(limits, exposures=held).approved


def test_symbol_not_listed_in_any_group_is_only_correlated_with_itself() -> None:
    limits = replace(RiskLimits(), correlation_groups=((ETH, SOL),))
    held = (exposure(ETH, risk_amount=150.0),)

    assert evaluate(limits, exposures=held).approved


# ---- 停用的限制 ----
def test_disabled_limits_always_pass_and_say_so() -> None:
    limits = RiskLimits(
        max_leverage=100.0,
        max_daily_loss_pct=None,
        max_drawdown_pct=None,
        max_open_positions=None,
        max_total_exposure_pct=None,
        max_consecutive_losses=None,
        max_correlated_risk_pct=None,
    )
    state = losing_streak(9).observe(START + timedelta(hours=1), 5_000.0)
    held = tuple(exposure(f"X{index}-USDT-SWAP", notional=90_000.0) for index in range(6))

    verdict = evaluate(limits, state=state, equity=5_000.0, exposures=held)

    assert verdict.approved
    disabled = [check.name for check in verdict.checks if "未啟用" in check.detail]
    assert len(disabled) == 6


# ---- 設定的檢查 ----
@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("max_leverage", 0.0),
        ("max_daily_loss_pct", 0.0),
        ("max_daily_loss_pct", 101.0),
        ("max_drawdown_pct", -5.0),
        ("max_open_positions", 0),
        ("max_open_positions", 10_001),
        ("max_total_exposure_pct", 0.0),
        ("max_consecutive_losses", 0),
        ("max_consecutive_losses", 10**400),  # JSON 可以帶任意大的整數
        ("consecutive_loss_cooldown_hours", -1.0),
        ("max_correlated_risk_pct", 0.0),
    ],
)
def test_limits_reject_values_that_make_no_sense(field: str, value: float) -> None:
    with pytest.raises(ValueError, match=field):
        replace(RiskLimits(), **{field: value})


def test_a_symbol_cannot_belong_to_two_correlation_groups() -> None:
    with pytest.raises(ValueError, match="correlation_groups"):
        RiskLimits(correlation_groups=((BTC, ETH), (ETH, SOL)))


def test_risk_state_rejects_naive_datetimes() -> None:
    with pytest.raises(ValueError, match="時區"):
        RiskState.start(datetime(2026, 3, 2), 10_000.0)
