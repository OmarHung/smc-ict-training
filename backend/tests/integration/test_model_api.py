"""Model API 的整合測試：模型清單、評估報告、預測，以及啟用與停用的門檻。

模型是用合成樣本實際訓練出來的（`signal_0` 越大越容易停利）：
- 600 筆的資料集：測試集只有 90 筆，過不了啟用門檻。
- 1,400 筆的資料集：測試集 210 筆，模型明確比基準好，校準誤差也在範圍內。
"""

import uuid
from datetime import timedelta
from typing import Any

import pytest
import pytest_asyncio
from httpx import AsyncClient
from sqlalchemy import delete, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.models import AuditLog, ModelArtifact, ModelRecord
from app.services import model_api
from tests.conftest import TEST_ADMIN_KEY
from tests.fixtures.training import FEATURE_NAMES, make_samples
from tests.fixtures.training_db import CLASSIFIER_SPEC, REGRESSOR_SPEC
from tests.integration.test_training_api import execute_pending, get_job, request_job, store

pytestmark = pytest.mark.integration

ADMIN = {"X-API-Key": TEST_ADMIN_KEY}
MODELS = "/api/v1/models"
LARGE = 1400
UNCALIBRATED_SPEC = {**CLASSIFIER_SPEC, "calibration": "none"}


async def train(
    api_client: AsyncClient, async_db: AsyncSession, version_id: str, **options: Any
) -> dict[str, Any]:
    """建立並執行一個訓練工作，回傳訓練出來的模型（詳細內容）。"""
    job = await request_job(api_client, version_id, **options)
    await execute_pending(async_db, job["id"])
    finished = await get_job(api_client, job["id"])
    assert finished["model_id"], finished["error_message"]
    return await get_model(api_client, finished["model_id"])


async def get_model(api_client: AsyncClient, model_id: str) -> dict[str, Any]:
    response = await api_client.get(f"{MODELS}/{model_id}")
    assert response.status_code == 200, response.text
    return response.json()["data"]


async def activate(api_client: AsyncClient, model_id: str) -> Any:
    return await api_client.post(f"{MODELS}/{model_id}/activate", headers=ADMIN)


async def audit_entries(async_db: AsyncSession, action: str) -> list[AuditLog]:
    rows = await async_db.scalars(
        select(AuditLog).where(AuditLog.action == action).order_by(AuditLog.id)
    )
    return list(rows)


@pytest_asyncio.fixture
async def small_dataset(async_db: AsyncSession, settings: Settings) -> str:
    return await store(async_db, settings)


@pytest_asyncio.fixture
async def large_dataset(async_db: AsyncSession, settings: Settings) -> str:
    return await store(async_db, settings, make_samples(LARGE), name="large-set")


@pytest_asyncio.fixture
async def model(api_client: AsyncClient, async_db: AsyncSession, small_dataset: str) -> Any:
    """測試集太小、過不了啟用門檻的模型。"""
    return await train(api_client, async_db, small_dataset)


@pytest_asyncio.fixture
async def good_model(api_client: AsyncClient, async_db: AsyncSession, large_dataset: str) -> Any:
    """通過所有啟用門檻的模型。"""
    return await train(api_client, async_db, large_dataset)


