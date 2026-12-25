"""資料集的組裝：篩選 → 跨商品依時間切分（purge / embargo）→ 樣本權重 → 內容雜湊。"""

import random
from dataclasses import replace

import pytest

from app.core.trading import TradeDirection
from app.modules.datasets.assembly import AssembledDataset, assemble
from app.modules.datasets.regime import Regime, TrendRegime, VolatilityRegime
from app.modules.datasets.splits import SplitRole
from app.modules.labels.types import LabelOutcome
from app.modules.setups.types import SetupStatus
from tests.fixtures.datasets import (
    BTC,
    ETH,
    alternating,
    at,
    make_build,
    make_sample,
    recipe,
)

pytestmark = pytest.mark.unit

TRAIN, VALIDATION, TEST, PURGED = (
    SplitRole.TRAIN,
    SplitRole.VALIDATION,
    SplitRole.TEST,
    SplitRole.PURGED,
)


def roles(dataset: AssembledDataset) -> list[SplitRole | None]:
    return [item.role for item in dataset.samples]


def by_time(dataset: AssembledDataset) -> dict[float, SplitRole | None]:
    """成立時間（測試起點之後第幾個小時）→ 去向。"""
    return {
        (item.setup.detected_at - at(0)).total_seconds() / 3600: item.role
        for item in dataset.samples
    }


class TestChronologicalSplit:
    def test_samples_are_split_by_time_into_train_validation_test(self) -> None:
        dataset = assemble(recipe(), [make_build(BTC, alternating(20))])

        assert roles(dataset) == [TRAIN] * 14 + [VALIDATION] * 3 + [TEST] * 3

    def test_split_is_joint_across_symbols(self) -> None:
        # BTC 在偶數小時、ETH 在奇數小時成立：切分只看時間，不看商品
        bitcoin = [make_sample(hours, lasts=0.5) for hours in range(0, 20, 2)]
        ether = [make_sample(hours, symbol=ETH, lasts=0.5) for hours in range(1, 20, 2)]

        dataset = assemble(recipe(), [make_build(BTC, bitcoin), make_build(ETH, ether)])

        assert [item.symbol for item in dataset.samples[:4]] == [BTC, ETH, BTC, ETH]
        assert roles(dataset) == [TRAIN] * 14 + [VALIDATION] * 3 + [TEST] * 3

    def test_order_of_the_symbol_builds_does_not_matter(self) -> None:
        bitcoin = make_build(BTC, alternating(12))
        ether = make_build(ETH, alternating(12, symbol=ETH, every=2.5))

        one = assemble(recipe(), [bitcoin, ether])
        other = assemble(recipe(), [ether, bitcoin])

        assert one.samples == other.samples
        assert one.checksum == other.checksum

    def test_training_sample_whose_label_ends_inside_validation_is_purged(self) -> None:
        # 第 13 筆（第 26 小時成立）要 5 小時後才有結果，晚於驗證集的起點（第 28 小時）
        samples = alternating(20)
        samples[13] = make_sample(26, lasts=5)

        dataset = assemble(recipe(), [make_build(BTC, samples)])

        purged = dataset.samples[13]
        assert purged.role is PURGED
        assert purged.purge_reason is not None and "驗證集" in purged.purge_reason
        assert roles(dataset).count(TRAIN) == 13

    def test_embargo_purges_samples_that_end_too_close_to_the_next_segment(self) -> None:
        # 訓練集最後兩筆在第 25、27 小時有結果；驗證集從第 28 小時開始，隔開 2 小時就不夠
        dataset = assemble(recipe(split={"embargo_hours": 2}), [make_build(BTC, alternating(20))])

        assert by_time(dataset)[24.0] is TRAIN
        assert by_time(dataset)[26.0] is PURGED

    def test_setups_without_a_known_outcome_are_not_split(self) -> None:
        samples = [*alternating(20), make_sample(41, outcome=LabelOutcome.INCOMPLETE)]

        dataset = assemble(recipe(), [make_build(BTC, samples)])

        assert dataset.samples[-1].role is None
        assert roles(dataset)[:20] == [TRAIN] * 14 + [VALIDATION] * 3 + [TEST] * 3

    def test_unfilled_setups_are_split_like_any_other_sample(self) -> None:
        samples = alternating(20)
        samples[5] = make_sample(10, outcome=LabelOutcome.CANCELLED)

        dataset = assemble(recipe(), [make_build(BTC, samples)])

        assert dataset.samples[5].role is TRAIN

    def test_rejected_and_excluded_setups_are_kept_but_not_split(self) -> None:
        samples = [
            *alternating(20),
            make_sample(3, status=SetupStatus.REJECTED),
            make_sample(5, status=SetupStatus.EXCLUDED),
        ]

        dataset = assemble(recipe(), [make_build(BTC, samples)])

        unsplit = [item for item in dataset.samples if item.setup.status is not SetupStatus.VALID]
        assert len(unsplit) == 2
        assert all(item.role is None and item.weight is None for item in unsplit)
        assert len(dataset.samples) == 22

    def test_too_few_samples_leave_the_dataset_unsplit_instead_of_failing(self) -> None:
        dataset = assemble(recipe(), [make_build(BTC, alternating(3))])

        assert roles(dataset) == [None, None, None]
        assert dataset.split_problem is not None and "樣本太少" in dataset.split_problem

    def test_shuffled_input_gives_the_same_split(self) -> None:
        samples = alternating(30)
        shuffled = list(samples)
        random.Random(7).shuffle(shuffled)

        expected = assemble(recipe(), [make_build(BTC, samples)])
        actual = assemble(recipe(), [replace(make_build(BTC, samples), samples=tuple(shuffled))])

        assert actual.samples == expected.samples

    def test_assignment_never_leaks_across_segments(self) -> None:
        # 標籤長度不一、互相重疊的 200 筆樣本：切完之後較早的一段不可以有任何標籤伸進下一段
        generator = random.Random(11)
        samples = [
            make_sample(index * 0.75, lasts=generator.choice([0.5, 2.0, 6.0, 12.0]))
            for index in range(200)
        ]

        dataset = assemble(recipe(split={"embargo_hours": 3}), [make_build(BTC, samples)])

        boundaries = {
            role: min(item.setup.detected_at for item in dataset.samples if item.role is role)
            for role in (VALIDATION, TEST)
        }
        for item in dataset.samples:
            assert item.sample.label is not None and item.sample.label.label_end_time is not None
            if item.role is TRAIN:
                assert item.sample.label.label_end_time <= boundaries[VALIDATION]
            if item.role is VALIDATION:
                assert item.sample.label.label_end_time <= boundaries[TEST]
        assert roles(dataset).count(PURGED) > 0
        assert dataset.leaks == ()


