"""回測的 AI 過濾：在同一批 K 線上建資料集、訓練模型，再拿那個模型當門檻來回測。

這裡檢查的是機制——模型只會擋下 Setup、不會放行規則沒通過的；與純規則基準的比較如實標示
樣本內與樣本外；不適用的模型會被拒絕——不是模型有沒有用（隨機走勢上本來就學不到東西）。
"""

import dataclasses
import uuid
from statistics import median
from typing import Any

import pytest
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.jobs import JobStatus
from app.core.timeframes import Timeframe
from app.models import (
    BacktestJob,
    BacktestResult,
    BacktestTrade,
    DatasetVersion,
    DetectedSetupRecord,
    ModelArtifact,
    ModelRecord,
    PredictionRecord,
    TradingSymbol,
)
from app.modules.backtesting.config import (
    BacktestSpec,
    BreakEven,
    EntryOrderType,
    ExecutionConfig,
    ManagementConfig,
    PartialTarget,
    TrailingStop,
)
from app.modules.backtesting.signals import generate_signals
from app.modules.datasets.recipe import SplitSettings
from app.modules.training.spec_io import spec_from_dict
from app.repositories.backtests import TradeFilter, trades_stmt
from app.repositories.market_data import find_symbol
from app.services import backtest_models
from app.services.backtest_jobs import BASELINE_VARIANT, BacktestJobError
from app.services.backtest_model_rules import ModelFilterError, model_name
from app.services.backtest_models import load_models, score_signals
from app.services.backtest_source import load_market_source
from app.services.bootstrap import ensure_reference_data
from app.services.dataset_build import build_dataset, create_dataset_version
from app.services.training_jobs import create_training_job
from app.services.training_run import train_model
from tests.fixtures.backtest_db import (
    MAX_BARS,
    execute,
    give_contract,
    make_backtest_spec,
    new_backtest,
    results_of,
    store_funding,
    with_filters,
)
from tests.fixtures.dataset_db import BTC, ETH, make_recipe, store_series
from tests.fixtures.setups import make_definition

pytestmark = pytest.mark.integration

MARKET = (BTC, ETH)
M5 = Timeframe.M5
SEEDS = {BTC: 11, ETH: 23}
CLASSIFIER = {"task": "classification", "algorithm": "logistic_regression"}
REGRESSOR = {"task": "regression", "algorithm": "random_forest", "params": {"n_estimators": 20}}
# 預設的 15% 驗證集在這份資料上只有 19 筆有成交的樣本，不夠訓練
SPLIT = SplitSettings(train=0.6, validation=0.2, test=0.2, embargo_hours=6.0)


@pytest.fixture
def market(db_session: Session, settings: Settings) -> list[TradingSymbol]:
    """BTC 與 ETH：合約規格、5m / 15m / 1H K 線與資金費率。"""
    ensure_reference_data(db_session, settings)
    found: list[TradingSymbol] = []
    for name in MARKET:
        symbol = find_symbol(db_session, settings.default_exchange, name)
        assert symbol is not None
        give_contract(db_session, symbol)
        store_series(db_session, symbol.id, seed=SEEDS[name])
        store_funding(db_session, symbol.id)
        found.append(symbol)
    return found


@pytest.fixture
def dataset(db_session: Session, market: list[TradingSymbol]) -> DatasetVersion:
    """在同一批 K 線上建好的資料集（定義與規則設定和回測的預設相同）。"""
    version = create_dataset_version(
        db_session,
        name="backtest-set",
        description=None,
        recipe=make_recipe(MARKET, split=SPLIT),
        requested_by="tester",
    )
    db_session.commit()
    built = build_dataset(db_session, version.id, max_bars=MAX_BARS)
    assert built.status == JobStatus.SUCCEEDED.value, built.error_message
    return built


def train(
    session: Session, version: DatasetVersion, spec: dict[str, Any], name: str
) -> ModelRecord:
    job = create_training_job(
        session, name=name, version=version, spec=spec_from_dict(spec), requested_by="tester"
    )
    session.commit()
    finished = train_model(session, job.id, max_samples=100_000)
    assert finished.status == JobStatus.SUCCEEDED.value, finished.error_message
    model = session.scalar(select(ModelRecord).where(ModelRecord.training_job_id == job.id))
    assert model is not None
    return model