# ---- 清單 ----
class TestList:
    async def test_new_model_is_listed_as_not_in_use(
        self, api_client: AsyncClient, model: dict[str, Any], small_dataset: str
    ) -> None:
        response = await api_client.get(MODELS)

        assert response.status_code == 200
        (listed,) = response.json()["data"]
        assert listed["id"] == model["id"]
        assert (listed["name"], listed["version"]) == ("tp-model", 1)
        assert listed["dataset"] == {"id": small_dataset, "name": "train-set", "version": 1}
        assert listed["is_active"] is False
        assert listed["activated_at"] is None
        assert listed["beats_baseline"] is True
        assert listed["gates_passed"] is False
        assert listed["mlflow_run_id"] is None

    async def test_listing_carries_the_test_split_numbers_used_to_compare_models(
        self, api_client: AsyncClient, model: dict[str, Any]
    ) -> None:
        response = await api_client.get(MODELS)

        headline = response.json()["data"][0]["headline"]
        assert headline["samples"] == 90
        assert headline["metric"] == "log_loss"
        assert headline["model"] < headline["baseline"]
        assert headline["improvement"]["low"] > 0
        assert headline["improvement"]["low"] <= headline["improvement"]["mean"]
        assert headline["baseline"] - headline["model"] == pytest.approx(
            headline["improvement"]["mean"]
        )
        assert 0 <= headline["calibration_error"] <= 1
        assert 0.5 < headline["ranking"] <= 1

    async def test_regression_models_are_compared_on_the_error_of_net_r(
        self, api_client: AsyncClient, async_db: AsyncSession, small_dataset: str
    ) -> None:
        await train(api_client, async_db, small_dataset, name="r-model", spec=REGRESSOR_SPEC)

        response = await api_client.get(MODELS, params={"task": "regression"})

        headline = response.json()["data"][0]["headline"]
        assert headline["metric"] == "squared_error"
        assert headline["model"] < headline["baseline"]
        # 三個數字是同一種損失：基準 − 模型就是「改善」的平均，讀的人不必換算
        assert headline["baseline"] - headline["model"] == pytest.approx(
            headline["improvement"]["mean"]
        )
        assert headline["calibration_error"] is None
        assert headline["ranking"] > 0

    @pytest.mark.parametrize("newest", [1, 2])
    async def test_listing_shows_the_newest_first(
        self, api_client: AsyncClient, async_db: AsyncSession, small_dataset: str, newest: int
    ) -> None:
        """測試裡的兩個模型在同一個交易內登錄，時間相同；這裡明確指定先後再檢查順序。"""
        trained = {version: await train(api_client, async_db, small_dataset) for version in (1, 2)}
        older = 3 - newest
        await async_db.execute(
            update(ModelRecord)
            .where(ModelRecord.id == uuid.UUID(trained[older]["id"]))
            .values(created_at=ModelRecord.created_at - timedelta(hours=1))
        )
        await async_db.commit()

        response = await api_client.get(MODELS)

        listed = response.json()["data"]
        assert [item["id"] for item in listed] == [trained[newest]["id"], trained[older]["id"]]
        assert [item["version"] for item in listed] == [newest, older]

    async def test_listing_can_be_filtered(
        self,
        api_client: AsyncClient,
        async_db: AsyncSession,
        small_dataset: str,
        good_model: dict[str, Any],
        large_dataset: str,
    ) -> None:
        regression = await train(
            api_client, async_db, small_dataset, name="r-model", spec=REGRESSOR_SPEC
        )
        await activate(api_client, good_model["id"])

        async def ids(**params: Any) -> list[str]:
            response = await api_client.get(MODELS, params=params)
            assert response.status_code == 200, response.text
            return [item["id"] for item in response.json()["data"]]

        assert await ids(task="regression") == [regression["id"]]
        assert await ids(name="tp-model") == [good_model["id"]]
        assert await ids(dataset_version_id=large_dataset) == [good_model["id"]]
        assert await ids(is_active="true") == [good_model["id"]]
        assert await ids(is_active="false") == [regression["id"]]
        assert len(await ids(limit=1)) == 1

    @pytest.mark.parametrize(
        "params",
        [{"task": "ranking"}, {"name": "has space"}, {"limit": 0}, {"is_active": "maybe"}],
    )
    async def test_invalid_query_is_rejected(
        self, api_client: AsyncClient, params: dict[str, Any]
    ) -> None:
        response = await api_client.get(MODELS, params=params)

        assert response.status_code == 422

    def test_headline_is_missing_when_the_test_metrics_are_incomplete(self) -> None:
        assert model_api.headline("classification", None) is None
        assert model_api.headline("classification", {"uncalibrated": {}}) is None
        assert model_api.headline("regression", {"realized_r_net": {"model": 3}}) is None


