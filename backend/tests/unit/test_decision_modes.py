"""LLM_HYBRID 的接點：不影響 V1 的行為，而且 LLM 的審查只能否決。"""

import random
from typing import Any

import pytest

from app.core.timeframes import Timeframe
from app.modules.backtesting.config import BacktestSpec
from app.modules.backtesting.report import result_checksum
from app.modules.backtesting.simulator import (
    ModelFilter,
    ReviewGate,
    preview_decision,
    simulate,
    simulate_session,
)
from app.modules.backtesting.spec_io import spec_from_dict
from app.modules.decision.engine import Action, SetupReview
from app.modules.decision.modes import DecisionMode
from app.modules.paper_trading.strategy import parse_strategy, strategy_fingerprint
from app.modules.setups.types import SetupStatus
from tests.fixtures.backtests import (
    BTC,
    CONTRACT,
    FILL,
    TAKE_PROFIT,
    make_signal,
    make_spec,
    market,
    random_signal,
    run,
)
from tests.fixtures.bars import random_walk_bars

MODEL_ID = "11111111-1111-4111-8111-111111111111"
REVIEW_ID = "22222222-2222-4222-8222-222222222222"
# 以下的值由加入 LLM_HYBRID 之前的程式（commit 9a97b36）算出
V1_CHECKSUMS = {
    ("limit", False): "a23c6b864e7dc29ab8ab7033cde207aa2c1fcb8c755673b33884b30c249c0986",
    ("limit", True): "5fed57c28496c419926905a16ddffb147d462640e70ce54c4e928a048b39bc23",
    ("market", False): "9e227afbab60b2f16892cbdf66a73f4982e7057d45d48078b634751ab6f8e113",
    ("market", True): "40cce3c43bbb8ff769aef20ffaff7b304cbddddbc1b966fab4d248b5c4d25be3",
    ("stop", False): "d75f6840b68a67695a430492efd82a5d49865e47f072b977febf271f4892a159",
    ("stop", True): "8c6bfe9d7aaff8ae69b38c85dcc305e113ca6f56c388964249f04935ca2de260",
}


def gate(**reviews: bool) -> ReviewGate:
    return ReviewGate("審查", {key: SetupReview(value, "測試") for key, value in reviews.items()})


def gate_for(signal: Any, is_approved: bool) -> ReviewGate:
    return ReviewGate("審查", {signal.setup.setup_id: SetupReview(is_approved, "測試")})


# ---- V1 的相容性 ----
@pytest.mark.parametrize(("entry_order", "is_filtered"), sorted(V1_CHECKSUMS))
def test_results_are_identical_to_v1(entry_order: str, is_filtered: bool) -> None:
    generator = random.Random(7)
    bars = random_walk_bars(180, seed=7, timeframe=Timeframe.M15)
    signals = [random_signal(generator, bars, index) for index in range(5, 170, 3)]
    scores = {item.setup.setup_id: generator.random() for item in signals} if is_filtered else {}
    costs = {"taker_fee_pct": 0.05, "slippage_pct": 0.02, "maker_fee_pct": 0.02}
    result = run(
        [(bar.open, bar.high, bar.low, bar.close) for bar in bars],
        signals,
        spec=make_spec(
            execution={"entry_order": entry_order, **costs},
            risk={"max_drawdown_pct": 10, "max_open_positions": 1},
        ),
        model_filter=ModelFilter("m", 0.5, scores) if is_filtered else None,
    )
    assert result_checksum(result) == V1_CHECKSUMS[entry_order, is_filtered]


def test_fingerprints_are_identical_to_v1() -> None:
    spec = make_spec()
    strategy = {key: value for key, value in spec.to_dict().items() if key not in ("start", "end")}

    assert spec.fingerprint() == "fdbedf8cb600aa7f"
    filtered = make_spec(ai_filters=[{"model_id": MODEL_ID, "threshold": 0.5}])
    assert filtered.fingerprint() == "d4e6534d765b8244"
    assert strategy_fingerprint(parse_strategy(strategy)) == "37dae70ccde186e1"
    assert "llm_reviews" not in spec.to_dict()


# ---- 設定 ----
def test_llm_reviews_round_trip_and_change_the_fingerprint() -> None:
    spec = make_spec(llm_reviews=[{"review_set_id": REVIEW_ID.upper()}])

    assert spec.to_dict()["llm_reviews"] == [{"review_set_id": REVIEW_ID}]
    assert spec_from_dict(spec.to_dict()) == spec
    assert spec.fingerprint() != make_spec().fingerprint()


@pytest.mark.parametrize(
    ("reviews", "message"),
    [
        ("x", "llm_reviews 必須是清單"),
        ([{"review_set_id": "x"}], "必須是審查的 UUID"),
        ([{"review_set_id": 3}], "review_set_id"),
        ([{"review_set_id": REVIEW_ID}] * 2, "不可重複"),
        ([{"review_set_id": REVIEW_ID}] * 5, "最多 4 個"),
        ([{"review_set_id": REVIEW_ID, "threshold": 1}], "threshold"),
    ],
)
def test_malformed_llm_reviews_are_rejected(reviews: Any, message: str) -> None:
    with pytest.raises(ValueError, match=message):
        make_spec(llm_reviews=reviews)


