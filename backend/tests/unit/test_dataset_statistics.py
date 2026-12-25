"""資料集的統計與品質檢查。數字全部由手寫的樣本算出，預期值可以用手算驗證。"""

import json
from dataclasses import replace

import pytest

from app.core.trading import TradeDirection
from app.modules.datasets.assembly import AssembledDataset, assemble
from app.modules.datasets.quality import QualityCheck, overall_status, quality_checks
from app.modules.datasets.regime import Regime, TrendRegime, VolatilityRegime
from app.modules.datasets.statistics import dataset_statistics
from app.modules.labels.types import LabelOutcome, LabelResolution
from app.modules.setups.types import SetupStatus
from tests.fixtures.datasets import (
    BTC,
    DEFINITION,
    ETH,
    OTHER_DEFINITION,
    alternating,
    at,
    make_build,
    make_sample,
    recipe,
)

pytestmark = pytest.mark.unit


def clean() -> AssembledDataset:
    """20 筆互不重疊的樣本：偶數筆停利、奇數筆停損。切成 14 / 3 / 3。"""
    return assemble(recipe(), [make_build(BTC, alternating(20))])


def mixed() -> AssembledDataset:
    samples = [
        *alternating(20),
        make_sample(1, outcome=LabelOutcome.CANCELLED),
        make_sample(3, outcome=LabelOutcome.TIME_EXPIRED),
        make_sample(41, outcome=LabelOutcome.INCOMPLETE),
        make_sample(5, status=SetupStatus.REJECTED),
        make_sample(7, status=SetupStatus.EXCLUDED),
        make_sample(9, status=SetupStatus.EXCLUDED, definition="ote_entry_1h"),
    ]
    return assemble(
        recipe(definitions=["sweep_mss_fvg_15m", "ote_entry_1h"]), [make_build(BTC, samples)]
    )


def stats(dataset: AssembledDataset, **changes: object):
    return dataset_statistics(dataset, recipe(**changes))


class TestSetupCounts:
    def test_setups_are_counted_by_status(self) -> None:
        setups = stats(mixed())["setups"]

        assert setups["total"] == 26
        assert setups["by_status"] == {"valid": 23, "rejected": 1, "excluded": 2}

    def test_setups_are_counted_per_definition_and_symbol(self) -> None:
        setups = stats(mixed())["setups"]

        assert setups["by_definition"] == {
            "ote_entry_1h": {"valid": 0, "rejected": 0, "excluded": 1},
            "sweep_mss_fvg_15m": {"valid": 23, "rejected": 1, "excluded": 1},
        }
        assert setups["by_symbol"] == {BTC: 26}


class TestOutcomes:
    def test_overall_outcomes_and_win_rate(self) -> None:
        overall = stats(clean())["samples"]["overall"]

        assert overall == {
            "samples": 20,
            "traded": 20,
            "tp_first": 10,
            "sl_first": 10,
            "time_expired": 0,
            "cancelled": 0,
            "incomplete": 0,
            "invalid_setup": 0,
            "win_rate": 0.5,
            "avg_r": 0.5,
            "avg_r_net": 0.25,
        }

    def test_win_rate_counts_only_trades_that_were_filled(self) -> None:
        overall = stats(mixed())["samples"]["overall"]

        # 23 筆有效：10 停利、10 停損、1 到期、1 沒成交、1 結果未知
        assert (overall["samples"], overall["traded"]) == (23, 21)
        assert (overall["cancelled"], overall["incomplete"]) == (1, 1)
        assert overall["win_rate"] == pytest.approx(10 / 21)
        assert overall["avg_r"] == pytest.approx((10 * 2.0 - 10 * 1.0 + 0.5) / 21)

    def test_win_rate_is_unknown_without_any_trade(self) -> None:
        dataset = assemble(
            recipe(), [make_build(BTC, [make_sample(0, outcome=LabelOutcome.CANCELLED)])]
        )

        overall = stats(dataset)["samples"]["overall"]

        assert (overall["win_rate"], overall["avg_r"], overall["avg_r_net"]) == (None, None, None)

    def test_breakdown_by_direction_symbol_and_definition(self) -> None:
        samples = [
            *alternating(20),
            make_sample(1, direction=TradeDirection.SHORT, outcome=LabelOutcome.SL_FIRST),
        ]
        ether = alternating(4, symbol=ETH, every=3)
        dataset = assemble(recipe(), [make_build(BTC, samples), make_build(ETH, ether)])

        breakdown = stats(dataset)["samples"]

        assert breakdown["by_direction"]["short"]["sl_first"] == 1
        assert breakdown["by_direction"]["long"]["samples"] == 24
        assert breakdown["by_symbol"][ETH]["samples"] == 4
        assert breakdown["by_symbol"][BTC]["win_rate"] == pytest.approx(10 / 21)
        assert set(breakdown["by_definition"]) == {"sweep_mss_fvg_15m"}
        assert breakdown["by_timeframe"]["15m"]["samples"] == 25

    def test_breakdown_by_session_counts_a_sample_in_every_active_session(self) -> None:
        samples = [
            *alternating(20),
            make_sample(1, sessions=("london", "london_killzone")),
            make_sample(3, sessions=()),
        ]
        dataset = assemble(recipe(), [make_build(BTC, samples)])

        sessions = stats(dataset)["samples"]["by_session"]

        assert sessions["london"]["samples"] == 21
        assert sessions["london_killzone"]["samples"] == 1
        assert sessions["none"]["samples"] == 1

    def test_breakdown_by_regime_keeps_unknown_separate(self) -> None:
        samples = [
            *alternating(20),
            make_sample(1, regime=Regime(TrendRegime.BEAR, VolatilityRegime.HIGH, 0.5, 1.5)),
            make_sample(3, regime=Regime(None, None, None, None)),
        ]
        dataset = assemble(recipe(), [make_build(BTC, samples)])

        breakdown = stats(dataset)["samples"]

        assert {key: value["samples"] for key, value in breakdown["by_trend"].items()} == {
            "bull_trend": 20,
            "bear_trend": 1,
            "unknown": 1,
        }
        assert breakdown["by_volatility"]["high_volatility"]["samples"] == 1
        assert breakdown["by_volatility"]["unknown"]["samples"] == 1