@pytest.fixture
def classifier(db_session: Session, dataset: DatasetVersion) -> ModelRecord:
    return train(db_session, dataset, CLASSIFIER, "tp-filter")


def base_spec() -> BacktestSpec:
    return make_backtest_spec(MARKET)


def scores_of(
    session: Session, spec: BacktestSpec, market: list[TradingSymbol]
) -> dict[str, float | None]:
    """直接替這次回測的每個 Setup 評分（不經過回測），用來挑門檻與對照。"""
    (loaded,) = load_models(session, spec)
    signals = []
    for symbol in market:
        source = load_market_source(session, spec, symbol)
        engine = {*spec.engine_timeframes, spec.regime.timeframe}
        series = {tf: bars for tf, bars in source.data.series.items() if tf in engine}
        signals.extend(
            generate_signals(source.symbol, series, spec=spec, funding=source.data.funding).signals
        )
    model_filter, _ = score_signals(loaded, signals)
    return dict(model_filter.scores)


def median_score(session: Session, model: ModelRecord, market: list[TradingSymbol]) -> float:
    spec = with_filters(base_spec(), (str(model.id), 0.5))
    return median(value for value in scores_of(session, spec, market).values() if value is not None)


def run_with(
    session: Session, model: ModelRecord, threshold: float, **changes: Any
) -> tuple[BacktestJob, BacktestResult, BacktestResult]:
    spec = with_filters(make_backtest_spec(MARKET, **changes), (str(model.id), threshold))
    job = execute(session, new_backtest(session, spec))
    assert job.status == JobStatus.SUCCEEDED.value, job.error_message
    baseline, filtered = results_of(session, job)
    return job, baseline, filtered


def trades_of(session: Session, result: BacktestResult) -> list[BacktestTrade]:
    return list(session.scalars(trades_stmt(result.id, TradeFilter(), with_detail=True)))


def fail(session: Session, spec: BacktestSpec, match: str) -> BacktestJob:
    job = new_backtest(session, spec)
    with pytest.raises(BacktestJobError, match=match):
        execute(session, job)
    assert job.status == JobStatus.FAILED.value
    assert results_of(session, job) == []
    return job