class TestFilters:
    def samples(self):
        return [
            *alternating(20),
            make_sample(1, direction=TradeDirection.SHORT),
            make_sample(3, direction=TradeDirection.SHORT, status=SetupStatus.REJECTED),
            make_sample(5, sessions=("asia",)),
            make_sample(7, regime=Regime(TrendRegime.BEAR, VolatilityRegime.HIGH, 0.5, 1.5)),
            make_sample(9, regime=Regime(None, None, None, None)),
        ]

    def test_without_filters_every_setup_is_kept(self) -> None:
        dataset = assemble(recipe(), [make_build(BTC, self.samples())])

        assert len(dataset.samples) == 25

    def test_direction_filter_also_drops_rejected_setups_of_the_other_direction(self) -> None:
        dataset = assemble(
            recipe(filters={"directions": ["long"]}), [make_build(BTC, self.samples())]
        )

        assert len(dataset.samples) == 23
        assert {item.setup.direction for item in dataset.samples} == {TradeDirection.LONG}

    def test_session_filter_keeps_setups_detected_during_those_sessions(self) -> None:
        dataset = assemble(
            recipe(filters={"sessions": ["asia"]}), [make_build(BTC, self.samples())]
        )

        assert [item.sample.sessions for item in dataset.samples] == [("asia",)]

    def test_regime_filter_drops_setups_whose_regime_is_unknown(self) -> None:
        dataset = assemble(
            recipe(filters={"trends": ["bull_trend"]}), [make_build(BTC, self.samples())]
        )

        assert len(dataset.samples) == 23
        assert all(item.sample.regime.trend is TrendRegime.BULL for item in dataset.samples)

    def test_filtered_setups_do_not_take_part_in_the_split(self) -> None:
        # 只留空單：剩下一筆有效樣本，不夠切分
        dataset = assemble(
            recipe(filters={"directions": ["short"]}), [make_build(BTC, self.samples())]
        )

        assert len(dataset.samples) == 2
        assert dataset.split_problem is not None


