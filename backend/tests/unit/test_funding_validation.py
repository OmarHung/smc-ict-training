"""資金費率寫進資料庫之前的檢查：不是有限的數值、大到不合理的都不收。"""

from datetime import UTC, datetime, timedelta

import pytest

from app.modules.market_data.types import FundingRate
from app.modules.market_data.validation import MAX_ABS_FUNDING_RATE, usable_funding_rates

pytestmark = pytest.mark.unit

T0 = datetime(2026, 1, 1, tzinfo=UTC)


def rate(index: int, value: float, realized: float | None = None) -> FundingRate:
    return FundingRate(
        funding_time=T0 + timedelta(hours=8 * index), funding_rate=value, realized_rate=realized
    )


def test_ordinary_rates_are_all_kept_in_their_original_order() -> None:
    rates = [rate(0, 0.0001), rate(1, -0.00025, realized=-0.0002), rate(2, 0.0)]

    usable, rejected = usable_funding_rates(rates)

    assert usable == rates
    assert rejected == 0


@pytest.mark.parametrize("value", [float("nan"), float("inf"), float("-inf")])
def test_rate_that_is_not_a_finite_number_is_rejected(value: float) -> None:
    usable, rejected = usable_funding_rates([rate(0, 0.0001), rate(1, value)])

    assert usable == [rate(0, 0.0001)]
    assert rejected == 1


@pytest.mark.parametrize("value", [float("nan"), float("inf"), 5.0])
def test_unusable_realised_rate_rejects_the_whole_record(value: float) -> None:
    # 實際結算的費率是損益用的那一個：它有問題時，整筆都不能用
    usable, rejected = usable_funding_rates([rate(0, 0.0001, realized=value)])

    assert usable == []
    assert rejected == 1


def test_rate_larger_than_any_real_settlement_is_rejected() -> None:
    edge = MAX_ABS_FUNDING_RATE
    rates = [rate(0, edge), rate(1, -edge), rate(2, edge * 1.01), rate(3, -edge * 1.01)]

    usable, rejected = usable_funding_rates(rates)

    assert usable == rates[:2]
    assert rejected == 2


def test_nothing_in_gives_nothing_out() -> None:
    assert usable_funding_rates([]) == ([], 0)
