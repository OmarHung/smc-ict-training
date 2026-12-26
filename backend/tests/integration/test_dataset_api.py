"""Dataset API 與 `/analysis/setups` 的整合測試（真實測試資料庫；背景工作派送以假的派送器取代）。

`/datasets/build` 只建立並派送建置；測試裡用同一個交易直接執行，等同 worker 做的事。
"""

import asyncio
import contextlib
import io
import json
import uuid
from datetime import timedelta
from typing import Any

import polars as pl
import pytest
import pytest_asyncio
from httpx import AsyncClient
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.errors import AppError
from app.core.jobs import JobStatus
from app.models import AuditLog, DatasetVersion
from app.repositories.datasets import SetupFilter
from app.repositories.market_data import find_symbol
from app.schemas.dataset import ExportFormat
from app.services import dataset_api
from app.services.bootstrap import ensure_reference_data
from app.services.dataset_build import DatasetBuildError, build_dataset
from app.workers.dataset_tasks import BUILD_DATASET_TASK
from tests.conftest import TEST_ADMIN_KEY
from tests.fixtures.bars import BAR_START
from tests.fixtures.dataset_db import (
    BTC,
    ETH,
    M5,
    MODELS,
    RANGE_END,
    RANGE_START,
    make_recipe,
    store_series,
)
from tests.fixtures.job_locks import held_by_a_worker
from tests.fixtures.setups import make_definition

pytestmark = pytest.mark.integration

ADMIN = {"X-API-Key": TEST_ADMIN_KEY}
MAX_BARS = 100_000
BUILD = "/api/v1/datasets/build"


def recipe_payload(**changes: Any) -> dict[str, Any]:
    """與 `make_recipe()` 相同的配方，寫成 API 接受的 JSON（不含 versions）。"""
    payload = make_recipe().to_dict()
    del payload["versions"]
    return {**payload, **changes}


def build_payload(name: str = "api-set", **recipe_changes: Any) -> dict[str, Any]:
    return {"name": name, "description": "API 測試", "recipe": recipe_payload(**recipe_changes)}


async def seed(
    async_db: AsyncSession, settings: Settings, *, symbols: tuple[str, ...] = (BTC,), **options: Any
) -> None:
    def arrange(session: Session) -> None:
        ensure_reference_data(session, settings)
        for index, name in enumerate(symbols):
            symbol = find_symbol(session, settings.default_exchange, name)
            assert symbol is not None
            store_series(session, symbol.id, seed=11 + index, **options)

    await async_db.run_sync(arrange)
    await async_db.commit()


@pytest_asyncio.fixture
async def seeded(async_db: AsyncSession, settings: Settings) -> None:
    """預設標的 + BTC 的 5m / 15m / 1H 合成 K 線。"""
    await seed(async_db, settings)


async def execute_pending(async_db: AsyncSession, version_id: str) -> None:
    """做 worker 會做的事：建置已建立的資料集版本。"""

    def work(session: Session) -> None:
        build_dataset(session, uuid.UUID(version_id), max_bars=MAX_BARS)

    await async_db.run_sync(work)
    await async_db.commit()


async def request_build(api_client: AsyncClient, **options: Any) -> dict[str, Any]:
    response = await api_client.post(BUILD, json=build_payload(**options), headers=ADMIN)
    assert response.status_code == 202, response.text
    return response.json()["data"]


@pytest_asyncio.fixture
async def built(api_client: AsyncClient, async_db: AsyncSession, seeded: None) -> dict[str, Any]:
    """一個已經建好的資料集版本（回傳它的詳細內容）。"""
    version = await request_build(api_client)
    await execute_pending(async_db, version["id"])
    response = await api_client.get(f"/api/v1/datasets/{version['id']}")
    assert response.status_code == 200, response.text
    return response.json()["data"]