class TestSampleWeights:
    def test_sample_that_overlaps_nothing_has_full_weight(self) -> None:
        dataset = assemble(recipe(), [make_build(BTC, alternating(20))])

        assert {item.weight for item in dataset.samples} == {1.0}

    def test_overlapping_samples_share_their_weight(self) -> None:
        # 第 0 與第 0.5 小時成立、各持續 1 小時：各有一半的時間與對方重疊
        samples = [make_sample(0), make_sample(0.5), *alternating(20)[1:]]

        dataset = assemble(recipe(), [make_build(BTC, samples)])

        assert dataset.samples[0].weight == pytest.approx(0.75)
        assert dataset.samples[1].weight == pytest.approx(0.75)
        assert dataset.samples[2].weight == 1.0

    def test_weights_are_per_symbol(self) -> None:
        # 兩個商品在同一時間各有一筆：不同商品的樣本不互相稀釋
        bitcoin = make_build(BTC, alternating(10))
        ether = make_build(ETH, alternating(10, symbol=ETH))

        dataset = assemble(recipe(), [bitcoin, ether])

        kept = [item for item in dataset.samples if item.role is not PURGED]
        assert len(kept) >= 18
        assert {item.weight for item in kept} == {1.0}

    def test_purged_sample_has_no_weight_and_does_not_dilute_the_others(self) -> None:
        # 第 13 筆（第 26–31 小時）被排除；它蓋住驗證集第 28、30 小時成立的兩筆
        samples = alternating(20)
        samples[13] = make_sample(26, lasts=5)

        dataset = assemble(recipe(), [make_build(BTC, samples)])

        assert dataset.samples[13].role is PURGED
        assert dataset.samples[13].weight is None  # 不拿來訓練或評估，沒有權重
        assert [item.weight for item in dataset.samples[14:16]] == [1.0, 1.0]

    def test_weights_are_computed_inside_each_segment(self) -> None:
        dataset = assemble(recipe(), [make_build(BTC, alternating(20))])

        weighted = {item.role for item in dataset.samples if item.weight is not None}
        assert weighted == {TRAIN, VALIDATION, TEST}

    def test_weights_are_still_computed_when_the_dataset_cannot_be_split(self) -> None:
        samples = [make_sample(0), make_sample(0.5), make_sample(4)]

        dataset = assemble(recipe(), [make_build(BTC, samples)])

        assert dataset.split_problem is not None
        assert [item.weight for item in dataset.samples] == pytest.approx([0.75, 0.75, 1.0])

    def test_only_traded_samples_have_a_weight(self) -> None:
        samples = alternating(20)
        samples[4] = make_sample(8, outcome=LabelOutcome.CANCELLED)
        samples[6] = make_sample(12, outcome=LabelOutcome.TIME_EXPIRED)

        dataset = assemble(recipe(), [make_build(BTC, samples)])

        assert dataset.samples[4].weight is None
        assert dataset.samples[6].weight == 1.0

    def test_unfilled_setup_does_not_dilute_a_trade_at_the_same_time(self) -> None:
        samples = [make_sample(0), make_sample(0.5, outcome=LabelOutcome.CANCELLED)]

        dataset = assemble(recipe(), [make_build(BTC, [*samples, *alternating(20)[1:]])])

        assert dataset.samples[0].weight == 1.0


