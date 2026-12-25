"""時間序列資料集切分的測試：依時間切分、purge / embargo、walk-forward、重疊檢查、平均唯一性。

測試用的樣本以「基準時刻之後第幾個小時成立、標籤幾個小時之後有結果」描述。
`hourly(n)` 是每小時一個、標籤剛好在下一個樣本成立時有結果的樣本（彼此不重疊）。
"""

import random
import time
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from itertools import pairwise

import pytest

from app.modules.datasets.splits import (
    SampleSpan,
    SplitAssignment,
    SplitRole,
    average_uniqueness,
    chronological_split,
    find_overlaps,
    walk_forward_splits,
)

pytestmark = pytest.mark.unit

BASE = datetime(2026, 3, 2, tzinfo=UTC)
TRAIN, VALIDATION, TEST, PURGED = (
    SplitRole.TRAIN,
    SplitRole.VALIDATION,
    SplitRole.TEST,
    SplitRole.PURGED,
)


def at(hours: float) -> datetime:
    return BASE + timedelta(hours=hours)


def span(sample_id: str, start_hour: float, hours: float = 1.0) -> SampleSpan:
    return SampleSpan(sample_id, at(start_hour), at(start_hour + hours))


def hourly(count: int, **lengths: float) -> list[SampleSpan]:
    """`s00`、`s01`…每小時一個；`lengths` 可以指定個別樣本的標籤長度（小時），例如 `s05=3`。"""
    names = [f"s{index:02d}" for index in range(count)]
    return [span(name, index, lengths.get(name, 1.0)) for index, name in enumerate(names)]


def roles(assignments: list[SplitAssignment], fold: int | None = None) -> dict[str, SplitRole]:
    return {item.sample_id: item.role for item in assignments if item.fold == fold}


def ids_with(
    assignments: list[SplitAssignment], role: SplitRole, fold: int | None = None
) -> list[str]:
    return [item.sample_id for item in assignments if item.role is role and item.fold == fold]


def names(first: int, last: int) -> list[str]:
    """`s{first}` 到 `s{last}`（含）。"""
    return [f"s{index:02d}" for index in range(first, last + 1)]


class TestSampleSpan:
    def test_label_cannot_be_known_before_the_sample_exists(self) -> None:
        with pytest.raises(ValueError, match="end"):
            SampleSpan("a", at(2), at(1))

    def test_label_known_at_the_same_moment_is_allowed(self) -> None:
        assert SampleSpan("a", at(1), at(1)).end == at(1)

    @pytest.mark.parametrize("field", ["start", "end"])
    def test_times_must_carry_a_timezone(self, field: str) -> None:
        moments = {"start": at(1), "end": at(2)}
        moments[field] = moments[field].replace(tzinfo=None)

        with pytest.raises(ValueError, match="時區"):
            SampleSpan("a", **moments)


class TestChronologicalSplit:
    def test_samples_are_cut_into_three_consecutive_segments_by_count(self) -> None:
        result = chronological_split(hourly(20))

        assert ids_with(result, TRAIN) == names(0, 13)
        assert ids_with(result, VALIDATION) == names(14, 16)
        assert ids_with(result, TEST) == names(17, 19)
        assert all(item.fold is None and item.reason is None for item in result)

    def test_input_order_does_not_matter(self) -> None:
        samples = hourly(20)
        shuffled = random.Random(5).sample(samples, len(samples))

        assert chronological_split(shuffled) == chronological_split(samples)

    def test_samples_starting_at_the_same_moment_are_ordered_by_id(self) -> None:
        # 四個樣本同時成立：邊界落在它們中間時，由 sample_id 決定誰在前面
        samples = [span(name, 0, 0) for name in ("d", "b", "c", "a")]

        result = chronological_split(samples, train=0.5, validation=0.25, test=0.25)

        assert [(item.sample_id, item.role) for item in result] == [
            ("a", TRAIN),
            ("b", TRAIN),
            ("c", VALIDATION),
            ("d", TEST),
        ]

    def test_validation_share_can_be_zero(self) -> None:
        result = chronological_split(hourly(10), train=0.8, validation=0.0, test=0.2)

        assert ids_with(result, TRAIN) == names(0, 7)
        assert ids_with(result, TEST) == names(8, 9)
        assert ids_with(result, VALIDATION) == []

    def test_leftover_from_rounding_goes_to_the_training_segment(self) -> None:
        # 10 筆 × 0.15 = 1.5：驗證與測試各 1 筆（無條件捨去），其餘 8 筆是訓練
        result = chronological_split(hourly(10))

        assert ids_with(result, TRAIN) == names(0, 7)
        assert ids_with(result, VALIDATION) == ["s08"]
        assert ids_with(result, TEST) == ["s09"]

    def test_shares_that_only_sum_to_one_within_rounding_error_are_accepted(self) -> None:
        assert 0.6 + 0.3 + 0.1 != 1.0

        result = chronological_split(hourly(10), train=0.6, validation=0.3, test=0.1)

        assert len(ids_with(result, VALIDATION)) == 3 and len(ids_with(result, TEST)) == 1