class TestSplitSummary:
    def test_each_segment_reports_its_size_range_and_outcomes(self) -> None:
        splits = stats(clean())["splits"]

        assert splits["available"] is True
        assert splits["embargo_hours"] == 0
        assert (splits["train"]["samples"], splits["train"]["win_rate"]) == (14, 0.5)
        assert (splits["train"]["start"], splits["train"]["end"]) == (
            at(0).isoformat(),
            at(26).isoformat(),
        )
        # 驗證集是第 14–16 筆（停利、停損、停利），測試集是第 17–19 筆（停損、停利、停損）
        assert splits["validation"]["win_rate"] == pytest.approx(2 / 3)
        assert splits["test"]["win_rate"] == pytest.approx(1 / 3)
        assert (splits["purged"], splits["unassigned"]) == (0, 0)

    def test_purged_and_unassigned_samples_are_counted(self) -> None:
        samples = alternating(20)
        samples[13] = make_sample(26, lasts=5)
        samples.append(make_sample(41, outcome=LabelOutcome.INCOMPLETE))
        dataset = assemble(recipe(), [make_build(BTC, samples)])

        splits = stats(dataset)["splits"]

        assert (splits["purged"], splits["unassigned"]) == (1, 1)
        assert splits["train"]["samples"] == 13

    def test_unsplit_dataset_says_why(self) -> None:
        dataset = assemble(recipe(), [make_build(BTC, alternating(3))])

        splits = stats(dataset)["splits"]

        assert splits["available"] is False
        assert "樣本太少" in splits["problem"]
        assert splits["train"] is None

    def test_walk_forward_folds_are_listed(self) -> None:
        settings = {"embargo_hours": 0, "walk_forward_folds": 4}
        dataset = assemble(recipe(split=settings), [make_build(BTC, alternating(40))])

        walk_forward = stats(dataset, split=settings)["walk_forward"]

        assert walk_forward["problem"] is None
        assert [fold["train"] for fold in walk_forward["folds"]] == [20, 25, 30, 35]
        assert walk_forward["folds"][0]["test_start"] == at(40).isoformat()

    def test_walk_forward_is_absent_when_not_requested(self) -> None:
        assert stats(clean())["walk_forward"] is None


class TestClassBalance:
    def test_balance_is_measured_on_the_training_segment_only(self) -> None:
        balance = stats(clean())["class_balance"]

        assert balance == {
            "wins": 7,
            "others": 7,
            "win_share": 0.5,
            "class_weights": {"win": 1.0, "other": 1.0},
        }

    def test_rare_class_gets_a_larger_weight(self) -> None:
        # 訓練集 14 筆只有前 2 筆停利：停利的權重 14 / (2 × 2) = 3.5，其餘 14 / (2 × 12)
        samples = [
            make_sample(
                index * 2.0, outcome=LabelOutcome.TP_FIRST if index < 2 else LabelOutcome.SL_FIRST
            )
            for index in range(20)
        ]
        dataset = assemble(recipe(), [make_build(BTC, samples)])

        balance = stats(dataset)["class_balance"]

        assert (balance["wins"], balance["others"]) == (2, 12)
        assert balance["class_weights"]["win"] == pytest.approx(3.5)
        assert balance["class_weights"]["other"] == pytest.approx(14 / 24)

    def test_weights_are_undefined_when_a_class_is_missing(self) -> None:
        samples = [make_sample(index * 2.0, outcome=LabelOutcome.SL_FIRST) for index in range(20)]
        dataset = assemble(recipe(), [make_build(BTC, samples)])

        balance = stats(dataset)["class_balance"]

        assert (balance["wins"], balance["win_share"]) == (0, 0.0)
        assert balance["class_weights"] is None