# ---- 多一個策略，與基準比較 ----
class TestFilteredVariant:
    def test_each_model_adds_a_variant_next_to_the_rule_baseline(
        self, db_session: Session, classifier: ModelRecord, market: list[TradingSymbol]
    ) -> None:
        threshold = median_score(db_session, classifier, market)

        _, baseline, filtered = run_with(db_session, classifier, threshold)

        assert (baseline.variant, baseline.position, baseline.is_baseline) == (
            BASELINE_VARIANT,
            0,
            True,
        )
        assert (filtered.variant, filtered.position, filtered.is_baseline) == (
            f"ai:{classifier.id}",
            1,
            False,
        )
        assert (filtered.model_id, filtered.threshold) == (classifier.id, threshold)
        assert model_name(classifier) in filtered.label
        assert baseline.comparison is None
        assert filtered.comparison is not None
        assert filtered.metrics["costs_included"] is True

    def test_baseline_is_the_same_as_a_backtest_without_any_model(
        self, db_session: Session, classifier: ModelRecord, market: list[TradingSymbol]
    ) -> None:
        plain = execute(db_session, new_backtest(db_session, base_spec()))
        (alone,) = results_of(db_session, plain)

        _, baseline, _ = run_with(db_session, classifier, 0.5)

        assert baseline.checksum == alone.checksum

    def test_filtered_strategy_only_trades_setups_scored_at_or_above_the_threshold(
        self, db_session: Session, classifier: ModelRecord, market: list[TradingSymbol]
    ) -> None:
        threshold = median_score(db_session, classifier, market)

        _, baseline, filtered = run_with(db_session, classifier, threshold)

        expected = scores_of(
            db_session, with_filters(base_spec(), (str(classifier.id), 0.5)), market
        )
        name = model_name(classifier)
        taken = trades_of(db_session, filtered)
        assert taken
        for trade in taken:
            assert trade.scores == {name: expected[trade.setup_id]}
            assert trade.scores[name] >= threshold
        decisions = filtered.metrics["decisions"]
        below = sum(1 for value in expected.values() if value is None or value < threshold)
        assert decisions["reject:model_filter"] == below > 0
        assert all(trade.scores == {} for trade in trades_of(db_session, baseline))
        assert filtered.metrics["signals"] == baseline.metrics["signals"]

    @pytest.mark.parametrize("spec", [CLASSIFIER, REGRESSOR], ids=["classifier", "regressor"])
    def test_backtest_scores_each_setup_exactly_as_the_model_did_when_it_was_evaluated(
        self,
        db_session: Session,
        dataset: DatasetVersion,
        market: list[TradingSymbol],
        spec: dict[str, Any],
    ) -> None:
        """訓練時存下來的預測是用資料集裡的特徵算的；回測重新偵測、重新算特徵。

        兩邊對同一個 Setup 的分數必須相同——特徵沒有走樣，用的也是同一個輸出（校準後的停利機率
        或預測的淨 R）。
        """
        model = train(db_session, dataset, spec, "scored")
        recorded = dict(
            db_session.execute(
                select(DetectedSetupRecord.setup_id, PredictionRecord.setup_score)
                .join(PredictionRecord, PredictionRecord.setup_ref == DetectedSetupRecord.id)
                .where(PredictionRecord.model_id == model.id)
            ).all()
        )

        scored = scores_of(db_session, with_filters(base_spec(), (str(model.id), 0.5)), market)

        assert len(recorded) > 100
        assert set(recorded) <= set(scored)
        for setup_id, score in recorded.items():
            assert scored[setup_id] == pytest.approx(score, abs=1e-9)

    def test_threshold_every_setup_passes_changes_nothing(
        self, db_session: Session, classifier: ModelRecord, market: list[TradingSymbol]
    ) -> None:
        _, baseline, filtered = run_with(db_session, classifier, 0.0)

        def outline(result: BacktestResult) -> list[tuple[Any, ...]]:
            return [
                (t.setup_id, t.entry_time, t.exit_time, t.contracts, t.net_pnl)
                for t in trades_of(db_session, result)
            ]

        assert outline(filtered) == outline(baseline)
        assert filtered.metrics["decisions"] == baseline.metrics["decisions"]
        comparison = filtered.comparison["all"]  # type: ignore[index]
        assert comparison["kept"] == baseline.trade_count
        assert comparison["removed"]["trades"] == 0
        assert filtered.verdict == "insufficient_data"

    def test_threshold_no_setup_reaches_trades_nothing_and_says_so(
        self, db_session: Session, classifier: ModelRecord, market: list[TradingSymbol]
    ) -> None:
        _, baseline, filtered = run_with(db_session, classifier, 1.0)

        assert filtered.trade_count == 0
        assert filtered.net_profit == 0
        assert filtered.metrics["decisions"] == {"reject:model_filter": baseline.metrics["signals"]}
        assert any("沒有任何交易" in warning for warning in filtered.metrics["warnings"])
        assert filtered.verdict == "insufficient_data"

    def test_model_cannot_let_through_a_setup_the_rules_rejected(
        self, db_session: Session, classifier: ModelRecord, market: list[TradingSymbol]
    ) -> None:
        # 把最低風險報酬比拉到沒有任何 Setup 過得了：模型分數再高也不會進場
        strict = dataclasses.replace(base_spec().decision, min_risk_reward=50.0)

        _, baseline, filtered = run_with(db_session, classifier, 0.0, decision=strict)

        assert baseline.trade_count == filtered.trade_count == 0
        assert set(filtered.metrics["decisions"]) == {"reject:risk_reward"}

    def test_regression_model_filters_on_predicted_net_r(
        self, db_session: Session, dataset: DatasetVersion, market: list[TradingSymbol]
    ) -> None:
        regressor = train(db_session, dataset, REGRESSOR, "expected-r")
        threshold = median_score(db_session, regressor, market)

        _, _, filtered = run_with(db_session, regressor, threshold)

        name = model_name(regressor)
        taken = trades_of(db_session, filtered)
        assert taken
        assert all(trade.scores[name] >= threshold for trade in taken)
        assert filtered.metrics["decisions"]["reject:model_filter"] > 0

    def test_several_models_are_each_compared_with_the_same_baseline(
        self, db_session: Session, dataset: DatasetVersion, classifier: ModelRecord
    ) -> None:
        regressor = train(db_session, dataset, REGRESSOR, "expected-r")
        spec = with_filters(base_spec(), (str(classifier.id), 0.2), (str(regressor.id), -0.5))

        job = execute(db_session, new_backtest(db_session, spec))

        variants = [result.variant for result in results_of(db_session, job)]
        assert variants == [BASELINE_VARIANT, f"ai:{classifier.id}", f"ai:{regressor.id}"]
        baseline, first, second = results_of(db_session, job)
        for filtered in (first, second):
            assert filtered.comparison["all"]["baseline"]["trades"] == baseline.trade_count  # type: ignore[index]