class TestPurgeAndEmbargo:
    def test_label_ending_exactly_when_the_next_segment_starts_is_kept(self) -> None:
        result = chronological_split(hourly(20))  # s13 的標籤在 14 時有結果，驗證集從 14 時開始

        assert roles(result)["s13"] is TRAIN
        assert ids_with(result, PURGED) == []

    def test_training_sample_whose_label_reaches_into_validation_is_purged(self) -> None:
        result = chronological_split(hourly(20, s13=1.5, s10=5))

        purged = {item.sample_id: item.reason for item in result if item.role is PURGED}
        assert set(purged) == {"s10", "s13"}
        assert all(reason is not None and "驗證集" in reason for reason in purged.values())
        assert roles(result)["s12"] is TRAIN

    def test_validation_sample_whose_label_reaches_into_test_is_purged(self) -> None:
        result = chronological_split(hourly(20, s15=3))

        (purged,) = [item for item in result if item.role is PURGED]
        assert purged.sample_id == "s15"
        assert purged.reason is not None and "測試集" in purged.reason

    def test_training_boundary_is_the_first_validation_sample_even_if_it_is_purged(self) -> None:
        # s14 是驗證集的第一筆，自己因為伸進測試集而被剔除；訓練集仍然以它的起點為界
        result = chronological_split(hourly(20, s14=10, s13=1.5))

        assert ids_with(result, PURGED) == ["s13", "s14"]

    def test_test_segment_is_never_purged(self) -> None:
        result = chronological_split(hourly(20, s17=100, s19=100))

        assert ids_with(result, TEST) == names(17, 19)

    def test_embargo_widens_the_purge_on_the_earlier_side(self) -> None:
        # 1.5 小時的 embargo：標籤結束後 1.5 小時內就是下一段起點的樣本也剔除
        result = chronological_split(hourly(20), embargo=timedelta(hours=1.5))

        assert ids_with(result, PURGED) == ["s12", "s13", "s15", "s16"]
        assert ids_with(result, TRAIN) == names(0, 11)
        assert ids_with(result, VALIDATION) == ["s14"]
        assert ids_with(result, TEST) == names(17, 19)  # 下一段開頭的樣本不受影響

    def test_embargo_reason_is_told_apart_from_a_crossing_label(self) -> None:
        # s11 的標籤到 14.5 時（跨越 14 時的邊界）；s13、s16 的標籤剛好在邊界結束（只違反 embargo）
        result = chronological_split(hourly(20, s11=3.5), embargo=timedelta(hours=1))

        reasons = {item.sample_id: item.reason for item in result if item.role is PURGED}
        assert set(reasons) == {"s11", "s13", "s16"}
        assert reasons["s11"] is not None and "跨越" in reasons["s11"]
        assert reasons["s13"] is not None and "embargo" in reasons["s13"]

    def test_purging_a_whole_segment_is_an_error(self) -> None:
        samples = [span(f"s{index:02d}", index, 10) for index in range(20)]

        with pytest.raises(ValueError, match="驗證集"):
            chronological_split(samples)