class TestFeatureAndLabelSummary:
    def test_feature_names_and_missing_ratios(self) -> None:
        features = stats(clean())["features"]

        assert features["count"] == 3
        assert features["names"] == ["funding_rate", "is_long", "risk_atr"]
        # 前 10 個小時的 5 筆（第 0、2、4、6、8 小時）還沒有資金費率
        assert features["missing_ratio"] == {"funding_rate": 0.25}

    def test_features_only_some_definitions_have_are_listed_with_their_definitions(self) -> None:
        features = stats(two_models())["features"]

        assert features["count"] == 5
        assert features["definition_specific"] == {
            "cond_ob_external": ["order_block_retest_1h"],
            "cond_swept_major_liquidity": ["sweep_mss_fvg_15m"],
        }

    def test_missing_ratio_only_counts_samples_that_have_the_feature(self) -> None:
        features = stats(two_models())["features"]

        # 另一個模型的樣本沒有這個條件特徵，不算缺值；有這個特徵的 20 筆裡有 5 筆是空的
        assert features["missing_ratio"] == {
            "cond_ob_external": 0.25,
            "funding_rate": pytest.approx(5 / 40),
        }

    def test_label_resolutions_are_counted(self) -> None:
        samples = alternating(20)
        first = samples[0]
        assert first.label is not None
        conservative = replace(first.label, resolution=LabelResolution.CONSERVATIVE_SAME_BAR)
        samples[0] = replace(first, label=conservative)
        dataset = assemble(recipe(), [make_build(BTC, samples)])

        labels = stats(dataset)["labels"]

        assert labels["resolution"] == {"bar": 19, "conservative_same_bar": 1}

    def test_period_covers_every_setup(self) -> None:
        period = stats(mixed())["period"]

        assert period == {
            "first_detected_at": at(0).isoformat(),
            "last_detected_at": at(41).isoformat(),
        }

    def test_statistics_are_plain_json(self) -> None:
        statistics = stats(mixed())

        assert json.loads(json.dumps(statistics)) == statistics

    def test_empty_dataset_has_statistics_too(self) -> None:
        dataset = assemble(recipe(), [make_build(BTC, [])])

        statistics = stats(dataset)

        assert statistics["setups"]["total"] == 0
        assert statistics["period"] == {"first_detected_at": None, "last_detected_at": None}
        assert statistics["features"] == {
            "count": 0,
            "names": [],
            "definition_specific": {},
            "missing_ratio": {},
        }


def two_models() -> AssembledDataset:
    """兩個定義各 20 筆交錯出現；每個定義有一個自己才有的條件特徵。"""
    samples = []
    for index, sample in enumerate(alternating(40)):
        assert sample.features is not None
        if index % 2 == 0:
            extra: dict[str, float | None] = {"cond_swept_major_liquidity": 1.0}
            definition = DEFINITION
        else:
            extra = {"cond_ob_external": None if index < 10 else 0.0}
            definition = OTHER_DEFINITION
        setup = replace(sample.setup, definition=definition)
        samples.append(replace(sample, setup=setup, features={**sample.features, **extra}))
    return assemble(recipe(definitions=[DEFINITION, OTHER_DEFINITION]), [make_build(BTC, samples)])


def check(dataset: AssembledDataset, name: str) -> QualityCheck:
    (found,) = [item for item in quality_checks(dataset) if item.name == name]
    return found


def large() -> AssembledDataset:
    """300 筆互不重疊的樣本：訓練集 210 筆，停利與停損各半。"""
    return assemble(recipe(), [make_build(BTC, alternating(300))])


