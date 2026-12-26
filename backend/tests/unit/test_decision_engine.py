"""交易決策引擎：依序的檢查、BUY / SELL / WAIT / REJECT，以及「模型只能否決」。

除非另外說明，Setup 是「多單、進場 100、停損 95、停利 110」（風險報酬比 2），
合約一張 = 1 單位標的，帳戶權益 10,000、槓桿 5 倍、沒有其他部位。
"""

from dataclasses import replace
from datetime import timedelta

import pytest

from app.core.trading import TradeDirection
from app.modules.datasets.recipe import SampleFilters
from app.modules.datasets.regime import Regime, TrendRegime, VolatilityRegime
from app.modules.decision.engine import (
    AccountView,
    Action,
    CostEstimate,
    Decision,
    DecisionEngine,
    DecisionRules,
    ModelScore,
    TradeIdea,
)
from app.modules.risk_management.contract import ContractSpec
from app.modules.risk_management.engine import Exposure, RiskEngine
from app.modules.risk_management.limits import RiskLimits
from app.modules.risk_management.sizing import SizingConfig, SizingMethod
from app.modules.risk_management.state import RiskState
from app.modules.setups.types import SetupStatus
from tests.fixtures.datasets import BTC, BULL_NORMAL, ETH, at, make_setup

pytestmark = pytest.mark.unit

SPEC = ContractSpec(BTC, 1.0, 0.01, 0.01, 0.01, 100.0)
UNKNOWN_REGIME = Regime(None, None, None, None)
ALL_CHECKS = [
    "setup_rules",
    "market_conditions",
    "risk_reward",
    "stop_loss",
    "model_filter",
    "position_size",
    "risk_limits",
]


def idea(
    direction: TradeDirection = TradeDirection.LONG,
    *,
    status: SetupStatus = SetupStatus.VALID,
    sessions: tuple[str, ...] = ("london",),
    regime: Regime = BULL_NORMAL,
    **prices: float,
) -> TradeIdea:
    setup = make_setup(1.0, direction=direction, status=status)
    values = {
        "entry_price": setup.entry_price,
        "stop_loss": setup.stop_loss,
        "take_profit": setup.take_profit,
    }
    return TradeIdea(setup=setup, sessions=sessions, regime=regime, **{**values, **prices})


def account(**overrides: object) -> AccountView:
    values: dict[str, object] = {
        "now": at(1.0),
        "equity": 10_000.0,
        "available_margin": 10_000.0,
        "leverage": 5.0,
        "risk_state": RiskState.start(at(0.0), 10_000.0),
        "exposures": (),
    }
    return AccountView(**{**values, **overrides})  # type: ignore[arg-type]


def decide(
    trade: TradeIdea | None = None,
    *,
    rules: DecisionRules = DecisionRules(),
    sizing: SizingConfig = SizingConfig(),
    limits: RiskLimits = RiskLimits(),
    view: AccountView | None = None,
    scores: tuple[ModelScore, ...] = (),
    costs: CostEstimate = CostEstimate(),
) -> Decision:
    engine = DecisionEngine(rules, sizing, RiskEngine(limits))
    return engine.decide(trade or idea(), view or account(), SPEC, scores=scores, costs=costs)


def names(decision: Decision) -> list[str]:
    return [check.name for check in decision.checks]


# ---- 下單 ----
def test_valid_long_setup_within_all_limits_is_a_buy() -> None:
    decision = decide()

    assert decision.action is Action.BUY
    assert decision.is_order
    assert decision.reason is None
    assert names(decision) == ALL_CHECKS
    assert all(check.passed for check in decision.checks)


def test_valid_short_setup_is_a_sell() -> None:
    assert decide(idea(TradeDirection.SHORT)).action is Action.SELL


def test_order_carries_the_position_size_and_risk_verdict() -> None:
    # 風險 1% = 100；每張到停損虧 5 → 20 張
    decision = decide()

    assert decision.size is not None
    assert decision.size.contracts == pytest.approx(20.0)
    assert decision.risk is not None
    assert decision.risk.approved