class TestChronologicalSplitValidation:
    def test_too_few_samples_reports_how_many_are_needed(self) -> None:
        with pytest.raises(ValueError, match="至少需要 7 筆"):
            chronological_split(hourly(6))

    def test_the_reported_minimum_is_enough(self) -> None:
        result = chronological_split(hourly(7))

        assert [len(ids_with(result, role)) for role in (TRAIN, VALIDATION, TEST)] == [5, 1, 1]

    def test_minimum_without_a_validation_segment(self) -> None:
        with pytest.raises(ValueError, match="至少需要 10 筆"):
            chronological_split(hourly(9), train=0.9, validation=0.0, test=0.1)

    def test_no_samples_at_all(self) -> None:
        with pytest.raises(ValueError, match="至少需要 7 筆"):
            chronological_split([])

    @pytest.mark.parametrize(
        ("train", "validation", "test"),
        [
            pytest.param(0.7, 0.2, 0.2, id="sum-above-one"),
            pytest.param(0.5, 0.2, 0.2, id="sum-below-one"),
            pytest.param(0.0, 0.5, 0.5, id="no-training"),
            pytest.param(0.5, 0.5, 0.0, id="no-test"),
            pytest.param(0.8, -0.1, 0.3, id="negative-validation"),
            pytest.param(1.2, 0.0, -0.2, id="negative-test"),
            pytest.param(float("nan"), 0.15, 0.15, id="nan"),
            pytest.param(1e-9, 0.5, 0.5, id="training-share-lost-in-rounding"),
            pytest.param(0.5, 1e-9, 0.5, id="validation-share-lost-in-rounding"),
        ],
    )
    def test_shares_must_be_positive_and_sum_to_one(
        self, train: float, validation: float, test: float
    ) -> None:
        with pytest.raises(ValueError, match="比例"):
            chronological_split(hourly(20), train=train, validation=validation, test=test)

    def test_embargo_cannot_be_negative(self) -> None:
        with pytest.raises(ValueError, match="embargo"):
            chronological_split(hourly(20), embargo=timedelta(hours=-1))

    def test_sample_ids_must_be_unique(self) -> None:
        samples = [*hourly(20), span("s03", 30)]

        with pytest.raises(ValueError, match="sample_id"):
            chronological_split(samples)


class TestWalkForward:
    def test_expanding_folds_train_on_everything_before_each_test_block(self) -> None:
        result = walk_forward_splits(hourly(10), folds=2, test_size=2, min_train_size=3)

        assert ids_with(result, TEST, fold=0) == ["s06", "s07"]
        assert ids_with(result, TRAIN, fold=0) == names(0, 5)
        assert ids_with(result, TEST, fold=1) == ["s08", "s09"]
        assert ids_with(result, TRAIN, fold=1) == names(0, 7)
        assert {item.fold for item in result} == {0, 1}

    def test_rolling_folds_train_on_the_most_recent_samples_only(self) -> None:
        result = walk_forward_splits(
            hourly(10), folds=2, test_size=2, min_train_size=3, mode="rolling"
        )

        assert ids_with(result, TRAIN, fold=0) == names(3, 5)
        assert ids_with(result, TRAIN, fold=1) == names(5, 7)
        assert "s00" not in roles(result, fold=0)  # 不屬於這一折任何角色的樣本不回傳

    def test_test_blocks_are_the_last_samples_and_do_not_overlap(self) -> None:
        result = walk_forward_splits(hourly(20), folds=4, test_size=3, min_train_size=5)

        tested = [item.sample_id for item in result if item.role is TEST]
        assert tested == names(8, 19)
        assert len(set(tested)) == len(tested)

    def test_same_sample_is_tested_in_one_fold_and_trained_on_in_the_next(self) -> None:
        result = walk_forward_splits(hourly(10), folds=2, test_size=2, min_train_size=3)

        assert (roles(result, fold=0)["s06"], roles(result, fold=1)["s06"]) == (TEST, TRAIN)

    def test_training_samples_reaching_into_the_test_block_are_purged_per_fold(self) -> None:
        # s05 的標籤在 7 時有結果：第 0 折的測試從 6 時開始（剔除），第 1 折從 8 時開始（可以用）
        result = walk_forward_splits(hourly(10, s05=2), folds=2, test_size=2, min_train_size=3)

        assert (roles(result, fold=0)["s05"], roles(result, fold=1)["s05"]) == (PURGED, TRAIN)
        (purged,) = [item for item in result if item.role is PURGED]
        assert purged.reason is not None and "測試集" in purged.reason

    def test_embargo_applies_to_every_fold(self) -> None:
        result = walk_forward_splits(
            hourly(10), folds=2, test_size=2, min_train_size=3, embargo=timedelta(hours=1.5)
        )

        assert ids_with(result, PURGED, fold=0) == ["s04", "s05"]
        assert ids_with(result, PURGED, fold=1) == ["s06", "s07"]
        assert ids_with(result, TRAIN, fold=0) == names(0, 3)

    def test_first_fold_without_enough_training_samples_is_an_error(self) -> None:
        with pytest.raises(ValueError, match="至少需要 7 筆"):
            walk_forward_splits(hourly(6), folds=2, test_size=2, min_train_size=3)

    def test_exactly_enough_samples_is_accepted(self) -> None:
        result = walk_forward_splits(hourly(7), folds=2, test_size=2, min_train_size=3)

        assert ids_with(result, TRAIN, fold=0) == names(0, 2)

    def test_fold_whose_training_samples_are_all_purged_is_an_error(self) -> None:
        samples = [span(f"s{index:02d}", index, 20) for index in range(10)]

        with pytest.raises(ValueError, match="訓練集"):
            walk_forward_splits(samples, folds=2, test_size=2, min_train_size=3)

    @pytest.mark.parametrize(
        "options",
        [
            pytest.param({"folds": 0}, id="no-folds"),
            pytest.param({"test_size": 0}, id="empty-test-block"),
            pytest.param({"min_train_size": 0}, id="no-training"),
            pytest.param({"mode": "sliding"}, id="unknown-mode"),
            pytest.param({"embargo": timedelta(seconds=-1)}, id="negative-embargo"),
        ],
    )
    def test_invalid_options_are_rejected(self, options: dict[str, object]) -> None:
        defaults: dict[str, object] = {"folds": 2, "test_size": 2, "min_train_size": 3}

        with pytest.raises(ValueError, match=next(iter(options))):
            walk_forward_splits(hourly(10), **{**defaults, **options})  # type: ignore[arg-type]