class TestQualityChecks:
    def test_clean_dataset_passes_every_check(self) -> None:
        checks = quality_checks(large())

        assert {item.status for item in checks} == {"pass"}
        assert overall_status(checks) == "pass"

    def test_check_names_are_unique(self) -> None:
        names = [item.name for item in quality_checks(large())]

        assert len(names) == len(set(names))
        assert "walk_forward" not in names  # 沒有要求 walk-forward 就不檢查

    def test_unsplit_dataset_fails(self) -> None:
        dataset = assemble(recipe(), [make_build(BTC, alternating(3))])

        assert check(dataset, "split").status == "fail"
        assert overall_status(quality_checks(dataset)) == "fail"

    def test_leak_between_segments_fails(self) -> None:
        dataset = replace(large(), leaks=("單次切分：訓練集的樣本 x 伸進驗證集",))

        found = check(dataset, "split_leakage")

        assert found.status == "fail"
        assert "伸進驗證集" in found.detail

    def test_samples_with_different_feature_sets_fail(self) -> None:
        samples = alternating(300)
        assert samples[5].features is not None
        samples[5] = replace(samples[5], features={"is_long": 1.0})
        dataset = assemble(recipe(), [make_build(BTC, samples)])

        assert check(dataset, "feature_schema").status == "fail"

    def test_definitions_may_have_their_own_condition_features(self) -> None:
        found = check(two_models(), "feature_schema")

        assert found.status == "pass"
        assert "5 個特徵" in found.detail
        assert "2 個" in found.detail

    def test_definition_with_inconsistent_features_is_named(self) -> None:
        dataset = two_models()
        broken = dataset.samples[1]
        assert broken.sample.features is not None
        fewer = {
            name: value
            for name, value in broken.sample.features.items()
            if name != "cond_ob_external"
        }
        samples = list(dataset.samples)
        samples[1] = replace(broken, sample=replace(broken.sample, features=fewer))

        found = check(replace(dataset, samples=tuple(samples)), "feature_schema")

        assert found.status == "fail"
        assert OTHER_DEFINITION in found.detail
        assert DEFINITION not in found.detail

    def test_feature_of_another_definition_is_not_reported_as_missing(self) -> None:
        found = check(two_models(), "feature_missing")

        assert found.status == "pass"

    def test_feature_that_is_mostly_missing_is_a_warning(self) -> None:
        samples = alternating(300)
        for index in range(200):
            features = samples[index].features
            assert features is not None
            samples[index] = replace(samples[index], features={**features, "funding_rate": None})
        dataset = assemble(recipe(), [make_build(BTC, samples)])

        found = check(dataset, "feature_missing")

        assert found.status == "warn"
        assert "funding_rate" in found.detail

    def test_label_that_ends_before_the_setup_fails(self) -> None:
        dataset = large()
        first = dataset.samples[0]
        assert first.sample.label is not None
        broken_label = replace(first.sample.label, entry_time=at(-5))
        broken = replace(first, sample=replace(first.sample, label=broken_label))

        found = check(replace(dataset, samples=(broken, *dataset.samples[1:])), "time_order")

        assert found.status == "fail"

    def test_small_training_set_is_a_warning(self) -> None:
        found = check(clean(), "train_size")

        assert found.status == "warn"
        assert "14 筆" in found.detail

    def test_one_sided_training_labels_are_a_warning(self) -> None:
        samples = [
            make_sample(
                index * 2.0, outcome=LabelOutcome.TP_FIRST if index < 20 else LabelOutcome.SL_FIRST
            )
            for index in range(300)
        ]
        dataset = assemble(recipe(), [make_build(BTC, samples)])

        assert check(dataset, "class_balance").status == "warn"

    def test_many_unknown_outcomes_are_a_warning(self) -> None:
        samples = [
            *alternating(300),
            *[make_sample(700 + index, outcome=LabelOutcome.INCOMPLETE) for index in range(30)],
        ]
        dataset = assemble(recipe(), [make_build(BTC, samples)])

        found = check(dataset, "label_coverage")

        assert found.status == "warn"
        assert "30 筆" in found.detail

    def test_many_conservative_labels_are_a_warning(self) -> None:
        samples = alternating(300)
        for index in range(0, 100):
            label = samples[index].label
            assert label is not None
            samples[index] = replace(
                samples[index],
                label=replace(label, resolution=LabelResolution.CONSERVATIVE_SAME_BAR),
            )
        dataset = assemble(recipe(), [make_build(BTC, samples)])

        assert check(dataset, "conservative_labels").status == "warn"

    def test_walk_forward_that_could_not_be_made_is_a_warning(self) -> None:
        settings = {"embargo_hours": 0, "walk_forward_folds": 20}
        dataset = assemble(recipe(split=settings), [make_build(BTC, alternating(20))])

        assert check(dataset, "walk_forward").status == "warn"

    def test_worst_status_wins(self) -> None:
        passed = QualityCheck("a", "pass", "")
        warned = QualityCheck("b", "warn", "")
        failed = QualityCheck("c", "fail", "")

        assert overall_status([passed]) == "pass"
        assert overall_status([passed, warned]) == "warn"
        assert overall_status([warned, failed, passed]) == "fail"
        assert overall_status([]) == "pass"

    def test_check_is_plain_json(self) -> None:
        assert QualityCheck("split", "pass", "ok").to_dict() == {
            "name": "split",
            "status": "pass",
            "detail": "ok",
        }