# ---- 詳細內容 ----
class TestDetail:
    async def test_detail_says_how_the_model_was_made(
        self, model: dict[str, Any], small_dataset: str
    ) -> None:
        assert model["spec"]["algorithm"] == "logistic_regression"
        assert model["feature_names"] == list(FEATURE_NAMES)
        assert model["dataset_versions"] == {
            "rule": "1.0.0",
            "setup": "1.0.0",
            "feature": "1.0.0",
            "label": "1.0.0",
            "dataset": "1.0.0",
        }
        assert len(model["dataset_checksum"]) == 64
        assert len(model["artifact_checksum"]) == 64
        assert model["artifact_size"] > 0
        assert {"python", "numpy", "scikit-learn"} <= set(model["library_versions"])
        assert "splits" not in model["report"]
        assert model["report"]["verdict"]["summary"] == model["summary"]

    async def test_explanation_describes_what_the_model_relies_on_without_claiming_causes(
        self, model: dict[str, Any]
    ) -> None:
        explanation = model["explanation"]

        assert explanation["available"] is True
        assert explanation["explained_output"] == "tp"
        top = [row["feature"] for row in explanation["features"][:2]]
        assert set(top) == {"signal_0", "signal_1"}
        assert any("不代表這些特徵是價格變動的原因" in note for note in explanation["notes"])

    async def test_detail_lists_every_activation_check_with_its_reason(
        self, model: dict[str, Any]
    ) -> None:
        stored = {check["name"]: check for check in model["gates"]["checks"]}
        current = {check["name"]: check for check in model["activation"]["checks"]}

        assert model["gates"]["passed"] is False
        assert stored["test_samples"]["passed"] is False
        assert "90 筆" in stored["test_samples"]["detail"]
        assert stored["beats_baseline"]["passed"] is True
        assert set(stored) == {
            "test_samples",
            "beats_baseline",
            "calibrated",
            "score_direction",
            "calibration_error",
        }
        # 目前的檢查多兩項：評估方法的版本與執行環境；模型檔的內容到真正啟用時才核對
        assert set(current) == {*stored, "training_version", "library_versions"}
        assert current["training_version"]["passed"] is True
        assert current["library_versions"]["passed"] is True
        assert model["activation"]["passed"] is False

    async def test_first_model_on_a_dataset_has_no_reuse_warning(
        self, model: dict[str, Any]
    ) -> None:
        assert model["test_reuse"] == {"count": 1, "note": None}

    async def test_more_models_on_the_same_test_split_are_flagged(
        self, api_client: AsyncClient, async_db: AsyncSession, small_dataset: str
    ) -> None:
        first = await train(api_client, async_db, small_dataset)
        await train(api_client, async_db, small_dataset)
        await train(api_client, async_db, small_dataset, name="r-model", spec=REGRESSOR_SPEC)

        detail = await get_model(api_client, first["id"])

        assert detail["test_reuse"]["count"] == 2  # 只算同一種模型
        assert "偏樂觀" in detail["test_reuse"]["note"]

    async def test_unknown_model_is_not_found(self, api_client: AsyncClient) -> None:
        for path in ("", "/metrics", "/predictions"):
            response = await api_client.get(f"{MODELS}/{uuid.uuid4()}{path}")

            assert response.status_code == 404

    async def test_malformed_id_is_rejected(self, api_client: AsyncClient) -> None:
        response = await api_client.get(f"{MODELS}/not-a-uuid")

        assert response.status_code == 422