class TestFindOverlaps:
    def test_output_of_a_chronological_split_has_no_overlap(self) -> None:
        samples = hourly(20, s10=5, s15=3)

        assert find_overlaps(samples, chronological_split(samples)) == []

    def test_training_label_ending_after_a_test_sample_starts_is_reported(self) -> None:
        samples = [span("a", 0, 5), span("b", 1), span("c", 2)]
        assignments = [
            SplitAssignment("a", TRAIN),
            SplitAssignment("b", TRAIN),
            SplitAssignment("c", TEST),
        ]

        (problem,) = find_overlaps(samples, assignments)

        assert "訓練集" in problem and "測試集" in problem
        assert "a" in problem and "c" in problem

    def test_training_label_ending_after_a_validation_sample_starts_is_reported(self) -> None:
        samples = [span("a", 0, 1.5), span("b", 1), span("c", 2)]
        assignments = [
            SplitAssignment("a", TRAIN),
            SplitAssignment("b", VALIDATION),
            SplitAssignment("c", TEST),
        ]

        (problem,) = find_overlaps(samples, assignments)

        assert "訓練集" in problem and "驗證集" in problem

    def test_validation_label_ending_after_a_test_sample_starts_is_reported(self) -> None:
        samples = [span("a", 0), span("b", 1, 2), span("c", 2)]
        assignments = [
            SplitAssignment("a", TRAIN),
            SplitAssignment("b", VALIDATION),
            SplitAssignment("c", TEST),
        ]

        (problem,) = find_overlaps(samples, assignments)

        assert "驗證集" in problem and "測試集" in problem

    def test_segments_out_of_time_order_are_reported(self) -> None:
        samples = [span("late", 5), span("early", 1)]
        assignments = [SplitAssignment("late", TRAIN), SplitAssignment("early", TEST)]

        problems = find_overlaps(samples, assignments)

        assert any("順序" in problem for problem in problems)

    def test_sample_with_two_roles_in_the_same_fold_is_reported(self) -> None:
        # 零長度的樣本同時在訓練與測試：時間上沒有「晚於」，但同一筆資料兩邊都有
        samples = [span("a", 0, 0)]
        assignments = [SplitAssignment("a", TRAIN), SplitAssignment("a", TEST)]

        problems = find_overlaps(samples, assignments)

        assert len(problems) == 1 and "a" in problems[0]

    def test_assignment_for_an_unknown_sample_is_reported(self) -> None:
        problems = find_overlaps([span("a", 0)], [SplitAssignment("ghost", TRAIN)])

        assert len(problems) == 1 and "ghost" in problems[0]

    def test_purged_samples_are_not_checked(self) -> None:
        samples = [span("a", 0, 5), span("b", 1), span("c", 2)]
        assignments = [
            SplitAssignment("a", PURGED, reason="標籤區間跨越邊界"),
            SplitAssignment("b", TRAIN),
            SplitAssignment("c", TEST),
        ]

        assert find_overlaps(samples, assignments) == []

    def test_each_fold_is_checked_on_its_own(self) -> None:
        samples = hourly(10, s05=2)
        clean = walk_forward_splits(samples, folds=2, test_size=2, min_train_size=3)
        broken = [
            replace(item, role=TRAIN, reason=None) if item.role is PURGED else item
            for item in clean
        ]

        problems = find_overlaps(samples, broken)

        assert find_overlaps(samples, clean) == []
        assert len(problems) == 1 and "第 0 折" in problems[0] and "s05" in problems[0]


