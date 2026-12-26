"""合約規格與部位大小：數量與價格的最小單位、依風險計算張數、保證金上限。

除非另外說明，合約是「一張 = 0.01 顆、價格最小單位 0.1、數量最小單位 0.01 張、最少 0.01 張」
（開發資料庫裡 BTC-USDT-SWAP 的規格），帳戶權益 10,000、可用保證金 10,000、槓桿 5 倍。
"""

import math

import pytest

from app.modules.risk_management.contract import ContractSpec
from app.modules.risk_management.sizing import (
    PositionSize,
    SizeRequest,
    SizingConfig,
    SizingMethod,
    SizingRejection,
    cap_to_risk,
    size_position,
)

pytestmark = pytest.mark.unit

BTC = ContractSpec(
    symbol="BTC-USDT-SWAP",
    contract_size=0.01,
    tick_size=0.1,
    lot_size=0.01,
    min_order_size=0.01,
    max_leverage=100.0,
)


def request(**overrides: float) -> SizeRequest:
    values = {
        "equity": 10_000.0,
        "available_margin": 10_000.0,
        "entry_price": 50_000.0,
        "stop_price": 49_500.0,
        "leverage": 5.0,
    }
    return SizeRequest(**{**values, **overrides})


def sized(config: SizingConfig = SizingConfig(), **overrides: float) -> PositionSize:
    result = size_position(BTC, config, request(**overrides))
    assert isinstance(result, PositionSize), result
    return result


def rejected(config: SizingConfig = SizingConfig(), **overrides: float) -> SizingRejection:
    result = size_position(BTC, config, request(**overrides))
    assert isinstance(result, SizingRejection), result
    return result


# ---- 合約規格 ----
def test_notional_is_contracts_times_contract_size_times_price() -> None:
    assert BTC.notional(2.0, 50_000.0) == pytest.approx(1_000.0)


def test_quantity_is_rounded_down_to_the_lot_size() -> None:
    assert BTC.round_quantity_down(1.239) == pytest.approx(1.23)


def test_quantity_already_on_the_lot_grid_is_not_reduced_by_float_noise() -> None:
    # 0.1 + 0.2 在浮點數裡是 0.30000000000000004；0.29 + 0.01 則略小於 0.3
    assert BTC.round_quantity_down(0.1 + 0.2) == 0.3
    assert BTC.round_quantity_down(0.29 + 0.01) == 0.3


def test_price_is_rounded_to_the_nearest_tick() -> None:
    assert BTC.round_price(50_000.04) == 50_000.0
    assert BTC.round_price(50_000.06) == 50_000.1


def test_rounded_price_has_no_float_noise() -> None:
    eth = ContractSpec("ETH-USDT-SWAP", 0.1, 0.01, 0.01, 0.01, 100.0)

    assert eth.round_price(3_456.789) == 3_456.79


@pytest.mark.parametrize(
    "field", ["contract_size", "tick_size", "lot_size", "min_order_size", "max_leverage"]
)
@pytest.mark.parametrize("value", [0.0, -1.0, math.nan, math.inf])
def test_contract_spec_rejects_non_positive_or_non_finite_values(field: str, value: float) -> None:
    values = {
        "contract_size": 0.01,
        "tick_size": 0.1,
        "lot_size": 0.01,
        "min_order_size": 0.01,
        "max_leverage": 100.0,
    }

    with pytest.raises(ValueError, match=field):
        ContractSpec("BTC-USDT-SWAP", **{**values, field: value})


# ---- 依風險計算張數 ----
def test_fixed_fractional_risks_the_configured_share_of_equity() -> None:
    # 風險預算 = 10,000 × 1% = 100；每張到停損虧 500 × 0.01 = 5 → 20 張
    size = sized()

    assert size.contracts == pytest.approx(20.0)
    assert size.risk_budget == pytest.approx(100.0)
    assert size.risk_amount == pytest.approx(100.0)
    assert size.notional == pytest.approx(10_000.0)
    assert size.margin == pytest.approx(2_000.0)
    assert not size.is_capped_by_margin


def test_fixed_risk_uses_the_same_amount_whatever_the_equity() -> None:
    config = SizingConfig(method=SizingMethod.FIXED_RISK, risk_amount=50.0)

    small, large = sized(config, equity=10_000.0), sized(config, equity=80_000.0)

    assert small.contracts == pytest.approx(10.0)
    assert large.contracts == pytest.approx(10.0)