# ---- 評估報告 ----
class TestMetrics:
    async def test_report_has_every_split_with_the_baseline_alongside(
        self, api_client: AsyncClient, model: dict[str, Any]
    ) -> None:
        response = await api_client.get(f"{MODELS}/{model['id']}/metrics")

        assert response.status_code == 200
        report = response.json()["data"]
        assert report["model_id"] == model["id"]
        assert report["sample_counts"] == {"train": 420, "validation": 90, "test": 90}
        assert set(report["splits"]) == {"train", "validation", "test"}
        test = report["splits"]["test"]
        assert test["calibrated"]["log_loss"] < test["baseline"]["log_loss"]
        assert test["comparison"]["log_loss_improvement"]["is_better"] is True
        # 有校準的模型，對手是經過同樣校準的基準（不是只有訓練集的比例）
        assert report["baseline"]["kind"] == "calibrated_class_prior"
        assert set(report["baseline"]) == {
            "kind",
            "fitted_on",
            "probabilities",
            "train_probabilities",
        }
        assert report["verdict"]["beats_baseline"] is True

    async def test_report_has_what_is_needed_to_judge_the_probabilities(
        self, api_client: AsyncClient, model: dict[str, Any]
    ) -> None:
        response = await api_client.get(f"{MODELS}/{model['id']}/metrics")

        report = response.json()["data"]
        assert report["calibration"]["method"] == "sigmoid"
        assert report["calibration"]["fitted_on"] == "validation"
        for section in ("uncalibrated", "calibrated"):
            metrics = report["splits"]["test"][section]
            assert {"log_loss", "brier_tp", "brier_multiclass"} <= set(metrics)
            assert "expected_calibration_error_tp" in metrics
            curve = metrics["calibration_curve_tp"]
            assert sum(point["count"] for point in curve) == 90
            assert {"count", "mean_predicted", "observed_rate"} == set(curve[0])

    async def test_report_says_whether_the_top_scored_setups_did_better(
        self, api_client: AsyncClient, model: dict[str, Any]
    ) -> None:
        response = await api_client.get(f"{MODELS}/{model['id']}/metrics")

        selection = response.json()["data"]["selection"]
        assert selection["score"] == "p_tp"
        assert selection["split"] == "test"
        assert selection["count"] == 90
        assert {"selected", "lift", "mean_r", "top_share", "note"} <= set(selection)

    async def test_small_test_split_is_called_out(
        self, api_client: AsyncClient, model: dict[str, Any]
    ) -> None:
        response = await api_client.get(f"{MODELS}/{model['id']}/metrics")

        warnings = response.json()["data"]["warnings"]
        assert any("測試集只有 90 筆" in warning for warning in warnings)

    async def test_regression_report_is_per_target_and_has_no_calibration(
        self, api_client: AsyncClient, async_db: AsyncSession, small_dataset: str
    ) -> None:
        model = await train(
            api_client, async_db, small_dataset, name="r-model", spec=REGRESSOR_SPEC
        )

        response = await api_client.get(f"{MODELS}/{model['id']}/metrics")

        report = response.json()["data"]
        assert report["calibration"] is None
        assert set(report["splits"]["test"]) == {"realized_r_net", "mfe_r", "mae_r", "bars_held"}
        assert set(report["splits"]["test"]["realized_r_net"]) == {
            "model",
            "baseline",
            "comparison",
        }
        assert report["baseline"]["kind"] == "training_mean"
        assert set(report["baseline"]["values"]) == set(report["splits"]["test"])
        assert report["selection"]["score"] == "expected_r"