def random_samples(generator: random.Random, count: int) -> list[SampleSpan]:
    """成立時間隨機（會有同時成立的）、標籤長度從 0 到 4 小時不等的樣本。"""
    samples = []
    for index in range(count):
        start = BASE + timedelta(minutes=15 * generator.randrange(count * 2))
        length = timedelta(minutes=generator.choice([0, 15, 30, 60, 240]))
        samples.append(SampleSpan(f"s{index:04d}", start, start + length))
    return samples


class TestSplitsNeverOverlap:
    """兩個切分函式的輸出，不論樣本長什麼樣，都必須通過 `find_overlaps`。"""

    @pytest.mark.parametrize("seed", range(8))
    def test_chronological_split_of_random_samples(self, seed: int) -> None:
        generator = random.Random(seed)
        samples = random_samples(generator, 300)
        embargo = timedelta(minutes=generator.choice([0, 30, 180]))
        validation = generator.choice([0.0, 0.15])

        result = chronological_split(
            samples, train=0.85 - validation, validation=validation, test=0.15, embargo=embargo
        )

        assert find_overlaps(samples, result) == []
        assert sorted(item.sample_id for item in result) == sorted(s.sample_id for s in samples)
        assert ids_with(result, PURGED) != []  # 確實有需要剔除的樣本

    @pytest.mark.parametrize("seed", range(8))
    @pytest.mark.parametrize("mode", ["expanding", "rolling"])
    def test_walk_forward_splits_of_random_samples(self, seed: int, mode: str) -> None:
        generator = random.Random(seed)
        samples = random_samples(generator, 300)
        embargo = timedelta(minutes=generator.choice([0, 30, 180]))

        result = walk_forward_splits(
            samples,
            folds=5,
            test_size=20,
            min_train_size=100,
            mode=mode,  # type: ignore[arg-type]
            embargo=embargo,
        )

        assert find_overlaps(samples, result) == []
        assert {item.fold for item in result} == set(range(5))
        assert any(item.role is PURGED for item in result)

    @pytest.mark.parametrize("seed", range(8))
    def test_putting_the_purged_samples_back_is_caught(self, seed: int) -> None:
        samples = random_samples(random.Random(seed), 300)
        result = walk_forward_splits(samples, folds=5, test_size=20, min_train_size=100)
        unpurged = [replace(item, role=TRAIN) if item.role is PURGED else item for item in result]

        assert find_overlaps(samples, unpurged) != []