# ---- 樣本內 / 樣本外 ----
class TestEvidence:
    def test_comparison_separates_the_period_the_model_has_seen(
        self,
        db_session: Session,
        classifier: ModelRecord,
        dataset: DatasetVersion,
        market: list[TradingSymbol],
    ) -> None:
        threshold = median_score(db_session, classifier, market)
        test_start = dataset.statistics["splits"]["test"]["start"]  # type: ignore[index]

        _, baseline, filtered = run_with(db_session, classifier, threshold)

        comparison = filtered.comparison
        assert comparison is not None
        assert comparison["out_of_sample_from"] == test_start
        later = [
            t for t in trades_of(db_session, baseline) if t.detected_at.isoformat() >= test_start
        ]
        assert comparison["out_of_sample"]["baseline"]["trades"] == len(later)
        assert comparison["in_sample_baseline_trades"] == baseline.trade_count - len(later) > 0
        assert comparison["all"]["baseline"]["trades"] == baseline.trade_count
        # 樣本外的筆數太少：不下結論；整段回測包含模型看過的期間，也不下結論
        assert comparison["out_of_sample"]["verdict"] == "insufficient_data"
        assert comparison["all"]["verdict"] is None
        assert filtered.verdict == comparison["verdict"] == "insufficient_data"

    def test_result_says_how_many_of_its_trades_the_model_had_already_seen(
        self,
        db_session: Session,
        classifier: ModelRecord,
        dataset: DatasetVersion,
        market: list[TradingSymbol],
    ) -> None:
        threshold = median_score(db_session, classifier, market)
        test_start = dataset.statistics["splits"]["test"]["start"]  # type: ignore[index]

        _, baseline, filtered = run_with(db_session, classifier, threshold)

        seen = [
            t for t in trades_of(db_session, filtered) if t.detected_at.isoformat() < test_start
        ]
        assert filtered.in_sample_trades == len(seen) > 0
        assert filtered.out_of_sample_from is not None
        assert filtered.out_of_sample_from.isoformat() == test_start
        # 提醒寫在績效報告上（它修飾的是績效本身），不另外藏在比較裡
        assert any(
            f"有 {len(seen)} 筆交易" in note and "高估了模型的效果" in note
            for note in filtered.metrics["warnings"]
        )
        assert "warnings" not in filtered.comparison  # type: ignore[operator]
        assert (baseline.verdict, baseline.in_sample_trades, baseline.out_of_sample_from) == (
            None,
            None,
            None,
        )

    def test_model_that_failed_its_gates_is_flagged_on_the_result(
        self, db_session: Session, classifier: ModelRecord
    ) -> None:
        assert classifier.gates["passed"] is False  # 隨機走勢上訓練的模型過不了門檻

        _, baseline, filtered = run_with(db_session, classifier, 0.2)

        assert any("沒有通過啟用門檻" in warning for warning in filtered.metrics["warnings"])
        assert any("已經被用來評估模型" in warning for warning in filtered.metrics["warnings"])
        assert not any("啟用門檻" in warning for warning in baseline.metrics["warnings"])

    def test_backtest_entirely_inside_the_training_period_has_no_evidence(
        self, db_session: Session, classifier: ModelRecord, dataset: DatasetVersion
    ) -> None:
        train_end = dataset.statistics["splits"]["train"]["end"]  # type: ignore[index]
        spec = with_filters(base_spec(), (str(classifier.id), 0.2))
        early = make_backtest_spec(
            MARKET,
            end=spec.start + (spec.end - spec.start) / 2,
            ai_filters=spec.ai_filters,
        )
        assert early.end.isoformat() < train_end

        job = execute(db_session, new_backtest(db_session, early))

        _, filtered = results_of(db_session, job)
        assert filtered.comparison["evidence"] is None  # type: ignore[index]
        assert filtered.comparison["out_of_sample"]["baseline"]["trades"] == 0  # type: ignore[index]
        assert any("沒有樣本外的期間" in warning for warning in filtered.metrics["warnings"])

    def test_dataset_without_a_time_split_gives_no_out_of_sample_comparison(
        self, db_session: Session, classifier: ModelRecord, dataset: DatasetVersion
    ) -> None:
        statistics = dict(dataset.statistics or {})
        statistics["splits"] = {**statistics["splits"], "available": False}
        dataset.statistics = statistics
        db_session.commit()

        _, _, filtered = run_with(db_session, classifier, 0.2)

        comparison = filtered.comparison
        assert comparison is not None
        assert comparison["out_of_sample_from"] is None
        assert comparison["out_of_sample"] is None
        assert comparison["evidence"] is None
        assert (filtered.verdict, filtered.in_sample_trades) == ("insufficient_data", None)
        assert any("無法分出樣本外的期間" in note for note in filtered.metrics["warnings"])

    def test_symbol_the_model_never_saw_is_flagged_as_extrapolation(
        self, db_session: Session, classifier: ModelRecord, dataset: DatasetVersion
    ) -> None:
        dataset.symbols = [BTC]
        db_session.commit()

        _, _, filtered = run_with(db_session, classifier, 0.2)

        assert any(f"訓練資料不包含 {ETH}" in warning for warning in filtered.metrics["warnings"])

    def test_execution_that_matches_the_labels_is_not_flagged(
        self, db_session: Session, classifier: ModelRecord
    ) -> None:
        _, _, filtered = run_with(db_session, classifier, 0.2)

        assert not any("標籤不同" in warning for warning in filtered.metrics["warnings"])

    @pytest.mark.parametrize(
        ("changes", "expected"),
        [
            (
                {"execution": ExecutionConfig(M5, EntryOrderType.MARKET, max_holding_bars=48)},
                "進場單是 market",
            ),
            ({"execution": ExecutionConfig(M5, max_holding_bars=24)}, "最多持有 24 根"),
            ({"execution": ExecutionConfig(M5, fill_rule="touch", max_holding_bars=48)}, "touch"),
            ({"management": ManagementConfig(break_even=BreakEven(1.0))}, "保本"),
            (
                {"management": ManagementConfig(trailing_stop=TrailingStop(1.0, 1.0))},
                "移動停損",
            ),
            (
                {"management": ManagementConfig(partial_targets=(PartialTarget(1.0, 0.5),))},
                "分批停利",
            ),
        ],
    )
    def test_execution_that_differs_from_the_labels_is_flagged(
        self,
        db_session: Session,
        classifier: ModelRecord,
        changes: dict[str, Any],
        expected: str,
    ) -> None:
        # 模型學的是「標籤的做法」之下的結果：限價進場、一個停損、一個停利、最多持有 48 根
        _, baseline, filtered = run_with(db_session, classifier, 0.2, **changes)

        note = next(text for text in filtered.metrics["warnings"] if "標籤不同" in text)
        assert expected in note
        assert "門檻" in note
        assert not any("標籤不同" in warning for warning in baseline.metrics["warnings"])