def test_short_position_is_sized_by_the_same_distance() -> None:
    size = sized(entry_price=50_000.0, stop_price=50_500.0)

    assert size.contracts == pytest.approx(20.0)


def test_contracts_are_rounded_down_so_risk_never_exceeds_the_budget() -> None:
    # 每張虧 333 × 0.01 = 3.33 → 100 / 3.33 = 30.03 張 → 30.03（已在格線上）；改用 3.337
    size = sized(entry_price=50_000.0, stop_price=49_666.3)

    assert size.contracts == pytest.approx(29.96)
    assert size.risk_amount <= size.risk_budget
    assert size.risk_budget - size.risk_amount < 3.337 * 0.01 + 1e-9


def test_estimated_costs_are_part_of_the_risk() -> None:
    # 每顆的來回成本 60（約 0.06% × 2）：每張到停損虧 (500 + 60) × 0.01 = 5.6 → 17.85 張
    size = sized(cost_per_unit=60.0)

    assert size.contracts == pytest.approx(17.85)
    assert size.risk_amount == pytest.approx(17.85 * 5.6)


def test_size_is_capped_by_available_margin_times_leverage() -> None:
    # 停損很近：依風險要 200 張（名目 100,000），但 10,000 × 5 倍只能開 50,000 → 100 張
    size = sized(stop_price=49_950.0)

    assert size.is_capped_by_margin
    assert size.contracts == pytest.approx(100.0)
    assert size.margin == pytest.approx(10_000.0)
    assert size.risk_amount == pytest.approx(50.0)


def test_margin_cap_uses_available_margin_not_equity() -> None:
    size = sized(stop_price=49_950.0, available_margin=2_000.0)

    assert size.contracts == pytest.approx(20.0)


# ---- 成交價偏離之後的張數 ----
def test_size_is_reduced_when_the_fill_is_further_from_the_stop_than_planned() -> None:
    # 預計距離停損 7、實際 9：14.28 張 × 7 ÷ 9 = 11.106… → 11.10 張，停損虧 99.9（預算 100）
    contracts = cap_to_risk(BTC, 14.28, planned_distance=7.0, actual_distance=9.0)

    assert contracts == pytest.approx(11.10)
    assert contracts * 9.0 <= 14.28 * 7.0


@pytest.mark.parametrize("actual", [7.0, 5.0, 0.5])
def test_size_is_never_increased_when_the_fill_is_closer_to_the_stop(actual: float) -> None:
    assert cap_to_risk(BTC, 14.28, planned_distance=7.0, actual_distance=actual) == 14.28


# ---- 拒絕 ----
def test_size_below_the_minimum_order_is_rejected() -> None:
    config = SizingConfig(method=SizingMethod.FIXED_RISK, risk_amount=0.04)

    problem = rejected(config)

    assert problem.code == "below_min_order"
    assert "0.01" in problem.detail


def test_no_available_margin_is_rejected() -> None:
    assert rejected(available_margin=0.0).code == "no_margin"


def test_non_positive_equity_is_rejected() -> None:
    assert rejected(equity=0.0).code == "no_equity"


@pytest.mark.parametrize(
    "overrides",
    [
        {"entry_price": 50_000.0, "stop_price": 50_000.0},
        {"entry_price": 0.0},
        {"stop_price": -1.0},
        {"entry_price": math.nan},
    ],
)
def test_unusable_prices_are_rejected(overrides: dict[str, float]) -> None:
    assert rejected(**overrides).code == "invalid_prices"


# ---- 設定的檢查 ----
@pytest.mark.parametrize("risk_pct", [0.0, -1.0, 100.1, math.nan])
def test_risk_pct_must_be_a_sensible_percentage(risk_pct: float) -> None:
    with pytest.raises(ValueError, match="risk_pct"):
        SizingConfig(risk_pct=risk_pct)


def test_fixed_risk_requires_an_amount() -> None:
    with pytest.raises(ValueError, match="risk_amount"):
        SizingConfig(method=SizingMethod.FIXED_RISK)


@pytest.mark.parametrize("leverage", [0.0, -2.0, math.inf])
def test_leverage_must_be_positive(leverage: float) -> None:
    with pytest.raises(ValueError, match="leverage"):
        request(leverage=leverage)