AI = {"ai_filters": [{"model_id": MODEL_ID, "threshold": 0.5}]}
LLM = {"llm_reviews": [{"review_set_id": REVIEW_ID}]}


@pytest.mark.parametrize(
    ("content", "modes"),
    [
        ({}, ()),
        (AI, (DecisionMode.ML_ASSISTED,)),
        (LLM, (DecisionMode.LLM_HYBRID,)),
        ({**AI, **LLM}, (DecisionMode.ML_ASSISTED, DecisionMode.LLM_HYBRID)),
    ],
)
def test_modes_are_derived_from_the_content(
    content: dict[str, Any], modes: tuple[DecisionMode, ...]
) -> None:
    assert make_spec(**content).compared_modes == modes


@pytest.mark.parametrize(
    ("mode", "content"), [("RULE_BASED", {}), ("ML_ASSISTED", AI), ("LLM_HYBRID", LLM)]
)
def test_a_stated_mode_must_match_the_content(mode: str, content: dict[str, Any]) -> None:
    spec: BacktestSpec = make_spec(decision_mode=mode, **content)
    assert spec == make_spec(**content)

    others = [item for item in ({}, AI, LLM, {**AI, **LLM}) if item != content]
    for other in others:
        with pytest.raises(ValueError, match="decision_mode"):
            make_spec(decision_mode=mode, **other)


@pytest.mark.parametrize("mode", ["LIVE", "", 1, ["RULE_BASED"]])
def test_unknown_modes_are_rejected(mode: Any) -> None:
    with pytest.raises(ValueError, match="decision_mode 必須是"):
        make_spec(decision_mode=mode)


def test_paper_trading_rejects_recorded_reviews() -> None:
    spec = make_spec(**LLM).to_dict()
    strategy = {key: value for key, value in spec.items() if key not in ("start", "end")}
    with pytest.raises(ValueError, match="模擬交易還不支援 llm_reviews"):
        parse_strategy(strategy)


# ---- 審查只能否決 ----
def simulated(signal: Any, review_gate: ReviewGate | None, **options: Any) -> Any:
    used = options.pop("spec", make_spec())
    rows = [FILL, TAKE_PROFIT]
    return simulate(used, {BTC: market(rows)}, [signal], review_gate=review_gate, **options)


def test_an_approved_setup_trades_exactly_like_the_baseline() -> None:
    signal = make_signal()
    approved = simulated(signal, gate_for(signal, True))
    assert len(approved.trades) == 1
    assert result_checksum(approved) == result_checksum(simulated(signal, None))


def test_rejected_and_unrecorded_setups_do_not_trade() -> None:
    signal = make_signal()
    for review_gate in (gate_for(signal, False), gate()):
        result = simulated(signal, review_gate)
        assert not result.trades
        assert result.decisions == {"reject:llm_review": 1}


@pytest.mark.parametrize(
    ("overrides", "spec", "reason"),
    [
        ({"status": SetupStatus.REJECTED}, {}, "reject:setup_rules"),
        ({}, {"decision": {"min_risk_reward": 5}}, "reject:risk_reward"),
        ({}, {"decision": {"max_stop_distance_pct": 1}}, "reject:stop_loss"),
        ({}, {"risk": {"max_total_exposure_pct": 1}}, None),
    ],
)
def test_approval_cannot_bypass_rules_or_risk(
    overrides: dict[str, Any], spec: dict[str, Any], reason: str | None
) -> None:
    signal = make_signal(**overrides)
    used = make_spec(**spec)
    result = simulated(signal, gate_for(signal, True), spec=used)
    assert not result.trades
    assert result.decisions == simulated(signal, None, spec=used).decisions
    if reason is not None:
        assert result.decisions == {reason: 1}


def test_a_model_veto_is_not_overridden_by_the_review() -> None:
    signal = make_signal()
    low_score = ModelFilter("m", 0.5, {signal.setup.setup_id: 0.1})
    result = simulated(signal, gate_for(signal, True), model_filter=low_score)
    assert result.decisions == {"reject:model_filter": 1}


# ---- 風險預覽 ----
def test_preview_matches_the_first_decision_of_a_backtest() -> None:
    spec = make_spec(execution={"taker_fee_pct": 0.05, "slippage_pct": 0.02})
    signal = make_signal()
    first = simulate_session(spec, {BTC: market([FILL])}, [signal]).decisions[0].decision
    assert preview_decision(spec, CONTRACT, signal) == first
    assert first.action is Action.BUY


def test_preview_reports_the_failed_rule() -> None:
    signal = make_signal(status=SetupStatus.REJECTED)
    assert preview_decision(make_spec(), CONTRACT, signal).reason == "setup_rules"