# ---- 預測 ----
class TestPredictions:
    async def test_predictions_are_listed_best_score_first_with_a_total(
        self, api_client: AsyncClient, model: dict[str, Any]
    ) -> None:
        response = await api_client.get(f"{MODELS}/{model['id']}/predictions")

        assert response.status_code == 200
        body = response.json()
        assert body["meta"] == {"total": 600, "limit": 100, "offset": 0}
        scores = [row["setup_score"] for row in body["data"]]
        assert len(scores) == 100
        assert scores == sorted(scores, reverse=True)

    async def test_prediction_names_its_setup_and_keeps_the_outcome_apart(
        self, api_client: AsyncClient, model: dict[str, Any]
    ) -> None:
        response = await api_client.get(
            f"{MODELS}/{model['id']}/predictions", params={"split": "test", "limit": 1}
        )

        (row,) = response.json()["data"]
        assert row["setup_id"].startswith("s")
        assert row["symbol"] in {"BTC-USDT-SWAP", "ETH-USDT-SWAP"}
        assert row["definition"] in {"alpha", "beta"}
        assert row["split"] == "test"
        assert row["setup_score"] == row["probability_tp"]
        assert row["risk_score"] == row["probability_sl"]
        assert set(row["actual"]) == {"outcome", "realized_r_net"}
        assert row["actual"]["outcome"] in {"tp_first", "sl_first", "time_expired"}
        assert row["contributions"][0]["feature"] in FEATURE_NAMES

    async def test_predictions_can_be_limited_to_one_split(
        self, api_client: AsyncClient, model: dict[str, Any]
    ) -> None:
        totals = {}
        for split in ("train", "validation", "test"):
            response = await api_client.get(
                f"{MODELS}/{model['id']}/predictions", params={"split": split, "limit": 1000}
            )
            body = response.json()
            totals[split] = body["meta"]["total"]
            assert {row["split"] for row in body["data"]} == {split}

        assert totals == {"train": 420, "validation": 90, "test": 90}

    async def test_pages_do_not_overlap(
        self, api_client: AsyncClient, model: dict[str, Any]
    ) -> None:
        seen: list[str] = []
        for offset in (0, 40, 80):
            response = await api_client.get(
                f"{MODELS}/{model['id']}/predictions",
                params={"split": "test", "limit": 40, "offset": offset},
            )
            seen.extend(row["setup_id"] for row in response.json()["data"])

        assert len(seen) == len(set(seen)) == 90

    @pytest.mark.parametrize(
        "params",
        [{"split": "purged"}, {"limit": 0}, {"limit": 1001}, {"offset": -1}, {"offset": 10**8}],
    )
    async def test_invalid_query_is_rejected(
        self, api_client: AsyncClient, model: dict[str, Any], params: dict[str, Any]
    ) -> None:
        response = await api_client.get(f"{MODELS}/{model['id']}/predictions", params=params)

        assert response.status_code == 422