def test_estimated_costs_shrink_the_position() -> None:
    # 進場 100 × 0.1% + 停損 95 × 0.2% = 0.29 → 每張虧 5.29 → 18.90 張
    decision = decide(costs=CostEstimate(entry_pct=0.1, stop_exit_pct=0.2))

    assert decision.size is not None
    assert decision.size.contracts == pytest.approx(18.9)


# ---- 1. Setup 規則 ----
@pytest.mark.parametrize("status", [SetupStatus.REJECTED, SetupStatus.EXCLUDED])
def test_setup_that_failed_the_rules_is_rejected_first(status: SetupStatus) -> None:
    decision = decide(idea(status=status))

    assert decision.action is Action.REJECT
    assert decision.reason == "setup_rules"
    assert names(decision) == ["setup_rules"]


# ---- 2. 市場狀態 ----
def test_setup_outside_the_allowed_sessions_is_rejected() -> None:
    rules = DecisionRules(filters=SampleFilters(sessions=("new_york",)))

    decision = decide(rules=rules)

    assert (decision.action, decision.reason) == (Action.REJECT, "market_conditions")


def test_setup_in_an_excluded_direction_is_rejected() -> None:
    rules = DecisionRules(filters=SampleFilters(directions=(TradeDirection.SHORT,)))

    assert decide(rules=rules).reason == "market_conditions"


def test_unknown_regime_does_not_satisfy_a_regime_filter() -> None:
    rules = DecisionRules(filters=SampleFilters(trends=(TrendRegime.BULL,)))

    decision = decide(idea(regime=UNKNOWN_REGIME), rules=rules)

    assert decision.reason == "market_conditions"


def test_matching_regime_passes_the_filter() -> None:
    rules = DecisionRules(
        filters=SampleFilters(trends=(TrendRegime.BULL,), volatilities=(VolatilityRegime.NORMAL,))
    )

    assert decide(rules=rules).action is Action.BUY


# ---- 3. 風險報酬比 ----
def test_risk_reward_below_the_minimum_is_rejected() -> None:
    decision = decide(rules=DecisionRules(min_risk_reward=2.5))

    assert (decision.action, decision.reason) == (Action.REJECT, "risk_reward")
    assert names(decision) == ALL_CHECKS[:3]


def test_risk_reward_uses_the_planned_entry_not_the_setup_entry() -> None:
    # 市價進場：現在的價格 104 → 風險 9、報酬 6，比值 0.67
    decision = decide(idea(entry_price=104.0))

    assert decision.reason == "risk_reward"


def test_entry_already_beyond_the_target_is_rejected() -> None:
    decision = decide(idea(entry_price=111.0))

    assert decision.reason == "risk_reward"
    assert "順序不合理" in decision.checks[-1].detail


def test_stop_on_the_wrong_side_is_rejected() -> None:
    assert decide(idea(stop_loss=101.0)).reason == "risk_reward"


# ---- 4. 停損 ----
def test_stop_too_close_to_entry_is_rejected() -> None:
    decision = decide(idea(stop_loss=99.99, take_profit=100.05))

    assert (decision.action, decision.reason) == (Action.REJECT, "stop_loss")


def test_stop_too_far_from_entry_is_rejected() -> None:
    decision = decide(idea(stop_loss=85.0, take_profit=140.0))

    assert decision.reason == "stop_loss"
    assert "大於上限" in decision.checks[-1].detail


def test_stop_beyond_the_estimated_liquidation_distance_is_rejected() -> None:
    # 20 倍槓桿：保證金在 5% 被虧完，留 20% 緩衝 → 停損最多 4%；這裡是 5%
    limits = replace(RiskLimits(), max_leverage=20.0)

    decision = decide(view=account(leverage=20.0), limits=limits)

    assert decision.reason == "stop_loss"
    assert "強平" in decision.checks[-1].detail


# ---- 5. 模型過濾 ----
def test_score_at_or_above_the_threshold_passes() -> None:
    decision = decide(scores=(ModelScore("lgbm v1", 0.55, 0.55),))

    assert decision.action is Action.BUY


