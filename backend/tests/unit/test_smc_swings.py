"""Swing High / Low 偵測：用高低點可以事先推算的合成 K 線驗證。"""

import pytest

from app.modules.smc.swings import SwingDetector
from app.modules.smc.types import PendingSwing, Scope, SwingKind, SwingLabel, SwingPoint
from tests.fixtures.bars import bar_time, close_time, hlc_bars

pytestmark = pytest.mark.unit


def detect(rows: list[tuple[float, float, float]], left: int = 2, right: int = 2) -> list:
    """回傳 [(送入第幾根 K 線時確認, SwingPoint)]。"""
    detector = SwingDetector(left, right, Scope.INTERNAL)
    found: list[tuple[int, SwingPoint]] = []
    for index, bar in enumerate(hlc_bars(rows)):
        found.extend((index, swing) for swing in detector.update(bar))
    return found


def flat(highs: list[float]) -> list[tuple[float, float, float]]:
    """只關心高點的案例：低點固定且逐根墊高，不會形成任何 Swing Low。"""
    return [(high, 1.0 + index * 0.01, high - 0.5) for index, high in enumerate(highs)]


def test_swing_high_is_confirmed_only_after_the_right_side_bars_close() -> None:
    # 高點 5 在第 2 根；右邊需要 2 根，所以到第 4 根收盤才能確認
    found = detect(flat([1, 2, 5, 3, 2]))

    assert len(found) == 1
    confirmed_on, swing = found[0]
    assert confirmed_on == 4
    assert (swing.kind, swing.price) == (SwingKind.HIGH, 5)
    assert swing.time == bar_time(2)
    assert swing.confirmed_at == close_time(4)


def test_nothing_is_reported_before_the_right_side_is_complete() -> None:
    assert detect(flat([1, 2, 5, 3])) == []


def test_swing_low_mirrors_swing_high() -> None:
    rows = [(10.0, low, low + 0.5) for low in (9, 8, 5, 7, 8)]

    found = detect(rows)

    assert [(i, s.kind, s.price) for i, s in found] == [(4, SwingKind.LOW, 5)]
    assert found[0][1].time == bar_time(2)


def test_equal_highs_produce_a_single_swing_at_the_first_one() -> None:
    # 左側嚴格大於、右側允許相等：平台只會標記第一根
    found = detect(flat([1, 2, 5, 5, 3, 2]))

    assert [(s.price, s.time) for _, s in found] == [(5, bar_time(2))]


def test_bar_that_only_matches_the_left_side_high_is_not_a_swing() -> None:
    # 第 2 根的高點與左邊第 0 根相等，不是「嚴格高於左側」
    assert detect(flat([5, 2, 5, 3, 2])) == []


def test_window_size_follows_the_configured_left_and_right() -> None:
    highs = [1, 2, 3, 9, 4, 3, 2]

    wide = detect(flat(highs), left=3, right=3)
    narrow = detect(flat(highs), left=1, right=1)

    assert [(i, s.price) for i, s in wide] == [(6, 9)]
    assert [(i, s.price) for i, s in narrow] == [(4, 9)]


def test_outside_bar_can_be_both_a_swing_high_and_a_swing_low() -> None:
    rows = [(10, 8, 9), (11, 7.5, 9), (15, 3, 9), (11, 7, 9), (10, 8, 9)]

    kinds = {swing.kind for _, swing in detect(rows)}

    assert kinds == {SwingKind.HIGH, SwingKind.LOW}


def test_swings_are_labelled_against_the_previous_swing_of_the_same_kind() -> None:
    # 高點依序為 5、8（HH）、6（LH）、6（EQH）
    highs = [1, 5, 2, 1, 8, 3, 2, 6, 3, 2, 6, 3, 2]

    labels = [swing.label for _, swing in detect(flat(highs), left=1, right=1)]

    assert labels == [None, SwingLabel.HH, SwingLabel.LH, SwingLabel.EQH]


def test_swing_lows_are_labelled_hl_and_ll() -> None:
    lows = [9, 5, 8, 9, 6, 8, 9, 4, 8, 9]
    rows = [(10.0, low, low + 0.5) for low in lows]

    labels = [swing.label for _, swing in detect(rows, left=1, right=1)]

    assert labels == [None, SwingLabel.HL, SwingLabel.LL]


def test_detector_reports_the_scope_it_was_created_with() -> None:
    detector = SwingDetector(1, 1, Scope.EXTERNAL)

    swings = [swing for bar in hlc_bars(flat([1, 5, 2])) for swing in detector.update(bar)]

    assert [swing.scope for swing in swings] == [Scope.EXTERNAL]


def test_bars_must_arrive_in_chronological_order() -> None:
    detector = SwingDetector(1, 1, Scope.INTERNAL)
    first, second = hlc_bars(flat([1, 2]))
    detector.update(second)

    with pytest.raises(ValueError, match="時間順序"):
        detector.update(first)


class TestPendingSwings:
    """尚未確認的候選：只供顯示，與已確認的 Swing 是不同的型別，不會出現在引擎回報的結果裡。"""

    def pending_after(self, highs: list[float], right: int = 2) -> list[PendingSwing]:
        detector = SwingDetector(2, right, Scope.INTERNAL)
        for bar in hlc_bars(flat(highs)):
            detector.update(bar)
        return detector.pending()

    def test_new_high_is_a_candidate_until_the_right_side_closes(self) -> None:
        (candidate,) = self.pending_after([1, 2, 5])

        assert (candidate.kind, candidate.price, candidate.time) == (SwingKind.HIGH, 5, bar_time(2))
        assert candidate.bars_remaining == 2

    def test_candidate_counts_down_as_bars_close_below_it(self) -> None:
        (candidate,) = self.pending_after([1, 2, 5, 3])

        assert (candidate.price, candidate.bars_remaining) == (5, 1)

    def test_confirmed_swing_is_no_longer_pending(self) -> None:
        assert self.pending_after([1, 2, 5, 3, 2]) == []

    def test_candidate_disappears_when_a_later_bar_exceeds_it(self) -> None:
        candidates = self.pending_after([1, 2, 5, 3, 6])

        assert [(item.price, item.bars_remaining) for item in candidates] == [(6, 2)]

    def test_no_candidates_before_the_left_side_is_available(self) -> None:
        assert self.pending_after([1, 5]) == []