# ---- 啟用 ----
class TestActivation:
    async def test_model_that_passes_every_check_is_put_in_use(
        self, api_client: AsyncClient, good_model: dict[str, Any]
    ) -> None:
        assert good_model["activation"]["passed"] is True

        response = await activate(api_client, good_model["id"])

        assert response.status_code == 200
        activated = response.json()["data"]
        assert activated["is_active"] is True
        assert activated["activated_by"] == "admin"
        assert activated["activated_at"] is not None
        assert activated["deactivated_at"] is None
        assert (await get_model(api_client, good_model["id"]))["is_active"] is True

    async def test_activation_is_recorded_with_the_checks_it_passed(
        self, api_client: AsyncClient, async_db: AsyncSession, good_model: dict[str, Any]
    ) -> None:
        await activate(api_client, good_model["id"])

        (entry,) = await audit_entries(async_db, model_api.ACTIVATE_AUDIT_ACTION)
        assert entry.actor == "admin"
        assert (entry.target_type, entry.target_id) == ("model", good_model["id"])
        assert entry.detail["name"] == "tp-model"
        assert entry.detail["version"] == 1
        assert entry.detail["replaced_model_id"] is None
        checks = {check["name"]: check["passed"] for check in entry.detail["checks"]}
        assert checks == {
            "test_samples": True,
            "beats_baseline": True,
            "calibrated": True,
            "score_direction": True,
            "calibration_error": True,
            "training_version": True,
            "library_versions": True,
            "artifact_checksum": True,
        }

    async def test_activation_requires_the_admin_key(
        self, api_client: AsyncClient, good_model: dict[str, Any]
    ) -> None:
        response = await api_client.post(f"{MODELS}/{good_model['id']}/activate")

        assert response.status_code == 401
        assert (await get_model(api_client, good_model["id"]))["is_active"] is False

    async def test_model_that_fails_a_check_is_refused_with_every_result(
        self, api_client: AsyncClient, model: dict[str, Any]
    ) -> None:
        response = await activate(api_client, model["id"])

        assert response.status_code == 409
        error = response.json()["error"]
        assert error["code"] == "MODEL_GATES_FAILED"
        checks = {check["name"]: check for check in error["details"]["checks"]}
        assert checks["test_samples"]["passed"] is False
        assert "至少要 200 筆" in checks["test_samples"]["detail"]
        assert checks["beats_baseline"]["passed"] is True
        assert (await get_model(api_client, model["id"]))["is_active"] is False

    async def test_refused_activation_is_recorded_too(
        self, api_client: AsyncClient, async_db: AsyncSession, model: dict[str, Any]
    ) -> None:
        await activate(api_client, model["id"])

        (entry,) = await audit_entries(async_db, model_api.REFUSED_AUDIT_ACTION)
        assert entry.target_id == model["id"]
        failed = {check["name"] for check in entry.detail["failed"]}
        assert "test_samples" in failed
        assert "beats_baseline" not in failed  # 只記錄沒有通過的項目
        assert await audit_entries(async_db, model_api.ACTIVATE_AUDIT_ACTION) == []

    @pytest.mark.parametrize(
        "request_options",
        [
            {"params": {"force": "true"}},
            {"params": {"skip_gates": "1"}},
            {"json": {"force": True, "override": True}},
        ],
    )
    async def test_there_is_no_way_to_skip_the_checks(
        self, api_client: AsyncClient, model: dict[str, Any], request_options: dict[str, Any]
    ) -> None:
        response = await api_client.post(
            f"{MODELS}/{model['id']}/activate", headers=ADMIN, **request_options
        )

        assert response.status_code == 409
        assert (await get_model(api_client, model["id"]))["is_active"] is False

    async def test_checks_are_run_again_instead_of_trusting_the_stored_result(
        self, api_client: AsyncClient, async_db: AsyncSession, model: dict[str, Any]
    ) -> None:
        await async_db.execute(
            update(ModelRecord)
            .where(ModelRecord.id == uuid.UUID(model["id"]))
            .values(gates={"passed": True, "checks": []})
        )
        await async_db.commit()

        response = await activate(api_client, model["id"])

        assert response.status_code == 409
        assert response.json()["error"]["code"] == "MODEL_GATES_FAILED"

    async def test_model_that_is_not_better_than_the_baseline_is_refused(
        self, api_client: AsyncClient, async_db: AsyncSession, settings: Settings
    ) -> None:
        noise = await store(async_db, settings, make_samples(LARGE, signal=0.0), name="noise-set")
        model = await train(api_client, async_db, noise)

        response = await activate(api_client, model["id"])

        assert model["beats_baseline"] is False
        assert response.status_code == 409
        checks = {c["name"]: c["passed"] for c in response.json()["error"]["details"]["checks"]}
        assert checks["test_samples"] is True
        assert checks["beats_baseline"] is False

    async def test_classifier_without_calibration_is_refused_even_if_it_beats_the_baseline(
        self, api_client: AsyncClient, async_db: AsyncSession, large_dataset: str
    ) -> None:
        model = await train(api_client, async_db, large_dataset, spec=UNCALIBRATED_SPEC)

        response = await activate(api_client, model["id"])

        assert model["beats_baseline"] is True
        assert response.status_code == 409
        checks = {c["name"]: c for c in response.json()["error"]["details"]["checks"]}
        assert checks["calibrated"]["passed"] is False
        assert "不能當成勝率" in checks["calibrated"]["detail"]

    async def test_model_whose_file_was_changed_is_refused(
        self, api_client: AsyncClient, async_db: AsyncSession, good_model: dict[str, Any]
    ) -> None:
        await async_db.execute(
            update(ModelArtifact)
            .where(ModelArtifact.model_id == uuid.UUID(good_model["id"]))
            .values(content=b"not the trained model")
        )
        await async_db.commit()

        response = await activate(api_client, good_model["id"])

        assert response.status_code == 409
        checks = {c["name"]: c for c in response.json()["error"]["details"]["checks"]}
        assert checks["artifact_checksum"]["passed"] is False
        assert "檢查碼不符" in checks["artifact_checksum"]["detail"]

    async def test_model_without_its_file_is_refused(
        self, api_client: AsyncClient, async_db: AsyncSession, good_model: dict[str, Any]
    ) -> None:
        await async_db.execute(
            delete(ModelArtifact).where(ModelArtifact.model_id == uuid.UUID(good_model["id"]))
        )
        await async_db.commit()

        response = await activate(api_client, good_model["id"])

        assert response.status_code == 409
        checks = {c["name"]: c for c in response.json()["error"]["details"]["checks"]}
        assert checks["artifact_checksum"]["passed"] is False
        assert "找不到" in checks["artifact_checksum"]["detail"]

    async def test_model_evaluated_by_an_older_version_of_the_rules_is_refused(
        self, api_client: AsyncClient, async_db: AsyncSession, good_model: dict[str, Any]
    ) -> None:
        """評估的算法改過之後，舊報告上的「比基準好」不是用現在的標準判定的。"""
        await async_db.execute(
            update(ModelRecord)
            .where(ModelRecord.id == uuid.UUID(good_model["id"]))
            .values(training_version="1.0.0")
        )
        await async_db.commit()

        response = await activate(api_client, good_model["id"])

        assert response.status_code == 409
        checks = {c["name"]: c for c in response.json()["error"]["details"]["checks"]}
        assert checks["training_version"]["passed"] is False
        assert "1.0.0" in checks["training_version"]["detail"]
        assert "重新訓練" in checks["training_version"]["detail"]
        detail = await get_model(api_client, good_model["id"])
        assert detail["is_active"] is False

    async def test_model_trained_in_a_different_environment_is_refused(
        self, api_client: AsyncClient, async_db: AsyncSession, good_model: dict[str, Any]
    ) -> None:
        libraries = {**good_model["library_versions"], "numpy": "0.0.1"}
        await async_db.execute(
            update(ModelRecord)
            .where(ModelRecord.id == uuid.UUID(good_model["id"]))
            .values(library_versions=libraries)
        )
        await async_db.commit()

        response = await activate(api_client, good_model["id"])

        assert response.status_code == 409
        checks = {c["name"]: c for c in response.json()["error"]["details"]["checks"]}
        assert checks["library_versions"]["passed"] is False
        assert "numpy（訓練時 0.0.1" in checks["library_versions"]["detail"]
        detail = await get_model(api_client, good_model["id"])
        assert detail["activation"]["passed"] is False

    async def test_model_that_is_already_in_use_cannot_be_activated_again(
        self, api_client: AsyncClient, good_model: dict[str, Any]
    ) -> None:
        await activate(api_client, good_model["id"])

        response = await activate(api_client, good_model["id"])

        assert response.status_code == 409
        assert response.json()["error"]["code"] == "MODEL_ALREADY_ACTIVE"

    async def test_activating_another_model_of_the_same_kind_replaces_the_one_in_use(
        self,
        api_client: AsyncClient,
        async_db: AsyncSession,
        good_model: dict[str, Any],
        large_dataset: str,
    ) -> None:
        newer = await train(api_client, async_db, large_dataset)
        await activate(api_client, good_model["id"])

        response = await activate(api_client, newer["id"])

        assert response.status_code == 200
        older = await get_model(api_client, good_model["id"])
        assert older["is_active"] is False
        assert older["deactivated_at"] is not None
        in_use = await api_client.get(MODELS, params={"is_active": "true"})
        assert [item["id"] for item in in_use.json()["data"]] == [newer["id"]]
        entries = await audit_entries(async_db, model_api.ACTIVATE_AUDIT_ACTION)
        assert entries[-1].detail["replaced_model_id"] == good_model["id"]

    async def test_one_model_of_each_kind_can_be_in_use_at_the_same_time(
        self,
        api_client: AsyncClient,
        async_db: AsyncSession,
        good_model: dict[str, Any],
        large_dataset: str,
    ) -> None:
        regression = await train(
            api_client, async_db, large_dataset, name="r-model", spec=REGRESSOR_SPEC
        )

        first = await activate(api_client, good_model["id"])
        second = await activate(api_client, regression["id"])

        assert (first.status_code, second.status_code) == (200, 200)
        in_use = await api_client.get(MODELS, params={"is_active": "true"})
        assert {item["task"] for item in in_use.json()["data"]} == {
            "classification",
            "regression",
        }

    async def test_training_a_new_model_never_changes_which_one_is_in_use(
        self,
        api_client: AsyncClient,
        async_db: AsyncSession,
        good_model: dict[str, Any],
        large_dataset: str,
    ) -> None:
        await activate(api_client, good_model["id"])

        newer = await train(api_client, async_db, large_dataset)

        assert newer["gates"]["passed"] is True
        assert newer["is_active"] is False
        assert (await get_model(api_client, good_model["id"]))["is_active"] is True

    async def test_unknown_model_cannot_be_activated(self, api_client: AsyncClient) -> None:
        response = await activate(api_client, str(uuid.uuid4()))

        assert response.status_code == 404