# ---- 不適用的模型 ----
class TestRefusedModels:
    def test_unknown_model_fails_the_backtest(
        self, db_session: Session, market: list[TradingSymbol]
    ) -> None:
        missing = str(uuid.uuid4())

        job = fail(db_session, with_filters(base_spec(), (missing, 0.5)), "找不到模型")

        assert job.stage == "loading"

    def test_missing_library_is_reported_without_the_details_of_the_installation(
        self, db_session: Session, classifier: ModelRecord, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        def broken(*_: Any) -> Any:
            raise ImportError(
                "cannot import name 'Booster' from 'lightgbm' (/srv/secret/site-packages/x.py)"
            )

        monkeypatch.setattr(backtest_models, "deserialize", broken)

        job = fail(
            db_session, with_filters(base_spec(), (str(classifier.id), 0.5)), "缺少模型需要的套件"
        )

        # 失敗的原因不需要登入就讀得到：安裝路徑只留在 worker 的日誌裡
        assert "/srv/secret" not in (job.error_message or "")
        assert "site-packages" not in (job.error_message or "")
        assert classifier.name in (job.error_message or "")

    def test_model_trained_on_a_different_definition_is_refused(
        self, db_session: Session, classifier: ModelRecord
    ) -> None:
        changed = tuple(
            make_definition(
                definition.model,
                bias_timeframes=["1H"],
                optional=["htf_bias_aligned"],
                stop_loss={"buffer_atr": 0.3},
            )
            for definition in base_spec().definitions
        )
        spec = make_backtest_spec(
            MARKET,
            definitions=changed,
            ai_filters=with_filters(base_spec(), (str(classifier.id), 0.5)).ai_filters,
        )

        job = fail(db_session, spec, "定義的內容與模型訓練時不同")

        assert "請使用模型的資料集配方裡的定義" in (job.error_message or "")

    def test_model_that_never_saw_a_definition_is_refused(
        self, db_session: Session, classifier: ModelRecord, dataset: DatasetVersion
    ) -> None:
        recipe = dict(dataset.recipe)
        recipe["definitions"] = recipe["definitions"][:1]
        dataset.recipe = recipe
        db_session.commit()

        fail(
            db_session,
            with_filters(base_spec(), (str(classifier.id), 0.5)),
            "沒有用這些 Setup 定義訓練過",
        )

    def test_model_trained_with_different_rule_settings_is_refused(
        self, db_session: Session, classifier: ModelRecord, dataset: DatasetVersion
    ) -> None:
        recipe = dict(dataset.recipe)
        configs = dict(recipe["smc_configs"])
        configs["15m"] = {**configs["15m"], "tampered": True}
        recipe["smc_configs"] = configs
        dataset.recipe = recipe
        db_session.commit()

        fail(
            db_session,
            with_filters(base_spec(), (str(classifier.id), 0.5)),
            "15m.*規則設定與模型訓練時不同|規則設定與模型訓練時不同：15m",
        )

    def test_model_from_another_feature_version_is_refused(
        self, db_session: Session, classifier: ModelRecord
    ) -> None:
        classifier.dataset_versions = {**classifier.dataset_versions, "feature": "0.0.1"}
        db_session.commit()

        fail(
            db_session,
            with_filters(base_spec(), (str(classifier.id), 0.5)),
            "與目前的程式版本不同：feature",
        )

    def test_probability_threshold_outside_zero_to_one_is_refused(
        self, db_session: Session, classifier: ModelRecord
    ) -> None:
        fail(
            db_session,
            with_filters(base_spec(), (str(classifier.id), 1.5)),
            "分類模型，門檻是停利機率的下限",
        )

    def test_model_file_that_does_not_match_its_checksum_is_refused(
        self, db_session: Session, classifier: ModelRecord
    ) -> None:
        db_session.execute(
            update(ModelArtifact)
            .where(ModelArtifact.model_id == classifier.id)
            .values(content=b"not the trained model")
        )
        db_session.commit()

        fail(
            db_session,
            with_filters(base_spec(), (str(classifier.id), 0.5)),
            "與紀錄的檢查碼不符",
        )

    def test_model_without_a_file_is_refused(
        self, db_session: Session, classifier: ModelRecord
    ) -> None:
        artifact = db_session.get(ModelArtifact, classifier.id)
        db_session.delete(artifact)
        db_session.commit()

        fail(db_session, with_filters(base_spec(), (str(classifier.id), 0.5)), "沒有模型檔")

    def test_feature_that_is_not_a_finite_number_is_refused(
        self, db_session: Session, classifier: ModelRecord, market: list[TradingSymbol]
    ) -> None:
        spec = with_filters(make_backtest_spec((BTC,)), (str(classifier.id), 0.5))
        (loaded,) = load_models(db_session, spec)
        source = load_market_source(db_session, spec, market[0])
        engine = {*spec.engine_timeframes, spec.regime.timeframe}
        series = {tf: bars for tf, bars in source.data.series.items() if tf in engine}
        signals = generate_signals(BTC, series, spec=spec, funding=source.data.funding).signals
        name = loaded.feature_names[0]
        features = {**(signals[0].features or {}), name: float("inf")}
        broken = dataclasses.replace(signals[0], features=features)

        with pytest.raises(ModelFilterError, match="不是有限的數值"):
            score_signals(loaded, [broken, *signals[1:]])