def slow_average_uniqueness(samples: list[SampleSpan]) -> dict[str, float]:
    """對照組：照定義逐段計算，每一小段都重新數一次有幾個樣本涵蓋它。"""
    result: dict[str, float] = {}
    for sample in samples:
        if sample.start == sample.end:
            covering = [other for other in samples if other.start <= sample.start <= other.end]
            result[sample.sample_id] = 1 / len(covering)
            continue
        moments = sorted(
            {
                moment
                for other in samples
                for moment in (other.start, other.end)
                if sample.start <= moment <= sample.end
            }
        )
        weighted = 0.0
        for left, right in pairwise(moments):
            concurrent = [o for o in samples if o.start <= left and o.end >= right]
            weighted += (right - left).total_seconds() / len(concurrent)
        result[sample.sample_id] = weighted / (sample.end - sample.start).total_seconds()
    return result


class TestAverageUniqueness:
    def test_samples_that_do_not_overlap_are_fully_unique(self) -> None:
        assert average_uniqueness(hourly(5)) == {f"s{index:02d}": 1.0 for index in range(5)}

    def test_two_samples_over_the_same_interval_share_it_equally(self) -> None:
        assert average_uniqueness([span("a", 0, 2), span("b", 0, 2)]) == {"a": 0.5, "b": 0.5}

    def test_partial_overlap_is_weighted_by_duration(self) -> None:
        # a 佔 0–2 時、b 佔 1–3 時：各有一半的時間是兩個樣本並行
        assert average_uniqueness([span("a", 0, 2), span("b", 1, 2)]) == {"a": 0.75, "b": 0.75}

    def test_nested_sample_is_less_unique_than_the_one_around_it(self) -> None:
        # a 佔 0–4 時，b 佔其中的 1–2 時：a = (1 + 0.5 + 2) / 4
        assert average_uniqueness([span("a", 0, 4), span("b", 1, 1)]) == {"a": 0.875, "b": 0.5}

    def test_three_way_overlap(self) -> None:
        result = average_uniqueness([span("a", 0, 3), span("b", 0, 3), span("c", 0, 3)])

        assert result == pytest.approx({"a": 1 / 3, "b": 1 / 3, "c": 1 / 3})

    def test_zero_length_sample_alone_is_fully_unique(self) -> None:
        assert average_uniqueness([span("a", 0, 0)]) == {"a": 1.0}

    def test_zero_length_sample_counts_every_sample_covering_its_moment(self) -> None:
        # p 在 1 時：被 a（0–2 時）涵蓋，也碰到 b 的結尾（0–1 時）與 c 的開頭（1–2 時）
        samples = [span("a", 0, 2), span("b", 0, 1), span("c", 1, 1), span("p", 1, 0)]

        assert average_uniqueness(samples)["p"] == 0.25

    def test_zero_length_samples_at_the_same_moment_share_it(self) -> None:
        assert average_uniqueness([span("a", 1, 0), span("b", 1, 0)]) == {"a": 0.5, "b": 0.5}

    def test_zero_length_samples_do_not_dilute_the_others(self) -> None:
        with_points = [span("a", 0, 2), span("p", 1, 0), span("q", 1, 0)]

        assert average_uniqueness(with_points)["a"] == 1.0

    def test_no_samples(self) -> None:
        assert average_uniqueness([]) == {}

    def test_sample_ids_must_be_unique(self) -> None:
        with pytest.raises(ValueError, match="sample_id"):
            average_uniqueness([span("a", 0), span("a", 5)])

    @pytest.mark.parametrize("seed", range(5))
    def test_result_matches_the_definition_computed_segment_by_segment(self, seed: int) -> None:
        samples = random_samples(random.Random(seed), 80)

        result = average_uniqueness(samples)

        assert result == pytest.approx(slow_average_uniqueness(samples))
        assert all(0 < value <= 1 for value in result.values())
        assert min(result.values()) < 0.5 < max(result.values())  # 重疊多與重疊少的都有

    def test_five_thousand_samples_finish_quickly(self) -> None:
        generator = random.Random(11)
        samples = []
        for index in range(5000):
            start = BASE + timedelta(seconds=generator.randrange(30 * 86400))
            length = timedelta(seconds=generator.randrange(0, 3 * 86400))  # 大量重疊
            samples.append(SampleSpan(f"s{index}", start, start + length))

        started = time.perf_counter()
        result = average_uniqueness(samples)
        elapsed = time.perf_counter() - started

        assert elapsed < 5.0
        assert len(result) == 5000
        assert all(0 < value <= 1 for value in result.values())