# ---- 建立 ----
class TestBuildRequest:
    async def test_build_is_created_and_handed_to_the_worker(
        self, api_client: AsyncClient, seeded: None, dispatched_jobs: list[tuple[str, str]]
    ) -> None:
        response = await api_client.post(BUILD, json=build_payload(), headers=ADMIN)

        assert response.status_code == 202, response.text
        data = response.json()["data"]
        assert (data["name"], data["version"], data["status"]) == ("api-set", 1, "pending")
        assert (data["exchange"], data["symbols"]) == ("okx", [BTC])
        assert data["definitions"] == sorted(f"{model}_test" for model in MODELS)
        assert data["recipe_fingerprint"] == make_recipe().fingerprint()
        assert set(data["versions"]) == {"rule", "setup", "feature", "label", "dataset"}
        assert dispatched_jobs == [(BUILD_DATASET_TASK, data["id"])]

    async def test_build_requires_the_admin_key(
        self, api_client: AsyncClient, seeded: None
    ) -> None:
        missing = await api_client.post(BUILD, json=build_payload())
        wrong = await api_client.post(BUILD, json=build_payload(), headers={"X-API-Key": "nope"})

        assert (missing.status_code, wrong.status_code) == (401, 401)

    async def test_build_is_recorded_in_the_audit_log(
        self, api_client: AsyncClient, async_db: AsyncSession, seeded: None
    ) -> None:
        version = await request_build(api_client)

        entry = (
            await async_db.scalars(
                select(AuditLog).where(AuditLog.action == dataset_api.BUILD_AUDIT_ACTION)
            )
        ).one()
        assert (entry.target_type, entry.target_id) == ("dataset_version", version["id"])
        assert entry.detail["name"] == "api-set"
        assert entry.detail["symbols"] == [BTC]
        assert entry.detail["recipe_fingerprint"] == version["recipe_fingerprint"]

    async def test_same_name_creates_the_next_version(
        self, api_client: AsyncClient, seeded: None
    ) -> None:
        first = await request_build(api_client)
        second = await request_build(api_client)

        assert (first["version"], second["version"]) == (1, 2)
        assert first["dataset_id"] == second["dataset_id"]

    async def test_exchange_defaults_to_the_configured_one(
        self, api_client: AsyncClient, seeded: None
    ) -> None:
        recipe = recipe_payload()
        del recipe["exchange"]

        response = await api_client.post(
            BUILD, json={"name": "api-set", "recipe": recipe}, headers=ADMIN
        )

        assert response.status_code == 202, response.text
        assert response.json()["data"]["exchange"] == "okx"

    async def test_builtin_definitions_can_be_chosen_by_name(
        self, api_client: AsyncClient, async_db: AsyncSession, settings: Settings
    ) -> None:
        await seed(async_db, settings)
        recipe = {
            "symbols": [BTC],
            "start": RANGE_START.isoformat(),
            "end": RANGE_END.isoformat(),
            "definitions": ["sweep_mss_fvg_15m"],
            "warmup_days": 2,
            "regime": {"timeframe": "1H"},
        }

        response = await api_client.post(
            BUILD, json={"name": "builtin", "recipe": recipe}, headers=ADMIN
        )

        # 內建的 15m 定義以 1H 與 4H 判斷方向；測試資料沒有 4H
        assert response.status_code == 422, response.text
        assert response.json()["error"]["code"] == "NO_CANDLES"
        assert "4H" in response.json()["error"]["message"]

    @pytest.mark.parametrize(
        "body",
        [
            {"name": "bad name", "recipe": {}},
            {"name": "", "recipe": {}},
            {"name": "ok", "recipe": {}, "extra": 1},
            {"name": "ok"},
            {"name": "ok", "recipe": "not-an-object"},
            {"name": "ok", "description": "x" * 2001, "recipe": {}},
        ],
    )
    async def test_malformed_request_is_rejected(
        self, api_client: AsyncClient, seeded: None, body: dict[str, Any]
    ) -> None:
        response = await api_client.post(BUILD, json=body, headers=ADMIN)

        assert response.status_code == 422
        assert response.json()["success"] is False

    @pytest.mark.parametrize(
        ("changes", "message"),
        [
            ({"unknown_field": 1}, "未知的欄位"),
            ({"definitions": ["no_such_definition"]}, "沒有名為"),
            ({"end": "2026-03-01T00:00:00Z"}, "end"),
            ({"start": "2026-03-04"}, "帶時區"),
            ({"split": {"train": 0.9, "validation": 0.3, "test": 0.1}}, "split"),
            ({"versions": {"rule": "0"}}, "versions"),
            ({"symbols": []}, "symbols"),
        ],
    )
    async def test_invalid_recipe_is_explained(
        self,
        api_client: AsyncClient,
        seeded: None,
        dispatched_jobs: list[tuple[str, str]],
        changes: dict[str, Any],
        message: str,
    ) -> None:
        response = await api_client.post(BUILD, json=build_payload(**changes), headers=ADMIN)

        assert response.status_code == 422, response.text
        error = response.json()["error"]
        assert error["code"] == "VALIDATION_ERROR"
        assert message in error["message"]
        assert dispatched_jobs == []

    @pytest.mark.parametrize(
        "changes",
        [
            {"start": "0001-01-01T00:00:00Z", "end": "0001-01-02T00:00:00Z"},
            {"start": "9999-12-30T00:00:00Z", "end": "9999-12-31T00:00:00Z"},
            {"start": "1999-12-31T00:00:00Z", "end": "2000-01-05T00:00:00Z"},
            {"start": "2099-12-30T00:00:00Z", "end": "2100-01-02T00:00:00Z"},
        ],
    )
    async def test_time_range_far_from_any_real_market_data_is_rejected(
        self, api_client: AsyncClient, seeded: None, changes: dict[str, Any]
    ) -> None:
        """太早或太晚的時間再往前後推算載入範圍會超出日期的表示範圍。"""
        response = await api_client.post(BUILD, json=build_payload(**changes), headers=ADMIN)

        assert response.status_code == 422, response.text
        error = response.json()["error"]
        assert error["code"] == "VALIDATION_ERROR"
        assert "2000" in error["message"] and "2100" in error["message"]

    @pytest.mark.parametrize("depth", [50, 3000])
    async def test_deeply_nested_recipe_is_rejected(
        self, api_client: AsyncClient, seeded: None, depth: int
    ) -> None:
        """深到會耗盡呼叫堆疊的輸入也要得到 422，而不是 500。"""
        nested = '{"a":' * depth + "1" + "}" * depth
        body = json.dumps(build_payload(smc_configs={"15m": "NESTED"})).replace('"NESTED"', nested)

        response = await api_client.post(
            BUILD, content=body, headers={**ADMIN, "content-type": "application/json"}
        )

        assert response.status_code == 422, response.text
        assert "巢狀" in response.json()["error"]["message"]

    @pytest.mark.parametrize("where", ["description", "definition", "time"])
    async def test_text_with_a_nul_character_is_rejected(
        self,
        api_client: AsyncClient,
        seeded: None,
        dispatched_jobs: list[tuple[str, str]],
        where: str,
    ) -> None:
        """PostgreSQL 的文字與 JSONB 欄位都不能存 NUL 字元；要在寫入之前擋下。"""
        payload = build_payload(name="nul-set")
        if where == "description":
            payload["description"] = "abc\u0000def"
        elif where == "definition":
            payload["recipe"]["definitions"][0]["description"] = "abc\u0000def"
        else:
            payload["recipe"]["start"] += "\u0000"

        response = await api_client.post(BUILD, json=payload, headers=ADMIN)

        assert response.status_code == 422, response.text
        assert "NUL" in json.dumps(response.json()["error"], ensure_ascii=False)
        assert dispatched_jobs == []

    @pytest.mark.parametrize("where", ["description", "definition"])
    async def test_text_that_is_not_valid_unicode_is_rejected(
        self,
        api_client: AsyncClient,
        seeded: None,
        dispatched_jobs: list[tuple[str, str]],
        where: str,
    ) -> None:
        """JSON 可以寫出不成對的代理字元（`\\ud800`），但它不是合法的文字，資料庫存不了。"""
        body = json.dumps(build_payload(name="broken-text"))
        marker = '"API 測試"' if where == "description" else None
        if marker is None:
            payload = build_payload(name="broken-text")
            payload["recipe"]["definitions"][0]["description"] = "MARKER"
            body, marker = json.dumps(payload), '"MARKER"'
        assert body.count(marker) == 1 or json.dumps("API 測試") in body
        body = body.replace(
            json.dumps("API 測試") if where == "description" else marker, '"\\ud800"'
        )

        response = await api_client.post(
            BUILD, content=body, headers={**ADMIN, "content-type": "application/json"}
        )

        assert response.status_code == 422, response.text
        assert dispatched_jobs == []

    async def test_field_name_that_is_not_valid_unicode_is_rejected_without_a_server_error(
        self, api_client: AsyncClient, seeded: None, dispatched_jobs: list[tuple[str, str]]
    ) -> None:
        """不認得的欄位名稱會被寫進錯誤訊息；它不是合法的文字時，回應仍然要送得出去。"""
        body = json.dumps(build_payload(name="broken-key"))
        assert body.count('"recipe": {') == 1
        body = body.replace('"recipe": {', '"recipe": {"\\ud800": 1, ')

        response = await api_client.post(
            BUILD, content=body, headers={**ADMIN, "content-type": "application/json"}
        )

        assert response.status_code == 422, response.text
        assert response.json()["error"]["code"] == "VALIDATION_ERROR"
        assert dispatched_jobs == []

    async def test_description_that_is_not_valid_unicode_says_what_is_wrong(
        self, api_client: AsyncClient, seeded: None, dispatched_jobs: list[tuple[str, str]]
    ) -> None:
        body = json.dumps(build_payload(name="broken-text"))
        assert body.count(json.dumps("API 測試")) == 1
        body = body.replace(json.dumps("API 測試"), '"\\ud83d"')

        response = await api_client.post(
            BUILD, content=body, headers={**ADMIN, "content-type": "application/json"}
        )

        error = json.dumps(response.json()["error"], ensure_ascii=False)
        assert response.status_code == 422, response.text
        assert "代理字元" in error
        assert "codec" not in error
        assert dispatched_jobs == []

    async def test_unknown_symbol_is_not_found(self, api_client: AsyncClient, seeded: None) -> None:
        response = await api_client.post(
            BUILD, json=build_payload(symbols=["SOL-USDT-SWAP"]), headers=ADMIN
        )

        assert response.status_code == 404
        assert "SOL-USDT-SWAP" in response.json()["error"]["message"]

    async def test_symbol_without_candles_is_refused_before_anything_is_created(
        self,
        api_client: AsyncClient,
        async_db: AsyncSession,
        seeded: None,
        dispatched_jobs: list[tuple[str, str]],
    ) -> None:
        response = await api_client.post(
            BUILD, json=build_payload(symbols=[BTC, ETH]), headers=ADMIN
        )

        assert response.status_code == 422
        error = response.json()["error"]
        assert error["code"] == "NO_CANDLES"
        assert ETH in error["message"]
        assert dispatched_jobs == []
        assert (await async_db.scalars(select(DatasetVersion))).all() == []

    async def test_range_without_candles_is_refused(
        self, api_client: AsyncClient, seeded: None
    ) -> None:
        changes = {
            "start": (BAR_START + timedelta(days=13)).isoformat(),
            "end": (BAR_START + timedelta(days=14)).isoformat(),
            "warmup_days": 5,
        }

        response = await api_client.post(BUILD, json=build_payload(**changes), headers=ADMIN)

        assert response.status_code == 422
        assert response.json()["error"]["code"] == "NO_CANDLES"
        assert "指定的範圍" in response.json()["error"]["message"]

    async def test_missing_lower_timeframe_is_allowed(
        self, api_client: AsyncClient, async_db: AsyncSession, settings: Settings
    ) -> None:
        await seed(async_db, settings, skip=(M5,))

        response = await api_client.post(BUILD, json=build_payload(), headers=ADMIN)

        assert response.status_code == 202, response.text

    async def test_build_over_the_bar_limit_is_refused(
        self,
        api_client: AsyncClient,
        seeded: None,
        settings: Settings,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        monkeypatch.setattr(settings, "dataset_max_bars", 100)

        response = await api_client.post(BUILD, json=build_payload(), headers=ADMIN)

        assert response.status_code == 422
        assert response.json()["error"]["code"] == "TOO_MANY_BARS"
        assert "100" in response.json()["error"]["message"]

    async def test_queue_failure_is_reported_and_the_version_is_marked_failed(
        self, async_db: AsyncSession, seeded: None, settings: Settings
    ) -> None:
        def broken(task_name: str, job_id: str) -> str:
            raise ConnectionError("redis://user:secret@queue:6379")

        from app.schemas.dataset import DatasetBuildRequest

        with pytest.raises(AppError) as caught:
            await dataset_api.request_build(
                async_db,
                DatasetBuildRequest(**build_payload()),
                default_exchange=settings.default_exchange,
                actor="admin",
                request_ip=None,
                dispatch=broken,
                max_bars=MAX_BARS,
            )

        assert caught.value.status_code == 503
        assert "secret" not in str(caught.value.message)
        version = (await async_db.scalars(select(DatasetVersion))).one()
        assert version.status == JobStatus.FAILED


# ---- 清單與詳細內容 ----
class TestVersions:
    @pytest.mark.parametrize("newest", ["alpha", "beta"])
    async def test_list_shows_the_newest_first(
        self, api_client: AsyncClient, async_db: AsyncSession, seeded: None, newest: str
    ) -> None:
        """測試裡的兩個版本在同一個交易內建立，時間相同；這裡明確指定先後再檢查順序。"""
        created = {name: await request_build(api_client, name=name) for name in ("alpha", "beta")}
        older = next(name for name in created if name != newest)
        await async_db.execute(
            update(DatasetVersion)
            .where(DatasetVersion.id == uuid.UUID(created[older]["id"]))
            .values(created_at=DatasetVersion.created_at - timedelta(hours=1))
        )
        await async_db.commit()

        response = await api_client.get("/api/v1/datasets")

        assert response.status_code == 200
        ids = [item["id"] for item in response.json()["data"]]
        assert ids == [created[newest]["id"], created[older]["id"]]
        assert "recipe" not in response.json()["data"][0]

    async def test_list_can_be_filtered(
        self, api_client: AsyncClient, async_db: AsyncSession, seeded: None
    ) -> None:
        alpha = await request_build(api_client, name="alpha")
        beta = await request_build(api_client, name="beta")
        await execute_pending(async_db, beta["id"])

        by_name = await api_client.get("/api/v1/datasets", params={"name": "alpha"})
        by_status = await api_client.get("/api/v1/datasets", params={"status": "succeeded"})
        limited = await api_client.get("/api/v1/datasets", params={"limit": 1})

        assert [item["id"] for item in by_name.json()["data"]] == [alpha["id"]]
        assert [item["id"] for item in by_status.json()["data"]] == [beta["id"]]
        assert len(limited.json()["data"]) == 1

    async def test_detail_of_a_built_version(self, built: dict[str, Any]) -> None:
        assert built["status"] == "succeeded"
        assert built["setup_count"] >= built["sample_count"] > 50
        assert built["recipe"]["symbols"] == [BTC]
        assert built["recipe"]["versions"] == built["versions"]
        assert built["source_data"]["symbols"][BTC]["series"]["15m"]["bars"] > 0
        assert len(built["content_checksum"]) == 64
        assert len(built["source_data_version"]) == 64
        assert built["quality_status"] == "warn"
        assert {item["name"] for item in built["quality"]} >= {"split", "source_gaps"}

    async def test_detail_of_a_pending_version_has_no_content_yet(
        self, api_client: AsyncClient, seeded: None
    ) -> None:
        version = await request_build(api_client)

        response = await api_client.get(f"/api/v1/datasets/{version['id']}")

        data = response.json()["data"]
        assert (data["status"], data["content_checksum"], data["quality"]) == (
            "pending",
            None,
            None,
        )

    async def test_unknown_version_is_not_found(self, api_client: AsyncClient) -> None:
        for suffix in ("", "/statistics", "/samples", "/export"):
            response = await api_client.get(f"/api/v1/datasets/{uuid.uuid4()}{suffix}")

            assert response.status_code == 404, suffix

    async def test_malformed_id_is_rejected(self, api_client: AsyncClient) -> None:
        response = await api_client.get("/api/v1/datasets/not-a-uuid")

        assert response.status_code == 422


# ---- 統計 ----
class TestStatistics:
    async def test_statistics_of_a_built_version(
        self, api_client: AsyncClient, built: dict[str, Any]
    ) -> None:
        response = await api_client.get(f"/api/v1/datasets/{built['id']}/statistics")

        assert response.status_code == 200, response.text
        data = response.json()["data"]
        assert data["dataset_version_id"] == built["id"]
        assert data["statistics"]["setups"]["total"] == built["setup_count"]
        assert data["statistics"]["samples"]["overall"]["samples"] == built["sample_count"]
        assert data["quality_status"] == "warn"
        assert data["quality"] == built["quality"]

    async def test_statistics_are_not_available_until_the_build_succeeds(
        self, api_client: AsyncClient, seeded: None
    ) -> None:
        version = await request_build(api_client)

        for suffix in ("/statistics", "/samples", "/export"):
            response = await api_client.get(f"/api/v1/datasets/{version['id']}{suffix}")

            assert response.status_code == 409, suffix
            assert response.json()["error"]["code"] == "DATASET_NOT_READY"


# ---- 樣本 ----
class TestSamples:
    async def test_samples_are_returned_in_time_order_with_a_total(
        self, api_client: AsyncClient, built: dict[str, Any]
    ) -> None:
        response = await api_client.get(
            f"/api/v1/datasets/{built['id']}/samples", params={"limit": 20}
        )

        assert response.status_code == 200, response.text
        body = response.json()
        times = [item["detected_at"] for item in body["data"]]
        assert len(times) == 20
        assert times == sorted(times)
        assert body["meta"] == {"total": built["sample_count"], "limit": 20, "offset": 0}

    async def test_sample_has_the_setup_its_features_and_its_label(
        self, api_client: AsyncClient, built: dict[str, Any]
    ) -> None:
        response = await api_client.get(
            f"/api/v1/datasets/{built['id']}/samples", params={"limit": 1}
        )

        (sample,) = response.json()["data"]
        assert sample["symbol"] == BTC
        assert sample["status"] == "valid"
        assert sample["setup_type"] == sample["model"].upper()
        assert sample["entry_zone"]["low"] <= sample["entry_price"] <= sample["entry_zone"]["high"]
        assert sample["reference_price"] > 0
        assert sample["label"]["outcome"] in {
            "tp_first",
            "sl_first",
            "time_expired",
            "cancelled",
            "incomplete",
        }
        assert "is_long" in sample["features"]
        assert sample["feature_version"] == built["versions"]["feature"]

    async def test_pages_do_not_overlap(
        self, api_client: AsyncClient, built: dict[str, Any]
    ) -> None:
        url = f"/api/v1/datasets/{built['id']}/samples"

        first = await api_client.get(url, params={"limit": 10})
        second = await api_client.get(url, params={"limit": 10, "offset": 10})
        beyond = await api_client.get(url, params={"offset": built["sample_count"]})

        first_ids = [item["setup_id"] for item in first.json()["data"]]
        second_ids = [item["setup_id"] for item in second.json()["data"]]
        assert len(set(first_ids) | set(second_ids)) == 20
        assert beyond.json()["data"] == []

    @pytest.mark.parametrize(
        ("params", "field", "value"),
        [
            ({"split": "train"}, ("label", "split"), "train"),
            ({"outcome": "sl_first"}, ("label", "outcome"), "sl_first"),
            ({"direction": "short"}, ("direction",), "short"),
            ({"definition": "ote_entry_test"}, ("definition",), "ote_entry_test"),
            ({"symbol": BTC}, ("symbol",), BTC),
        ],
    )
    async def test_samples_can_be_filtered(
        self,
        api_client: AsyncClient,
        built: dict[str, Any],
        params: dict[str, str],
        field: tuple[str, ...],
        value: str,
    ) -> None:
        response = await api_client.get(
            f"/api/v1/datasets/{built['id']}/samples", params={**params, "limit": 500}
        )

        assert response.status_code == 200, response.text
        body = response.json()
        assert 0 < body["meta"]["total"] < built["sample_count"] or params == {"symbol": BTC}
        for item in body["data"]:
            found: Any = item
            for key in field:
                found = found[key]
            assert found == value

    async def test_samples_can_be_limited_to_a_time_window(
        self, api_client: AsyncClient, built: dict[str, Any]
    ) -> None:
        start = (RANGE_START + timedelta(days=2)).isoformat()
        end = (RANGE_START + timedelta(days=4)).isoformat()

        response = await api_client.get(
            f"/api/v1/datasets/{built['id']}/samples",
            params={"start": start, "end": end, "limit": 500},
        )

        times = [item["detected_at"] for item in response.json()["data"]]
        assert times
        assert all(start[:19] <= moment[:19] < end[:19] for moment in times)

    @pytest.mark.parametrize(
        "params",
        [
            {"limit": 0},
            {"limit": 5000},
            {"offset": -1},
            {"offset": 9223372036854775808},
            {"split": "holdout"},
            {"outcome": "won"},
            {"direction": "up"},
            {"start": "2026-03-04"},
            {"start": "0001-01-01T00:00:00+14:00"},
            {"end": "9999-12-31T23:59:59-12:00"},
        ],
    )
    async def test_invalid_query_is_rejected(
        self, api_client: AsyncClient, built: dict[str, Any], params: dict[str, Any]
    ) -> None:
        response = await api_client.get(f"/api/v1/datasets/{built['id']}/samples", params=params)

        assert response.status_code == 422


# ---- 匯出 ----
class TestExport:
    async def test_csv_has_one_row_per_sample(
        self, api_client: AsyncClient, built: dict[str, Any]
    ) -> None:
        response = await api_client.get(f"/api/v1/datasets/{built['id']}/export")

        assert response.status_code == 200, response.text
        assert response.headers["content-type"].startswith("text/csv")
        assert response.headers["content-disposition"] == 'attachment; filename="api-set-v1.csv"'
        frame = pl.read_csv(io.BytesIO(response.content))
        assert frame.height == built["sample_count"]
        assert frame["setup_id"].n_unique() == frame.height
        assert frame["detected_at"].is_sorted()

    async def test_columns_separate_features_from_labels(
        self, api_client: AsyncClient, built: dict[str, Any]
    ) -> None:
        response = await api_client.get(
            f"/api/v1/datasets/{built['id']}/export", params={"format": "parquet"}
        )

        assert response.status_code == 200, response.text
        assert response.headers["content-disposition"].endswith('.parquet"')
        frame = pl.read_parquet(io.BytesIO(response.content))
        features = [name for name in frame.columns if name.startswith("feature_")]
        labels = [name for name in frame.columns if name.startswith("label_")]
        statistics = await api_client.get(f"/api/v1/datasets/{built['id']}/statistics")
        names = statistics.json()["data"]["statistics"]["features"]["names"]
        assert features == [f"feature_{name}" for name in names]
        assert {"label_outcome", "label_is_win", "label_realized_r_net", "label_end_time"} <= set(
            labels
        )
        assert {"setup_id", "symbol", "detected_at", "split", "sample_weight"} <= set(frame.columns)
        assert "reference_price" in frame.columns
        assert frame.schema["detected_at"] == pl.Datetime("us", "UTC")
        assert all(frame.schema[name] == pl.Float64 for name in features)

    async def test_export_matches_the_stored_samples(
        self, api_client: AsyncClient, built: dict[str, Any]
    ) -> None:
        exported = await api_client.get(
            f"/api/v1/datasets/{built['id']}/export", params={"format": "parquet"}
        )
        listed = await api_client.get(
            f"/api/v1/datasets/{built['id']}/samples", params={"limit": 1}
        )

        row = pl.read_parquet(io.BytesIO(exported.content)).row(0, named=True)
        (sample,) = listed.json()["data"]
        assert row["setup_id"] == sample["setup_id"]
        assert row["entry_price"] == pytest.approx(sample["entry_price"])
        assert row["label_outcome"] == sample["label"]["outcome"]
        assert row["split"] == sample["label"]["split"]
        assert row["feature_is_long"] == sample["features"]["is_long"]
        # 這個定義沒有的條件特徵是空值，不是 0
        missing = [name for name, value in row.items() if name.startswith("feature_cond_")]
        assert any(row[name] is None for name in missing)

    async def test_export_can_be_limited_to_one_split(
        self, api_client: AsyncClient, built: dict[str, Any]
    ) -> None:
        response = await api_client.get(
            f"/api/v1/datasets/{built['id']}/export", params={"split": "test"}
        )

        frame = pl.read_csv(io.BytesIO(response.content))
        assert 0 < frame.height < built["sample_count"]
        assert set(frame["split"]) == {"test"}
        assert response.headers["content-disposition"].endswith('api-set-v1-test.csv"')

    @pytest.mark.parametrize("file_format", ["csv", "parquet"])
    async def test_every_split_has_the_same_columns_as_the_whole_dataset(
        self, api_client: AsyncClient, built: dict[str, Any], file_format: str
    ) -> None:
        """分段匯出的檔案要能直接接在一起：欄位不可以隨著那一段剛好有哪些樣本而變。"""

        async def columns(**params: str) -> list[str]:
            response = await api_client.get(
                f"/api/v1/datasets/{built['id']}/export", params={"format": file_format, **params}
            )
            assert response.status_code == 200, response.text
            content = io.BytesIO(response.content)
            frame = pl.read_parquet(content) if file_format == "parquet" else pl.read_csv(content)
            return frame.columns

        whole = await columns()
        statistics = await api_client.get(f"/api/v1/datasets/{built['id']}/statistics")
        names = statistics.json()["data"]["statistics"]["features"]["names"]

        assert [name for name in whole if name.startswith("feature_")] == [
            f"feature_{name}" for name in names
        ]
        for split in ("train", "validation", "test", "purged"):
            assert await columns(split=split) == whole, split

    async def test_export_can_be_limited_to_a_time_range(
        self, api_client: AsyncClient, built: dict[str, Any]
    ) -> None:
        middle = (RANGE_START + (RANGE_END - RANGE_START) / 2).replace(microsecond=0)
        url = f"/api/v1/datasets/{built['id']}/export"

        earlier = await api_client.get(url, params={"format": "parquet", "end": middle.isoformat()})
        later = await api_client.get(url, params={"format": "parquet", "start": middle.isoformat()})

        first = pl.read_parquet(io.BytesIO(earlier.content))
        second = pl.read_parquet(io.BytesIO(later.content))
        assert first.height > 0 and second.height > 0
        assert first.height + second.height == built["sample_count"]
        assert first["detected_at"].max() < middle <= second["detected_at"].min()
        # 兩個檔案可以直接接起來，就是整份資料集
        whole = await api_client.get(url, params={"format": "parquet"})
        assert pl.concat([first, second]).equals(pl.read_parquet(io.BytesIO(whole.content)))
        stamp = middle.strftime("%Y%m%dT%H%M%SZ")
        assert earlier.headers["content-disposition"].endswith(f'api-set-v1-to-{stamp}.parquet"')
        assert later.headers["content-disposition"].endswith(f'api-set-v1-from-{stamp}.parquet"')

    async def test_time_range_without_any_sample_is_an_empty_file_with_every_column(
        self, api_client: AsyncClient, built: dict[str, Any]
    ) -> None:
        url = f"/api/v1/datasets/{built['id']}/export"
        long_ago = (RANGE_START - timedelta(days=30)).isoformat()

        empty = await api_client.get(url, params={"format": "parquet", "end": long_ago})
        whole = await api_client.get(url, params={"format": "parquet"})

        frame = pl.read_parquet(io.BytesIO(empty.content))
        assert empty.status_code == 200
        assert frame.height == 0
        assert frame.schema == pl.read_parquet(io.BytesIO(whole.content)).schema

    async def test_samples_are_read_in_batches_without_changing_the_result(
        self, api_client: AsyncClient, built: dict[str, Any], monkeypatch: pytest.MonkeyPatch
    ) -> None:
        url = f"/api/v1/datasets/{built['id']}/export"
        in_one_go = await api_client.get(url, params={"format": "parquet"})
        sizes: list[int] = []
        original = dataset_api.batch_table

        def recording(rows: Any, feature_names: Any) -> pl.DataFrame:
            sizes.append(len(rows))
            return original(rows, feature_names)

        monkeypatch.setattr(dataset_api, "EXPORT_BATCH_ROWS", 7)
        monkeypatch.setattr(dataset_api, "batch_table", recording)

        in_batches = await api_client.get(url, params={"format": "parquet"})

        assert len(sizes) > 1 and max(sizes) == 7
        assert sum(sizes) == built["sample_count"]
        assert pl.read_parquet(io.BytesIO(in_batches.content)).equals(
            pl.read_parquet(io.BytesIO(in_one_go.content))
        )

    @pytest.mark.parametrize(
        "params",
        [
            {"format": "xlsx"},
            {"split": "holdout"},
            {"start": "2026-03-04"},
            {"end": "not-a-time"},
            {"start": "2026-03-05T00:00:00Z", "end": "2026-03-04T00:00:00Z"},
            {"start": "0001-01-01T00:00:00+14:00"},
            {"end": "9999-12-31T23:59:59-12:00"},
            {"start": "1999-12-31T23:59:59Z"},
            {"end": "2100-01-01T00:00:00Z"},
        ],
    )
    async def test_invalid_query_is_rejected(
        self, api_client: AsyncClient, built: dict[str, Any], params: dict[str, str]
    ) -> None:
        response = await api_client.get(f"/api/v1/datasets/{built['id']}/export", params=params)

        assert response.status_code == 422

    async def test_export_is_refused_while_too_many_are_already_running(
        self, api_client: AsyncClient, built: dict[str, Any], monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(dataset_api, "_EXPORT_SLOTS", asyncio.Semaphore(0))

        response = await api_client.get(f"/api/v1/datasets/{built['id']}/export")

        assert response.status_code == 429
        assert response.json()["error"]["code"] == "EXPORT_BUSY"

    async def test_slot_is_released_after_an_export_even_when_it_fails(
        self, api_client: AsyncClient, built: dict[str, Any], monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(dataset_api, "_EXPORT_SLOTS", asyncio.Semaphore(1))
        monkeypatch.setattr(dataset_api, "MAX_EXPORT_ROWS", 10)
        url = f"/api/v1/datasets/{built['id']}/export"

        refused = await api_client.get(url)
        monkeypatch.setattr(dataset_api, "MAX_EXPORT_ROWS", 100_000)
        first = await api_client.get(url)
        second = await api_client.get(url)

        assert refused.status_code == 422
        assert (first.status_code, second.status_code) == (200, 200)

    async def test_slot_stays_taken_until_the_download_is_over(
        self, async_db: AsyncSession, built: dict[str, Any], monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """檔案產生之後還留在記憶體裡等人下載；名額要到下載結束才歸還，記憶體用量才有上限。"""
        monkeypatch.setattr(dataset_api, "_EXPORT_SLOTS", asyncio.Semaphore(1))
        version_id = uuid.UUID(built["id"])

        async def export() -> Any:
            return await dataset_api.export_dataset(
                async_db,
                version_id,
                file_format=ExportFormat.CSV,
                filters=SetupFilter(split="test"),
            )

        exported, slot = await export()
        with pytest.raises(AppError) as busy:
            await export()
        slot.release()
        slot.release()  # 重複歸還不會多出名額
        _, second = await export()
        with pytest.raises(AppError):
            await export()
        second.release()

        assert busy.value.code == "EXPORT_BUSY"
        assert exported.content.startswith(b"setup_id")

    async def test_export_over_the_row_limit_is_refused(
        self, api_client: AsyncClient, built: dict[str, Any], monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(dataset_api, "MAX_EXPORT_ROWS", 10)

        response = await api_client.get(f"/api/v1/datasets/{built['id']}/export")

        assert response.status_code == 422
        error = response.json()["error"]
        assert error["code"] == "EXPORT_TOO_LARGE"
        assert "start" in error["message"] and "split" in error["message"]


# ---- 重新執行 ----
class TestRetry:
    async def test_failed_build_can_be_retried(
        self,
        api_client: AsyncClient,
        async_db: AsyncSession,
        seeded: None,
        dispatched_jobs: list[tuple[str, str]],
    ) -> None:
        version = await request_build(api_client)

        def fail(session: Session) -> None:
            with pytest.raises(DatasetBuildError):
                build_dataset(session, uuid.UUID(version["id"]), max_bars=10)

        await async_db.run_sync(fail)
        await async_db.commit()

        response = await api_client.post(f"/api/v1/datasets/{version['id']}/retry", headers=ADMIN)

        assert response.status_code == 202, response.text
        data = response.json()["data"]
        assert (data["status"], data["error_message"]) == ("pending", None)
        assert dispatched_jobs == [
            (BUILD_DATASET_TASK, version["id"]),
            (BUILD_DATASET_TASK, version["id"]),
        ]
        entry = (
            await async_db.scalars(
                select(AuditLog).where(AuditLog.action == dataset_api.RETRY_AUDIT_ACTION)
            )
        ).one()
        assert entry.detail == {"previous_status": "failed"}

    async def test_build_whose_message_was_lost_is_sent_to_the_worker_again(
        self,
        api_client: AsyncClient,
        seeded: None,
        dispatched_jobs: list[tuple[str, str]],
    ) -> None:
        version = await request_build(api_client)

        response = await api_client.post(f"/api/v1/datasets/{version['id']}/retry", headers=ADMIN)

        assert response.status_code == 202, response.text
        assert response.json()["data"]["status"] == "pending"
        assert dispatched_jobs == [(BUILD_DATASET_TASK, version["id"])] * 2

    async def test_build_still_running_is_left_alone(
        self,
        api_client: AsyncClient,
        async_db: AsyncSession,
        seeded: None,
        dispatched_jobs: list[tuple[str, str]],
    ) -> None:
        """有 worker 正在建置：只多送一則訊息（會被略過），狀態不動。"""
        version = await request_build(api_client)
        await async_db.execute(update(DatasetVersion).values(status="running", attempts=1))
        await async_db.commit()

        with held_by_a_worker(version["id"]):
            response = await api_client.post(
                f"/api/v1/datasets/{version['id']}/retry", headers=ADMIN
            )

        assert response.status_code == 202, response.text
        assert response.json()["data"]["status"] == "running"
        assert dispatched_jobs == [(BUILD_DATASET_TASK, version["id"])] * 2
        entry = (
            await async_db.scalars(
                select(AuditLog).where(AuditLog.action == dataset_api.RETRY_AUDIT_ACTION)
            )
        ).one()
        assert entry.detail == {"previous_status": "running"}

    async def test_build_abandoned_by_a_stopped_worker_goes_back_to_pending(
        self,
        api_client: AsyncClient,
        async_db: AsyncSession,
        seeded: None,
        dispatched_jobs: list[tuple[str, str]],
    ) -> None:
        """worker 中斷後還沒重啟：狀態是 running 但沒有人在跑。

        改回 pending，worker 重啟時的檢查就不會把它標成失敗、讓這次重試白按。
        """
        version = await request_build(api_client)
        await async_db.execute(
            update(DatasetVersion).values(status="running", attempts=1, error_message="舊訊息")
        )
        await async_db.commit()

        response = await api_client.post(f"/api/v1/datasets/{version['id']}/retry", headers=ADMIN)

        assert response.status_code == 202, response.text
        data = response.json()["data"]
        assert (data["status"], data["error_message"], data["attempts"]) == ("pending", None, 1)
        assert dispatched_jobs == [(BUILD_DATASET_TASK, version["id"])] * 2
        entry = (
            await async_db.scalars(
                select(AuditLog).where(AuditLog.action == dataset_api.RETRY_AUDIT_ACTION)
            )
        ).one()
        assert entry.detail == {"previous_status": "running", "abandoned": True}

    async def test_checking_for_a_worker_does_not_leave_the_build_locked(
        self,
        api_client: AsyncClient,
        async_db: AsyncSession,
        seeded: None,
    ) -> None:
        version = await request_build(api_client)
        await async_db.execute(update(DatasetVersion).values(status="running"))
        await async_db.commit()

        await api_client.post(f"/api/v1/datasets/{version['id']}/retry", headers=ADMIN)

        # 鎖沒有留在 API 的連線上：另一條連線（worker）拿得到
        with held_by_a_worker(version["id"]):
            pass

    async def test_retrying_twice_runs_the_build_only_once(
        self,
        api_client: AsyncClient,
        async_db: AsyncSession,
        seeded: None,
        dispatched_jobs: list[tuple[str, str]],
    ) -> None:
        """多按幾次 retry 只是多送幾則訊息；每一次明確的重試只會讓建置執行一次。"""
        version = await request_build(api_client)
        version_id = uuid.UUID(version["id"])

        def run_one_message(session: Session) -> None:
            # 這個測試資料超過 max_bars，每次真的執行都會失敗；被略過的訊息不會丟出例外
            with contextlib.suppress(DatasetBuildError):
                build_dataset(session, version_id, max_bars=10)

        await async_db.run_sync(run_one_message)
        await async_db.commit()
        for _ in range(3):
            await api_client.post(f"/api/v1/datasets/{version['id']}/retry", headers=ADMIN)
        for _ in dispatched_jobs[1:]:
            await async_db.run_sync(run_one_message)
            await async_db.commit()

        stored = await async_db.get(DatasetVersion, version_id)
        assert stored is not None
        await async_db.refresh(stored)
        assert len(dispatched_jobs) == 4
        assert (stored.status, stored.attempts) == ("failed", 2)

    async def test_retry_that_cannot_be_dispatched_leaves_the_build_failed(
        self, api_client: AsyncClient, async_db: AsyncSession, seeded: None
    ) -> None:
        def unreachable_queue(task_name: str, job_id: str) -> str:
            raise ConnectionError("連線被拒絕")

        version = await request_build(api_client)
        version_id = uuid.UUID(version["id"])
        await async_db.execute(
            update(DatasetVersion).values(status="failed", error_message="範圍內沒有資料")
        )
        await async_db.commit()

        with pytest.raises(AppError) as caught:
            await dataset_api.retry_build(
                async_db, version_id, actor="admin", request_ip=None, dispatch=unreachable_queue
            )

        assert (caught.value.code, caught.value.status_code) == ("DISPATCH_FAILED", 503)
        stored = await async_db.get(DatasetVersion, version_id)
        assert stored is not None
        await async_db.refresh(stored)
        assert stored.status == "failed"
        assert stored.error_message != "範圍內沒有資料"
        assert stored.finished_at is not None

    async def test_finished_build_cannot_be_retried(
        self, api_client: AsyncClient, built: dict[str, Any]
    ) -> None:
        response = await api_client.post(f"/api/v1/datasets/{built['id']}/retry", headers=ADMIN)

        assert response.status_code == 409
        assert response.json()["error"]["code"] == "DATASET_ALREADY_BUILT"

    async def test_retry_requires_the_admin_key(
        self, api_client: AsyncClient, built: dict[str, Any]
    ) -> None:
        response = await api_client.post(f"/api/v1/datasets/{built['id']}/retry")

        assert response.status_code == 401

    async def test_retry_of_an_unknown_version_is_not_found(self, api_client: AsyncClient) -> None:
        response = await api_client.post(f"/api/v1/datasets/{uuid.uuid4()}/retry", headers=ADMIN)

        assert response.status_code == 404


# ---- /analysis/setups ----
class TestAnalysisSetups:
    async def test_setups_come_from_the_latest_built_dataset(
        self, api_client: AsyncClient, built: dict[str, Any]
    ) -> None:
        response = await api_client.get(
            "/api/v1/analysis/setups", params={"symbol": BTC, "limit": 5000}
        )

        assert response.status_code == 200, response.text
        body = response.json()
        assert len(body["data"]) == built["setup_count"]
        assert body["meta"]["dataset_version_id"] == built["id"]
        assert body["meta"]["dataset"] == "api-set"
        assert body["meta"]["truncated"] is False
        times = [item["detected_at"] for item in body["data"]]
        assert times == sorted(times)

    async def test_setup_follows_the_specified_shape(
        self, api_client: AsyncClient, built: dict[str, Any]
    ) -> None:
        response = await api_client.get(
            "/api/v1/analysis/setups", params={"symbol": BTC, "status": "valid", "limit": 1}
        )

        (setup,) = response.json()["data"]
        assert {
            "setup_id",
            "setup_type",
            "direction",
            "status",
            "entry_zone",
            "stop_loss",
            "take_profit",
            "reference_price",
            "risk_reward",
            "conditions",
        } <= set(setup)
        assert set(setup["entry_zone"]) == {"low", "high"}
        assert setup["label"] is not None
        assert "features" not in setup

    async def test_rejected_setups_explain_which_condition_failed(
        self, api_client: AsyncClient, async_db: AsyncSession, seeded: None
    ) -> None:
        strict = make_definition(
            "sweep_mss_fvg", bias_timeframes=["1H"], required=["htf_bias_aligned"]
        )
        version = await request_build(api_client, definitions=[strict.to_dict()])
        await execute_pending(async_db, version["id"])

        response = await api_client.get(
            "/api/v1/analysis/setups", params={"symbol": BTC, "status": "rejected", "limit": 5000}
        )

        setups = response.json()["data"]
        assert setups
        for item in setups:
            assert item["failed_required"] == ["htf_bias_aligned"]
            assert item["conditions"]["htf_bias_aligned"] is False
            assert item["label"] is None  # 被拒絕的 Setup 沒有特徵與標籤，不會進入訓練樣本
        detail = await api_client.get(f"/api/v1/datasets/{version['id']}")
        counts = detail.json()["data"]
        assert counts["setup_count"] == counts["sample_count"] + len(setups)

    async def test_limit_keeps_the_newest_setups(
        self, api_client: AsyncClient, built: dict[str, Any]
    ) -> None:
        everything = await api_client.get(
            "/api/v1/analysis/setups", params={"symbol": BTC, "limit": 5000}
        )
        limited = await api_client.get(
            "/api/v1/analysis/setups", params={"symbol": BTC, "limit": 3}
        )

        assert limited.json()["meta"]["truncated"] is True
        assert limited.json()["data"] == everything.json()["data"][-3:]

    @pytest.mark.parametrize(
        ("params", "field", "value"),
        [
            ({"timeframe": "15m"}, "timeframe", "15m"),
            ({"definition": "judas_swing_test"}, "definition", "judas_swing_test"),
            ({"direction": "long"}, "direction", "long"),
            ({"status": "valid"}, "status", "valid"),
        ],
    )
    async def test_setups_can_be_filtered(
        self,
        api_client: AsyncClient,
        built: dict[str, Any],
        params: dict[str, str],
        field: str,
        value: str,
    ) -> None:
        response = await api_client.get(
            "/api/v1/analysis/setups", params={"symbol": BTC, "limit": 5000, **params}
        )

        setups = response.json()["data"]
        assert setups
        assert {item[field] for item in setups} == {value}

    async def test_timeframe_without_setups_gives_an_empty_list(
        self, api_client: AsyncClient, built: dict[str, Any]
    ) -> None:
        response = await api_client.get(
            "/api/v1/analysis/setups", params={"symbol": BTC, "timeframe": "4H"}
        )

        assert response.status_code == 200
        assert response.json()["data"] == []

    async def test_specific_dataset_version_can_be_requested(
        self, api_client: AsyncClient, async_db: AsyncSession, built: dict[str, Any]
    ) -> None:
        newer = await request_build(api_client)
        await execute_pending(async_db, newer["id"])

        latest = await api_client.get("/api/v1/analysis/setups", params={"symbol": BTC, "limit": 1})
        chosen = await api_client.get(
            "/api/v1/analysis/setups",
            params={"symbol": BTC, "dataset_version_id": built["id"], "limit": 1},
        )

        assert latest.json()["meta"]["dataset_version_id"] == newer["id"]
        assert chosen.status_code == 200
        assert chosen.json()["meta"]["dataset_version_id"] == built["id"]
        assert chosen.json()["meta"]["dataset_version"] == 1

    @pytest.mark.parametrize(
        "params",
        [
            {"limit": 0},
            {"limit": 100_000},
            {"status": "maybe"},
            {"start": "2026-03-04"},
            {"start": "0001-01-01T00:00:00+14:00"},
            {"end": "9999-12-31T23:59:59-12:00"},
            {"dataset_version_id": "not-a-uuid"},
            {"exchange": "o kx"},
        ],
    )
    async def test_invalid_query_is_rejected(
        self, api_client: AsyncClient, built: dict[str, Any], params: dict[str, Any]
    ) -> None:
        response = await api_client.get("/api/v1/analysis/setups", params={"symbol": BTC, **params})

        assert response.status_code == 422, response.text

    async def test_exchange_code_is_not_case_sensitive(
        self, api_client: AsyncClient, built: dict[str, Any]
    ) -> None:
        params = {"symbol": BTC, "limit": 1}

        latest = await api_client.get(
            "/api/v1/analysis/setups", params={**params, "exchange": "OKX"}
        )
        chosen = await api_client.get(
            "/api/v1/analysis/setups",
            params={**params, "exchange": "Okx", "dataset_version_id": built["id"]},
        )

        assert (latest.status_code, chosen.status_code) == (200, 200), latest.text + chosen.text
        assert latest.json()["meta"]["dataset_version_id"] == built["id"]

    async def test_symbol_without_a_dataset_is_reported_with_a_reason(
        self, api_client: AsyncClient, seeded: None
    ) -> None:
        response = await api_client.get("/api/v1/analysis/setups", params={"symbol": BTC})

        assert response.status_code == 404
        assert response.json()["error"]["details"] == {"reason": "NO_COMPLETED_DATASET"}

    async def test_unknown_symbol_is_not_found(self, api_client: AsyncClient, seeded: None) -> None:
        response = await api_client.get(
            "/api/v1/analysis/setups", params={"symbol": "SOL-USDT-SWAP"}
        )

        assert response.status_code == 404
        assert response.json()["error"]["details"] is None

    async def test_dataset_that_does_not_contain_the_symbol_is_not_found(
        self, api_client: AsyncClient, built: dict[str, Any]
    ) -> None:
        response = await api_client.get(
            "/api/v1/analysis/setups", params={"symbol": ETH, "dataset_version_id": built["id"]}
        )

        assert response.status_code == 404

    async def test_unfinished_dataset_is_not_ready(
        self, api_client: AsyncClient, seeded: None
    ) -> None:
        version = await request_build(api_client)

        response = await api_client.get(
            "/api/v1/analysis/setups", params={"symbol": BTC, "dataset_version_id": version["id"]}
        )

        assert response.status_code == 409
        assert response.json()["error"]["code"] == "DATASET_NOT_READY"


class TestSetupDefinitions:
    async def test_builtin_definitions_are_listed(self, api_client: AsyncClient) -> None:
        response = await api_client.get("/api/v1/analysis/setup-definitions")

        assert response.status_code == 200, response.text
        definitions = response.json()["data"]
        assert [item["name"] for item in definitions] == sorted(
            [
                "sweep_mss_fvg_15m",
                "order_block_retest_1h",
                "breaker_retest_1h",
                "ote_entry_1h",
                "silver_bullet_5m",
                "judas_swing_15m",
                "displacement_bos_4h",
            ]
        )
        first = definitions[0]
        assert {"name", "model", "timeframe", "required", "optional", "exclusions"} <= set(
            first["definition"]
        )
        assert first["timeframe"] == first["definition"]["timeframe"]
        assert first["setup_version"]
