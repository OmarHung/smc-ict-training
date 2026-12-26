"""審查的成對比較：什麼時候可以下結論。"""

from datetime import timedelta

import pytest

from app.modules.llm_evaluation.comparison import Conclusion, ReviewedSetup, compare_trading
from tests.fixtures.bars import BAR_START


def setups(count: int, *approvals_of: object) -> list[ReviewedSetup]:
    """單數筆賺 2R、雙數筆賠 1R；`approvals_of` 依序是每份審查對（是否獲利）的決定。"""
    found = []
    for index in range(count):
        is_win = index % 2 == 1
        approvals = tuple(rule(is_win) for rule in approvals_of)  # type: ignore[operator]
        moment = BAR_START + timedelta(hours=index)
        found.append(ReviewedSetup(f"s{index:03d}", moment, 2.0 if is_win else -1.0, approvals))
    return found


def everything(is_win: bool) -> bool:
    return True


def nothing(is_win: bool) -> bool:
    return False


def only_wins(is_win: bool) -> bool:
    return is_win


def only_losses(is_win: bool) -> bool:
    return not is_win


def test_filtering_losses_is_better_than_taking_everything() -> None:
    found = compare_trading(setups(60, everything, only_wins), is_evidence=True)
    assert found is not None
    first, second = found["reviews"]

    assert found["take_all"]["mean"] == pytest.approx(0.5)
    assert first["vs_take_all"]["mean"] == 0
    assert first["vs_first"] is None
    assert (first["approved_count"], second["approved_count"]) == (60, 30)
    assert second["vs_take_all"]["mean"] == pytest.approx(0.5)
    assert second["vs_take_all"]["differing_setups"] == 30
    assert second["vs_take_all"]["conclusion"] == Conclusion.BETTER
    assert second["vs_first"]["conclusion"] == Conclusion.BETTER
    assert second["vs_take_none"]["mean"] == pytest.approx(1.0)


def test_filtering_wins_is_worse() -> None:
    found = compare_trading(setups(60, everything, only_losses), is_evidence=True)
    assert found is not None
    assert found["reviews"][1]["vs_first"]["conclusion"] == Conclusion.WORSE


def test_no_difference_or_few_setups_is_insufficient() -> None:
    same = compare_trading(setups(60, everything, everything), is_evidence=True)
    few = compare_trading(setups(20, everything, only_wins), is_evidence=True)
    assert same is not None and few is not None
    assert same["reviews"][1]["vs_first"]["conclusion"] == Conclusion.INSUFFICIENT_DATA
    assert few["reviews"][1]["vs_first"]["conclusion"] == Conclusion.INSUFFICIENT_DATA


def test_an_interval_across_zero_is_not_a_conclusion() -> None:
    mixed = [
        ReviewedSetup(
            f"s{i:03d}", BAR_START + timedelta(hours=i), 1.0 if i % 4 < 2 else -1.0, (True, False)
        )
        for i in range(60)
    ]
    found = compare_trading(mixed, is_evidence=True)
    assert found is not None
    assert found["reviews"][1]["vs_first"]["conclusion"] == Conclusion.NO_CLEAR_DIFFERENCE


def test_numbers_that_are_not_evidence_never_get_a_conclusion() -> None:
    found = compare_trading(setups(60, everything, only_wins), is_evidence=False)
    assert found is not None
    assert found["reviews"][1]["vs_first"]["conclusion"] == Conclusion.NOT_EVIDENCE


def test_order_of_the_input_does_not_matter_and_empty_is_none() -> None:
    items = setups(40, nothing, only_wins)
    assert compare_trading(items, is_evidence=True) == compare_trading(
        items[::-1], is_evidence=True
    )
    assert compare_trading([], is_evidence=True) is None
    assert compare_trading(items[:1], is_evidence=True) is not None