class TestWalkForward:
    def test_no_walk_forward_by_default(self) -> None:
        dataset = assemble(recipe(), [make_build(BTC, alternating(20))])

        assert dataset.walk_forward == ()
        assert dataset.walk_forward_problem is None

    def test_folds_test_on_consecutive_blocks_after_the_initial_training_part(self) -> None:
        # 40 筆、4 折、前一半保留給訓練：每折測試 5 筆，第 0 折用前 20 筆訓練
        settings = {"embargo_hours": 0, "walk_forward_folds": 4}

        dataset = assemble(recipe(split=settings), [make_build(BTC, alternating(40))])

        assert [
            (fold.fold, fold.train, fold.test, fold.purged) for fold in dataset.walk_forward
        ] == [
            (0, 20, 5, 0),
            (1, 25, 5, 0),
            (2, 30, 5, 0),
            (3, 35, 5, 0),
        ]
        first = dataset.walk_forward[0]
        assert (first.train_start, first.train_end) == (at(0), at(38))
        assert (first.test_start, first.test_end) == (at(40), at(48))

    def test_rolling_mode_keeps_the_training_window_the_same_size(self) -> None:
        settings = {"embargo_hours": 0, "walk_forward_folds": 4, "walk_forward_mode": "rolling"}

        dataset = assemble(recipe(split=settings), [make_build(BTC, alternating(40))])

        assert [fold.train for fold in dataset.walk_forward] == [20, 20, 20, 20]

    def test_folds_are_purged_too(self) -> None:
        samples = alternating(40)
        samples[19] = make_sample(38, lasts=9)  # 結果要到第 47 小時，晚於第 0 折測試的起點
        settings = {"embargo_hours": 0, "walk_forward_folds": 4}

        dataset = assemble(recipe(split=settings), [make_build(BTC, samples)])

        assert [(fold.train, fold.purged) for fold in dataset.walk_forward] == [
            (19, 1),
            (25, 0),
            (30, 0),
            (35, 0),
        ]

    def test_too_few_samples_for_the_folds_is_reported_instead_of_failing(self) -> None:
        settings = {"embargo_hours": 0, "walk_forward_folds": 20}

        dataset = assemble(recipe(split=settings), [make_build(BTC, alternating(20))])

        assert dataset.walk_forward == ()
        assert dataset.walk_forward_problem is not None


class TestChecksum:
    def build(self, **changes: object):
        samples = alternating(20)
        return assemble(recipe(**changes), [make_build(BTC, samples)])

    def test_same_content_gives_the_same_checksum(self) -> None:
        assert self.build().checksum == self.build().checksum
        assert len(self.build().checksum) == 64

    def test_changed_feature_value_changes_the_checksum(self) -> None:
        samples = alternating(20)
        first = samples[0]
        assert first.features is not None
        changed = replace(first, features={**first.features, "risk_atr": 9.0})

        dataset = assemble(recipe(), [make_build(BTC, [changed, *samples[1:]])])

        assert dataset.checksum != self.build().checksum

    def test_changed_label_changes_the_checksum(self) -> None:
        samples = alternating(20)
        samples[0] = make_sample(0, outcome=LabelOutcome.SL_FIRST)

        dataset = assemble(recipe(), [make_build(BTC, samples)])

        assert dataset.checksum != self.build().checksum

    def test_changed_split_changes_the_checksum(self) -> None:
        other = self.build(split={"train": 0.6, "validation": 0.2, "test": 0.2})

        assert other.checksum != self.build().checksum

    def test_empty_dataset_still_has_a_checksum(self) -> None:
        dataset = assemble(recipe(), [make_build(BTC, [])])

        assert dataset.samples == ()
        assert len(dataset.checksum) == 64


class TestInputs:
    def test_build_for_a_symbol_outside_the_recipe_is_rejected(self) -> None:
        with pytest.raises(ValueError, match="SOL"):
            assemble(recipe(), [make_build("SOL-USDT-SWAP", alternating(20))])

    @pytest.mark.parametrize("value", [float("nan"), float("inf")])
    def test_feature_that_is_not_a_finite_number_is_rejected(self, value: float) -> None:
        samples = alternating(20)
        assert samples[3].features is not None
        samples[3] = replace(samples[3], features={**samples[3].features, "risk_atr": value})

        with pytest.raises(ValueError, match="risk_atr"):
            assemble(recipe(), [make_build(BTC, samples)])

    def test_same_symbol_twice_is_rejected(self) -> None:
        build = make_build(BTC, alternating(20))

        with pytest.raises(ValueError, match="重複"):
            assemble(recipe(), [build, build])