def test_score_below_the_threshold_is_rejected() -> None:
    decision = decide(scores=(ModelScore("lgbm v1", 0.40, 0.55),))

    assert (decision.action, decision.reason) == (Action.REJECT, "model_filter")
    assert names(decision) == ALL_CHECKS[:5]


@pytest.mark.parametrize("score", [None, float("nan")])
def test_missing_score_counts_as_a_veto(score: float | None) -> None:
    decision = decide(scores=(ModelScore("lgbm v1", score, 0.55),))

    assert decision.reason == "model_filter"


def test_every_model_must_agree() -> None:
    scores = (ModelScore("lgbm v1", 0.9, 0.55), ModelScore("xgb v2", 0.2, 0.55))

    assert decide(scores=scores).reason == "model_filter"


@pytest.mark.parametrize(
    ("trade", "rules", "expected"),
    [
        (idea(status=SetupStatus.REJECTED), DecisionRules(), "setup_rules"),
        (idea(), DecisionRules(filters=SampleFilters(sessions=("asia",))), "market_conditions"),
        (idea(), DecisionRules(min_risk_reward=3.0), "risk_reward"),
        (idea(stop_loss=99.99, take_profit=100.05), DecisionRules(), "stop_loss"),
    ],
)
def test_a_perfect_model_score_never_overrides_a_failed_rule(
    trade: TradeIdea, rules: DecisionRules, expected: str
) -> None:
    decision = decide(trade, rules=rules, scores=(ModelScore("lgbm v1", 1.0, 0.5),))

    assert decision.action is Action.REJECT
    assert decision.reason == expected
    assert "model_filter" not in names(decision)


def test_a_perfect_model_score_never_overrides_the_risk_engine() -> None:
    held = (Exposure(BTC, TradeDirection.SHORT, 5_000.0, 50.0),)

    decision = decide(view=account(exposures=held), scores=(ModelScore("lgbm v1", 1.0, 0.5),))

    assert decision.action is Action.WAIT


# ---- 6. 部位大小 ----
def test_position_too_small_to_order_is_rejected() -> None:
    sizing = SizingConfig(method=SizingMethod.FIXED_RISK, risk_amount=0.01)

    decision = decide(sizing=sizing)

    assert (decision.action, decision.reason) == (Action.REJECT, "position_size")
    assert decision.size is None


# ---- 7. 風險限制 ----
def test_account_level_limit_makes_the_engine_wait() -> None:
    state = RiskState.start(at(0.0), 10_000.0)
    view = account(equity=9_600.0, risk_state=state)

    decision = decide(view=view)

    assert decision.action is Action.WAIT
    assert decision.reason == "risk_limits:max_daily_loss"
    assert not decision.is_order
    assert decision.size is not None


def test_order_level_limit_is_a_rejection() -> None:
    decision = decide(view=account(leverage=8.0))

    assert (decision.action, decision.reason) == (Action.REJECT, "risk_limits:max_leverage")


def test_losing_streak_cooldown_makes_the_engine_wait() -> None:
    state = RiskState.start(at(0.0), 10_000.0)
    for minute in range(4):
        state = state.record_trade(at(0.0) + timedelta(minutes=minute), -10.0)

    decision = decide(view=account(risk_state=state))

    assert (decision.action, decision.reason) == (Action.WAIT, "risk_limits:consecutive_losses")


def test_correlated_exposure_in_the_same_direction_makes_the_engine_wait() -> None:
    held = (Exposure(ETH, TradeDirection.LONG, 5_000.0, 150.0),)

    decision = decide(view=account(exposures=held))

    assert decision.reason == "risk_limits:correlated_risk"


# ---- 設定的檢查 ----
@pytest.mark.parametrize(
    "changes",
    [
        {"min_risk_reward": 0.0},
        {"min_risk_reward": float("nan")},
        {"min_stop_distance_pct": 5.0, "max_stop_distance_pct": 5.0},
        {"max_stop_distance_pct": 150.0},
        {"liquidation_buffer_pct": 100.0},
        {"min_stop_distance_pct": -0.1},
    ],
)
def test_rules_reject_values_that_make_no_sense(changes: dict[str, float]) -> None:
    with pytest.raises(ValueError):
        DecisionRules(**changes)