# ---- 停用 ----
class TestDeactivation:
    async def test_model_in_use_can_be_taken_out_of_use(
        self, api_client: AsyncClient, async_db: AsyncSession, good_model: dict[str, Any]
    ) -> None:
        await activate(api_client, good_model["id"])

        response = await api_client.post(f"{MODELS}/{good_model['id']}/deactivate", headers=ADMIN)

        assert response.status_code == 200
        stopped = response.json()["data"]
        assert stopped["is_active"] is False
        assert stopped["deactivated_at"] is not None
        assert stopped["activated_at"] is not None  # 保留上一次啟用的時間
        (entry,) = await audit_entries(async_db, model_api.DEACTIVATE_AUDIT_ACTION)
        assert entry.target_id == good_model["id"]
        assert entry.detail == {"name": "tp-model", "version": 1, "task": "classification"}

    async def test_deactivated_model_can_be_put_back_in_use(
        self, api_client: AsyncClient, good_model: dict[str, Any]
    ) -> None:
        await activate(api_client, good_model["id"])
        await api_client.post(f"{MODELS}/{good_model['id']}/deactivate", headers=ADMIN)

        response = await activate(api_client, good_model["id"])

        assert response.status_code == 200
        assert response.json()["data"]["is_active"] is True
        assert response.json()["data"]["deactivated_at"] is None

    async def test_model_that_is_not_in_use_cannot_be_deactivated(
        self, api_client: AsyncClient, good_model: dict[str, Any]
    ) -> None:
        response = await api_client.post(f"{MODELS}/{good_model['id']}/deactivate", headers=ADMIN)

        assert response.status_code == 409
        assert response.json()["error"]["code"] == "MODEL_NOT_ACTIVE"

    async def test_deactivation_requires_the_admin_key(
        self, api_client: AsyncClient, good_model: dict[str, Any]
    ) -> None:
        await activate(api_client, good_model["id"])

        response = await api_client.post(f"{MODELS}/{good_model['id']}/deactivate")

        assert response.status_code == 401
        assert (await get_model(api_client, good_model["id"]))["is_active"] is True

    async def test_unknown_model_cannot_be_deactivated(self, api_client: AsyncClient) -> None:
        response = await api_client.post(f"{MODELS}/{uuid.uuid4()}/deactivate", headers=ADMIN)

        assert response.status_code == 404
