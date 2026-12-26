"""Backtest API 的整合測試（真實測試資料庫；背景工作派送以假的派送器取代）。

`POST /backtests` 只建立並派送回測；測試裡用同一個交易直接執行，等同 worker 做的事。
"""

import contextlib
import uuid
from datetime import timedelta
from typing import Any

import pytest
import pytest_asyncio
from httpx import AsyncClient
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.errors import AppError
from app.core.jobs import JobStatus
from app.models import AuditLog, BacktestJob, ModelRecord
from app.modules.backtesting.config import BACKTEST_VERSION
from app.modules.datasets.recipe import SplitSettings
from app.modules.training.spec_io import spec_from_dict
from app.repositories.market_data import find_symbol
from app.schemas.backtest import BacktestRequest
from app.services import backtest_api
from app.services.backtest_jobs import BASELINE_VARIANT, RUN_BACKTEST_TASK, BacktestJobError
from app.services.backtest_run import run_backtest
from app.services.bootstrap import ensure_reference_data
from app.services.dataset_build import build_dataset, create_dataset_version
from app.services.training_jobs import create_training_job
from app.services.training_run import train_model
from tests.conftest import TEST_ADMIN_KEY
from tests.fixtures.backtest_db import MAX_BARS, give_contract, make_backtest_spec, store_funding
from tests.fixtures.dataset_db import BTC, ETH, RANGE_END, RANGE_START, make_recipe, store_series
from tests.fixtures.job_locks import held_by_a_worker

pytestmark = pytest.mark.integration

ADMIN = {"X-API-Key": TEST_ADMIN_KEY}
BACKTESTS = "/api/v1/backtests"
SPLIT = SplitSettings(train=0.6, validation=0.2, test=0.2, embargo_hours=6.0)


def payload(name: str = "first-run", **changes: Any) -> dict[str, Any]:
    """建立回測的請求內容；`changes` 覆蓋 spec 最上層的欄位。"""
    return {"name": name, "spec": {**make_backtest_spec().to_dict(), **changes}}


async def arrange_market(
    async_db: AsyncSession, settings: Settings, names: tuple[str, ...] = (BTC,)
) -> None:
    def arrange(session: Session) -> None:
        ensure_reference_data(session, settings)
        for seed, name in enumerate(names, start=11):
            symbol = find_symbol(session, settings.default_exchange, name)
            assert symbol is not None
            give_contract(session, symbol)
            store_series(session, symbol.id, seed=seed)
            store_funding(session, symbol.id)

    await async_db.run_sync(arrange)
    await async_db.commit()


async def train_model_on_market(async_db: AsyncSession) -> str:
    """在已經存好的 K 線上建資料集並訓練一個分類模型，回傳模型的 id。"""

    def work(session: Session) -> str:
        version = create_dataset_version(
            session,
            name="api-set",
            description=None,
            recipe=make_recipe((BTC, ETH), split=SPLIT),
            requested_by="tester",
        )
        session.commit()
        built = build_dataset(session, version.id, max_bars=MAX_BARS)
        job = create_training_job(
            session,
            name="api-model",
            version=built,
            spec=spec_from_dict({"task": "classification", "algorithm": "logistic_regression"}),
            requested_by="tester",
        )
        session.commit()
        train_model(session, job.id, max_samples=100_000)
        model = session.scalar(select(ModelRecord).where(ModelRecord.training_job_id == job.id))
        assert model is not None
        return str(model.id)

    model_id = await async_db.run_sync(work)
    await async_db.commit()
    return model_id


async def request_backtest(api_client: AsyncClient, **options: Any) -> dict[str, Any]:
    response = await api_client.post(BACKTESTS, json=payload(**options), headers=ADMIN)
    assert response.status_code == 202, response.text
    return response.json()["data"]


async def execute_pending(async_db: AsyncSession, job_id: str, **options: Any) -> None:
    """做 worker 會做的事：執行已建立的回測（可預期的失敗留在工作紀錄上）。"""

    def work(session: Session) -> None:
        with contextlib.suppress(BacktestJobError):
            run_backtest(session, uuid.UUID(job_id), **{"max_bars": MAX_BARS, **options})

    await async_db.run_sync(work)
    await async_db.commit()


async def get_backtest(api_client: AsyncClient, job_id: str) -> dict[str, Any]:
    response = await api_client.get(f"{BACKTESTS}/{job_id}")
    assert response.status_code == 200, response.text
    return response.json()["data"]


async def audit_entries(async_db: AsyncSession, action: str) -> list[AuditLog]:
    rows = await async_db.scalars(
        select(AuditLog).where(AuditLog.action == action).order_by(AuditLog.id)
    )
    return list(rows)


@pytest_asyncio.fixture
async def market(async_db: AsyncSession, settings: Settings) -> None:
    """BTC：合約規格、K 線與資金費率。"""
    await arrange_market(async_db, settings)


@pytest_asyncio.fixture
async def finished(api_client: AsyncClient, async_db: AsyncSession, market: None) -> dict[str, Any]:
    """一個已經跑完的回測（詳細內容）。"""
    job = await request_backtest(api_client)
    await execute_pending(async_db, job["id"])
    detail = await get_backtest(api_client, job["id"])
    assert detail["status"] == JobStatus.SUCCEEDED.value, detail["error_message"]
    return detail


# ---- 建立 ----
class TestCreate:
    async def test_backtest_is_created_and_handed_to_the_worker(
        self, api_client: AsyncClient, market: None, dispatched_jobs: list[tuple[str, str]]
    ) -> None:
        response = await api_client.post(BACKTESTS, json=payload(), headers=ADMIN)

        assert response.status_code == 202
        job = response.json()["data"]
        assert job["status"] == JobStatus.PENDING.value
        assert job["stage"] is None
        assert job["results"] == []
        assert (job["name"], job["exchange"], job["symbols"]) == ("first-run", "okx", [BTC])
        assert job["backtest_version"] == BACKTEST_VERSION
        assert job["requested_by"] == "admin"
        assert dispatched_jobs == [(RUN_BACKTEST_TASK, job["id"])]

    async def test_stored_settings_are_complete_with_the_defaults_filled_in(
        self, api_client: AsyncClient, market: None
    ) -> None:
        minimal = {
            "exchange": "okx",
            "symbols": [BTC],
            "start": RANGE_START.isoformat(),
            "end": RANGE_END.isoformat(),
            "definitions": ["sweep_mss_fvg_15m"],
        }
        response = await api_client.post(
            BACKTESTS, json={"name": "minimal", "spec": minimal}, headers=ADMIN
        )

        assert response.status_code == 202, response.text
        spec = (await get_backtest(api_client, response.json()["data"]["id"]))["spec"]
        assert spec["execution"]["taker_fee_pct"] > 0
        assert spec["execution"]["slippage_pct"] > 0
        assert spec["account"]["initial_equity"] == 10_000
        assert spec["risk"]["max_leverage"] > 0
        assert spec["versions"]["backtest"] == BACKTEST_VERSION
        assert spec["ai_filters"] == []
        assert spec["definitions"][0]["name"] == "sweep_mss_fvg_15m"

    async def test_creating_a_backtest_requires_the_admin_key(
        self, api_client: AsyncClient, async_db: AsyncSession, market: None
    ) -> None:
        response = await api_client.post(BACKTESTS, json=payload())

        assert response.status_code == 401
        assert (await async_db.scalars(select(BacktestJob))).all() == []

    async def test_new_backtest_is_refused_while_too_many_are_still_waiting(
        self, api_client: AsyncClient, async_db: AsyncSession, market: None, settings: Settings
    ) -> None:
        limit = settings.backtest_max_active_jobs
        for index in range(limit):
            await request_backtest(api_client, name=f"queued-{index}")

        response = await api_client.post(BACKTESTS, json=payload("one-too-many"), headers=ADMIN)

        assert response.status_code == 429
        assert response.json()["error"]["code"] == "TOO_MANY_ACTIVE_BACKTESTS"
        assert str(limit) in response.json()["error"]["message"]
        assert len((await async_db.scalars(select(BacktestJob))).all()) == limit
        # 被拒絕的請求沒有建立工作，也就沒有「已建立」的稽核紀錄
        assert len(await audit_entries(async_db, backtest_api.REQUEST_AUDIT_ACTION)) == limit

    async def test_finished_backtests_do_not_count_toward_the_limit(
        self, api_client: AsyncClient, async_db: AsyncSession, market: None, settings: Settings
    ) -> None:
        jobs = [
            await request_backtest(api_client, name=f"queued-{index}")
            for index in range(settings.backtest_max_active_jobs)
        ]
        await execute_pending(async_db, jobs[0]["id"])

        response = await api_client.post(BACKTESTS, json=payload("next"), headers=ADMIN)

        assert response.status_code == 202, response.text

    async def test_request_is_recorded_in_the_audit_log(
        self, api_client: AsyncClient, async_db: AsyncSession, market: None
    ) -> None:
        job = await request_backtest(api_client)

        (entry,) = await audit_entries(async_db, backtest_api.REQUEST_AUDIT_ACTION)
        assert entry.actor == "admin"
        assert (entry.target_type, entry.target_id) == ("backtest_job", job["id"])
        assert entry.detail["symbols"] == [BTC]
        assert entry.detail["start"] == RANGE_START.isoformat()
        assert entry.detail["ai_models"] == []
        assert entry.detail["spec_fingerprint"] == job["spec_fingerprint"]
        assert len(entry.detail["definitions"]) == 6

    @pytest.mark.parametrize(
        "change",
        [
            {"name": None},
            {"name": "has space"},
            {"name": "x" * 65},
            {"spec": "everything"},
            {"unexpected": 1},
        ],
    )
    async def test_malformed_request_is_rejected(
        self, api_client: AsyncClient, async_db: AsyncSession, market: None, change: dict[str, Any]
    ) -> None:
        response = await api_client.post(BACKTESTS, json={**payload(), **change}, headers=ADMIN)

        assert response.status_code == 422
        assert (await async_db.scalars(select(BacktestJob))).all() == []

    @pytest.mark.parametrize(
        ("change", "message"),
        [
            ({"surprise": 1}, "未知的欄位：surprise"),
            ({"symbols": []}, "symbols 必須是清單"),
            ({"definitions": ["no_such_setup"]}, "沒有名為 no_such_setup 的內建 Setup 定義"),
            ({"end": RANGE_START.isoformat()}, "end"),
            ({"execution": {"timeframe": "1H"}}, "execution.timeframe（1H）不可以大於"),
            ({"execution": {"fill_rule": "magic"}}, "fill_rule"),
            ({"account": {"leverage": 500}}, "leverage"),
            ({"ai_filters": [{"model_id": "not-a-uuid", "threshold": 0.5}]}, "model_id"),
        ],
    )
    async def test_invalid_settings_are_explained(
        self, api_client: AsyncClient, market: None, change: dict[str, Any], message: str
    ) -> None:
        response = await api_client.post(BACKTESTS, json=payload(**change), headers=ADMIN)

        assert response.status_code == 422
        error = response.json()["error"]
        assert error["code"] == "VALIDATION_ERROR"
        assert message in error["message"]

    @pytest.mark.parametrize(
        ("execution", "message"),
        [
            ({"taker_fee_pct": 0}, "回測必須包含手續費"),
            ({"slippage_pct": 0, "spread_pct": 0}, "回測必須包含滑價"),
        ],
    )
    async def test_backtest_without_trading_costs_is_refused(
        self,
        api_client: AsyncClient,
        async_db: AsyncSession,
        market: None,
        execution: dict[str, Any],
        message: str,
        dispatched_jobs: list[tuple[str, str]],
    ) -> None:
        response = await api_client.post(
            BACKTESTS, json=payload(execution={"timeframe": "5m", **execution}), headers=ADMIN
        )

        assert response.status_code == 422
        assert message in response.json()["error"]["message"]
        assert (await async_db.scalars(select(BacktestJob))).all() == []
        assert dispatched_jobs == []
        assert await audit_entries(async_db, backtest_api.REQUEST_AUDIT_ACTION) == []

    async def test_unknown_symbol_is_refused(self, api_client: AsyncClient, market: None) -> None:
        response = await api_client.post(
            BACKTESTS, json=payload(symbols=["DOGE-USDT-SWAP"]), headers=ADMIN
        )

        assert response.status_code == 422
        error = response.json()["error"]
        assert error["code"] == "SYMBOL_NOT_FOUND"
        assert "DOGE-USDT-SWAP" in error["message"]

    async def test_unknown_model_is_refused(self, api_client: AsyncClient, market: None) -> None:
        missing = str(uuid.uuid4())
        response = await api_client.post(
            BACKTESTS,
            json=payload(ai_filters=[{"model_id": missing, "threshold": 0.5}]),
            headers=ADMIN,
        )

        assert response.status_code == 422
        error = response.json()["error"]
        assert error["code"] == "MODEL_NOT_FOUND"
        assert missing in error["message"]

    async def test_queue_failure_is_reported_and_the_backtest_is_marked_failed(
        self, async_db: AsyncSession, market: None
    ) -> None:
        def broken(task_name: str, job_id: str) -> str:
            raise ConnectionError("redis://user:secret@queue:6379")

        with pytest.raises(AppError) as caught:
            await backtest_api.request_backtest(
                async_db,
                BacktestRequest(**payload()),
                actor="admin",
                request_ip=None,
                dispatch=broken,
                max_active_jobs=1,
            )

        assert caught.value.status_code == 503
        assert "secret" not in str(caught.value.message)
        job = (await async_db.scalars(select(BacktestJob))).one()
        assert job.status == JobStatus.FAILED.value
        assert job.finished_at is not None


class TestCreateWithModel:
    @pytest_asyncio.fixture
    async def model_id(self, async_db: AsyncSession, settings: Settings) -> str:
        await arrange_market(async_db, settings, (BTC, ETH))
        return await train_model_on_market(async_db)

    def with_model(self, model_id: str, threshold: float = 0.2, **changes: Any) -> dict[str, Any]:
        spec = make_backtest_spec((BTC, ETH)).to_dict()
        filters = [{"model_id": model_id, "threshold": threshold}]
        return {"name": "with-model", "spec": {**spec, "ai_filters": filters, **changes}}

    async def test_backtest_with_a_model_reports_the_comparison_with_the_baseline(
        self, api_client: AsyncClient, async_db: AsyncSession, model_id: str
    ) -> None:
        response = await api_client.post(BACKTESTS, json=self.with_model(model_id), headers=ADMIN)
        assert response.status_code == 202, response.text
        job_id = response.json()["data"]["id"]
        await execute_pending(async_db, job_id)

        detail = await get_backtest(api_client, job_id)

        assert detail["status"] == JobStatus.SUCCEEDED.value, detail["error_message"]
        baseline, filtered = detail["results"]
        assert (baseline["variant"], baseline["is_baseline"], baseline["comparison"]) == (
            BASELINE_VARIANT,
            True,
            None,
        )
        assert (filtered["variant"], filtered["model_id"], filtered["threshold"]) == (
            f"ai:{model_id}",
            model_id,
            0.2,
        )
        assert baseline["costs_included"] is True and filtered["costs_included"] is True
        comparison = filtered["comparison"]
        assert set(comparison) >= {"all", "out_of_sample", "evidence", "out_of_sample_from"}
        assert filtered["verdict"] == comparison["verdict"]
        assert filtered["verdict"] in {"improved", "worse", "inconclusive", "insufficient_data"}
        assert filtered["out_of_sample_from"] is not None
        assert 0 <= filtered["in_sample_trades"] <= filtered["trade_count"]
        assert (baseline["verdict"], baseline["in_sample_trades"]) == (None, None)
        assert baseline["out_of_sample_from"] is None
        listed = (await api_client.get(BACKTESTS)).json()["data"][0]["results"]
        assert [item["verdict"] for item in listed] == [None, filtered["verdict"]]
        assert listed[1]["in_sample_trades"] == filtered["in_sample_trades"]
        # 清單的摘要沒有完整的績效報告，但「樣本太少」要看得到，而且與報告裡的判定一致
        for summary, detail in zip(listed, (baseline, filtered), strict=True):
            expected = detail["metrics"]["is_small_sample"]
            assert expected is (detail["trade_count"] < 30)
            assert (summary["is_small_sample"], detail["is_small_sample"]) == (expected, expected)
        trades = await api_client.get(
            f"{BACKTESTS}/{job_id}/trades", params={"variant": filtered["variant"]}
        )
        assert trades.status_code == 200
        assert trades.json()["meta"]["total"] == filtered["trade_count"]
        assert all(
            score >= 0.2 for trade in trades.json()["data"] for score in trade["scores"].values()
        )
        (entry,) = await audit_entries(async_db, backtest_api.REQUEST_AUDIT_ACTION)
        assert entry.detail["ai_models"] == [model_id]

    async def test_model_that_does_not_fit_the_settings_is_refused_at_once(
        self,
        api_client: AsyncClient,
        async_db: AsyncSession,
        model_id: str,
        dispatched_jobs: list[tuple[str, str]],
    ) -> None:
        other = {"definitions": ["sweep_mss_fvg_15m"]}
        response = await api_client.post(
            BACKTESTS, json=self.with_model(model_id, **other), headers=ADMIN
        )

        assert response.status_code == 422
        error = response.json()["error"]
        assert error["code"] == "MODEL_NOT_USABLE"
        assert "沒有用這些 Setup 定義訓練過：sweep_mss_fvg_15m" in error["message"]
        assert (await async_db.scalars(select(BacktestJob))).all() == []
        assert dispatched_jobs == []

    async def test_probability_threshold_out_of_range_is_refused_at_once(
        self, api_client: AsyncClient, model_id: str
    ) -> None:
        response = await api_client.post(
            BACKTESTS, json=self.with_model(model_id, threshold=1.5), headers=ADMIN
        )

        assert response.status_code == 422
        assert response.json()["error"]["code"] == "MODEL_NOT_USABLE"
        assert "必須介於 0 與 1" in response.json()["error"]["message"]


# ---- 查詢 ----
class TestJobs:
    async def test_list_shows_the_newest_first_with_each_strategy_summarised(
        self, api_client: AsyncClient, async_db: AsyncSession, finished: dict[str, Any]
    ) -> None:
        later = await request_backtest(api_client, name="second-run")
        await async_db.execute(
            update(BacktestJob)
            .where(BacktestJob.id == uuid.UUID(later["id"]))
            .values(created_at=BacktestJob.created_at + timedelta(minutes=1))
        )
        await async_db.commit()

        response = await api_client.get(BACKTESTS)

        assert response.status_code == 200
        newest, oldest = response.json()["data"]
        assert (newest["name"], newest["status"], newest["results"]) == (
            "second-run",
            "pending",
            [],
        )
        assert oldest["id"] == finished["id"]
        (summary,) = oldest["results"]
        assert summary["variant"] == BASELINE_VARIANT
        assert summary["costs_included"] is True
        assert summary["trade_count"] == finished["results"][0]["trade_count"] > 0
        assert summary["checksum"] == finished["results"][0]["checksum"]
        assert "metrics" not in summary and "spec" not in oldest

    async def test_list_can_be_filtered_by_status(
        self, api_client: AsyncClient, finished: dict[str, Any]
    ) -> None:
        await request_backtest(api_client, name="waiting")

        response = await api_client.get(BACKTESTS, params={"status": "succeeded", "limit": 5})

        assert [job["id"] for job in response.json()["data"]] == [finished["id"]]

    @pytest.mark.parametrize("params", [{"status": "done"}, {"limit": 0}, {"limit": 1000}])
    async def test_invalid_query_is_rejected(
        self, api_client: AsyncClient, params: dict[str, Any]
    ) -> None:
        response = await api_client.get(BACKTESTS, params=params)

        assert response.status_code == 422

    async def test_detail_carries_the_full_report_and_the_data_that_was_used(
        self, finished: dict[str, Any]
    ) -> None:
        assert finished["stage"] is None
        assert finished["warnings"] == []
        assert len(finished["source_data_version"]) == 64
        assert finished["source_data"]["symbols"][BTC]["contract"]["contract_size"] == 0.01
        assert finished["spec"]["execution"]["timeframe"] == "5m"
        (result,) = finished["results"]
        metrics = result["metrics"]
        assert metrics["costs_included"] is True
        for name in (
            "total_return_pct",
            "net_profit",
            "win_rate",
            "profit_factor",
            "expectancy",
            "average_r",
            "max_drawdown_pct",
            "sharpe",
            "sortino",
            "calmar",
            "trades",
            "long",
            "short",
            "average_holding_seconds",
            "monthly_returns",
            "max_consecutive_wins",
            "max_consecutive_losses",
            "costs",
        ):
            assert name in metrics
        assert metrics["costs"]["fees"] > 0
        # 回測只有九天：年化的比率不計算，並且說明原因
        assert metrics["sharpe"] == {"value": None, "reason": "回測不到 30 天，年化的比率沒有意義"}
        assert result["sharpe"] is None
        assert any("不到 30 筆" in warning for warning in metrics["warnings"])

    async def test_failed_backtest_shows_where_it_stopped_and_why(
        self, api_client: AsyncClient, async_db: AsyncSession, settings: Settings
    ) -> None:
        await async_db.run_sync(lambda session: ensure_reference_data(session, settings))
        await async_db.commit()
        job = await request_backtest(api_client)
        await execute_pending(async_db, job["id"])

        detail = await get_backtest(api_client, job["id"])

        assert detail["status"] == JobStatus.FAILED.value
        assert detail["stage"] == "loading"
        assert "尚未同步合約規格" in detail["error_message"]
        assert detail["results"] == []
        assert detail["source_data"] is None

    async def test_unknown_backtest_is_not_found(self, api_client: AsyncClient) -> None:
        response = await api_client.get(f"{BACKTESTS}/{uuid.uuid4()}")

        assert response.status_code == 404

    async def test_malformed_id_is_rejected(self, api_client: AsyncClient) -> None:
        response = await api_client.get(f"{BACKTESTS}/not-a-uuid")

        assert response.status_code == 422


class TestTrades:
    async def test_trades_are_listed_in_the_order_they_closed(
        self, api_client: AsyncClient, finished: dict[str, Any]
    ) -> None:
        response = await api_client.get(f"{BACKTESTS}/{finished['id']}/trades")

        assert response.status_code == 200
        body = response.json()
        total = finished["results"][0]["trade_count"]
        assert body["meta"] == {"total": total, "limit": 100, "offset": 0}
        trades = body["data"]
        assert [trade["sequence"] for trade in trades] == list(range(1, total + 1))
        assert [trade["exit_time"] for trade in trades] == sorted(t["exit_time"] for t in trades)
        first = trades[0]
        assert first["net_pnl"] == pytest.approx(
            first["gross_pnl"] - first["fees"] - first["slippage_cost"] - first["funding"]
        )
        assert "setup" not in first and "fills" not in first

    async def test_trades_can_be_paged(
        self, api_client: AsyncClient, finished: dict[str, Any]
    ) -> None:
        response = await api_client.get(
            f"{BACKTESTS}/{finished['id']}/trades", params={"limit": 2, "offset": 3}
        )

        body = response.json()
        assert [trade["sequence"] for trade in body["data"]] == [4, 5]
        assert body["meta"]["total"] == finished["results"][0]["trade_count"]

    async def test_trades_can_be_filtered(
        self, api_client: AsyncClient, finished: dict[str, Any]
    ) -> None:
        url = f"{BACKTESTS}/{finished['id']}/trades"
        everything = (await api_client.get(url)).json()["data"]
        direction = everything[0]["direction"]
        reason = everything[0]["exit_reason"]

        async def listed(**params: Any) -> list[dict[str, Any]]:
            response = await api_client.get(url, params=params)
            assert response.status_code == 200, response.text
            return response.json()["data"]

        assert await listed(direction=direction) == [
            t for t in everything if t["direction"] == direction
        ]
        assert await listed(exit_reason=reason) == [
            t for t in everything if t["exit_reason"] == reason
        ]
        assert await listed(outcome="win") == [t for t in everything if t["net_pnl"] > 0]
        assert await listed(outcome="loss") == [t for t in everything if t["net_pnl"] <= 0]
        assert await listed(symbol=BTC) == everything
        assert await listed(symbol=ETH) == []
        assert await listed(definition=everything[0]["definition"], outcome="loss") == [
            t
            for t in everything
            if t["definition"] == everything[0]["definition"] and t["net_pnl"] <= 0
        ]

    @pytest.mark.parametrize(
        "params",
        [
            {"limit": 0},
            {"limit": 501},
            {"offset": -1},
            {"direction": "sideways"},
            {"outcome": "draw"},
            {"variant": "ai:\x00"},
            {"definition": "a b"},
        ],
    )
    async def test_invalid_trade_query_is_rejected(
        self, api_client: AsyncClient, finished: dict[str, Any], params: dict[str, Any]
    ) -> None:
        response = await api_client.get(f"{BACKTESTS}/{finished['id']}/trades", params=params)

        assert response.status_code == 422

    async def test_single_trade_shows_its_fills_and_why_it_was_taken(
        self, api_client: AsyncClient, finished: dict[str, Any]
    ) -> None:
        response = await api_client.get(f"{BACKTESTS}/{finished['id']}/trades/1")

        assert response.status_code == 200
        trade = response.json()["data"]
        assert trade["sequence"] == 1
        assert trade["setup"]["setup_id"] == trade["setup_id"]
        assert trade["setup"]["conditions"]
        assert "invalidated_at" not in trade["setup"]
        entry, *exits = trade["fills"]
        assert entry["kind"] == "entry"
        assert entry["price"] == trade["entry_price"]
        assert exits[-1]["kind"] == trade["exit_reason"]
        assert sum(fill["fee"] for fill in trade["fills"]) == pytest.approx(trade["fees"])

    async def test_unknown_trade_is_not_found(
        self, api_client: AsyncClient, finished: dict[str, Any]
    ) -> None:
        response = await api_client.get(f"{BACKTESTS}/{finished['id']}/trades/9999")

        assert response.status_code == 404

    async def test_unknown_strategy_is_not_found(
        self, api_client: AsyncClient, finished: dict[str, Any]
    ) -> None:
        response = await api_client.get(
            f"{BACKTESTS}/{finished['id']}/trades", params={"variant": f"ai:{uuid.uuid4()}"}
        )

        assert response.status_code == 404
        assert "沒有名為" in response.json()["error"]["message"]

    @pytest.mark.parametrize("path", ["trades", "trades/1", "equity", "metrics"])
    async def test_results_of_a_backtest_that_has_not_finished_are_not_ready(
        self, api_client: AsyncClient, market: None, path: str
    ) -> None:
        job = await request_backtest(api_client)

        response = await api_client.get(f"{BACKTESTS}/{job['id']}/{path}")

        assert response.status_code == 409
        assert response.json()["error"]["code"] == "BACKTEST_NOT_READY"

    @pytest.mark.parametrize("path", ["trades", "trades/1", "equity", "metrics"])
    async def test_results_of_an_unknown_backtest_are_not_found(
        self, api_client: AsyncClient, path: str
    ) -> None:
        response = await api_client.get(f"{BACKTESTS}/{uuid.uuid4()}/{path}")

        assert response.status_code == 404


class TestCurvesAndGroups:
    async def test_equity_curve_starts_at_the_initial_equity(
        self, api_client: AsyncClient, finished: dict[str, Any]
    ) -> None:
        response = await api_client.get(f"{BACKTESTS}/{finished['id']}/equity")

        assert response.status_code == 200
        points = response.json()["data"]
        metrics = finished["results"][0]["metrics"]
        assert points[0]["equity"] == metrics["initial_equity"]
        assert points[0]["drawdown_pct"] == 0
        assert points[-1]["balance"] == pytest.approx(metrics["final_equity"])
        assert [point["time"] for point in points] == sorted(point["time"] for point in points)
        assert max(point["drawdown_pct"] for point in points) == pytest.approx(
            metrics["max_drawdown_pct"]
        )
        assert 2 <= len(points) <= 2001

    async def test_group_metrics_can_be_read_whole_or_one_dimension_at_a_time(
        self, api_client: AsyncClient, finished: dict[str, Any]
    ) -> None:
        url = f"{BACKTESTS}/{finished['id']}/metrics"

        everything = (await api_client.get(url)).json()["data"]
        by_direction = (await api_client.get(url, params={"dimension": "direction"})).json()["data"]

        total = finished["results"][0]["trade_count"]
        assert {row["dimension"] for row in everything} == set(backtest_api.DIMENSIONS)
        assert by_direction == [row for row in everything if row["dimension"] == "direction"]
        assert sum(row["trades"] for row in by_direction) == total
        (overall,) = [row for row in everything if row["dimension"] == "overall"]
        assert (overall["key"], overall["trades"], overall["is_small_sample"]) == (
            "all",
            total,
            True,
        )
        assert overall["win_rate_low"] <= overall["win_rate"] <= overall["win_rate_high"]

    async def test_unknown_dimension_gives_an_empty_list(
        self, api_client: AsyncClient, finished: dict[str, Any]
    ) -> None:
        response = await api_client.get(
            f"{BACKTESTS}/{finished['id']}/metrics", params={"dimension": "weather"}
        )

        assert response.status_code == 200
        assert response.json()["data"] == []


# ---- 重試 ----
class TestRetry:
    async def failed_job(self, api_client: AsyncClient, async_db: AsyncSession) -> dict[str, Any]:
        job = await request_backtest(api_client)
        await execute_pending(async_db, job["id"], time_limit_seconds=0)
        return job

    async def test_failed_backtest_goes_back_to_the_queue(
        self,
        api_client: AsyncClient,
        async_db: AsyncSession,
        market: None,
        dispatched_jobs: list[tuple[str, str]],
    ) -> None:
        job = await self.failed_job(api_client, async_db)
        assert (await get_backtest(api_client, job["id"]))["status"] == JobStatus.FAILED.value

        response = await api_client.post(f"{BACKTESTS}/{job['id']}/retry", headers=ADMIN)

        assert response.status_code == 202
        retried = response.json()["data"]
        assert retried["status"] == JobStatus.PENDING.value
        assert retried["error_message"] is None
        assert retried["stage"] is None
        assert dispatched_jobs[-1] == (RUN_BACKTEST_TASK, job["id"])

    async def test_failed_backtest_cannot_rejoin_a_queue_that_is_full(
        self, api_client: AsyncClient, async_db: AsyncSession, market: None, settings: Settings
    ) -> None:
        job = await self.failed_job(api_client, async_db)
        for index in range(settings.backtest_max_active_jobs):
            await request_backtest(api_client, name=f"queued-{index}")

        response = await api_client.post(f"{BACKTESTS}/{job['id']}/retry", headers=ADMIN)

        assert response.status_code == 429
        assert response.json()["error"]["code"] == "TOO_MANY_ACTIVE_BACKTESTS"
        assert (await get_backtest(api_client, job["id"]))["status"] == JobStatus.FAILED.value
        assert await audit_entries(async_db, backtest_api.RETRY_AUDIT_ACTION) == []

    async def test_waiting_backtest_can_be_sent_again_even_when_the_queue_is_full(
        self,
        api_client: AsyncClient,
        market: None,
        settings: Settings,
        dispatched_jobs: list[tuple[str, str]],
    ) -> None:
        # 重新派送不會讓等待中的工作變多：這是用來救回卡住的工作的，不能被上限擋住
        jobs = [
            await request_backtest(api_client, name=f"queued-{index}")
            for index in range(settings.backtest_max_active_jobs)
        ]

        response = await api_client.post(f"{BACKTESTS}/{jobs[0]['id']}/retry", headers=ADMIN)

        assert response.status_code == 202, response.text
        assert dispatched_jobs[-1] == (RUN_BACKTEST_TASK, jobs[0]["id"])

    async def test_retried_backtest_can_finish(
        self, api_client: AsyncClient, async_db: AsyncSession, market: None
    ) -> None:
        job = await self.failed_job(api_client, async_db)
        await api_client.post(f"{BACKTESTS}/{job['id']}/retry", headers=ADMIN)

        await execute_pending(async_db, job["id"])

        detail = await get_backtest(api_client, job["id"])
        assert detail["status"] == JobStatus.SUCCEEDED.value
        assert detail["attempts"] == 2
        assert len(detail["results"]) == 1

    async def test_retry_is_recorded_in_the_audit_log(
        self, api_client: AsyncClient, async_db: AsyncSession, market: None
    ) -> None:
        job = await self.failed_job(api_client, async_db)

        await api_client.post(f"{BACKTESTS}/{job['id']}/retry", headers=ADMIN)

        (entry,) = await audit_entries(async_db, backtest_api.RETRY_AUDIT_ACTION)
        assert (entry.actor, entry.target_id) == ("admin", job["id"])
        assert entry.detail == {"previous_status": "failed"}

    async def test_finished_backtest_cannot_be_retried(
        self, api_client: AsyncClient, finished: dict[str, Any]
    ) -> None:
        response = await api_client.post(f"{BACKTESTS}/{finished['id']}/retry", headers=ADMIN)

        assert response.status_code == 409
        assert response.json()["error"]["code"] == "BACKTEST_ALREADY_SUCCEEDED"

    async def test_retry_requires_the_admin_key(
        self, api_client: AsyncClient, async_db: AsyncSession, market: None
    ) -> None:
        job = await self.failed_job(api_client, async_db)

        response = await api_client.post(f"{BACKTESTS}/{job['id']}/retry")

        assert response.status_code == 401
        assert (await get_backtest(api_client, job["id"]))["status"] == JobStatus.FAILED.value

    async def test_unknown_backtest_cannot_be_retried(self, api_client: AsyncClient) -> None:
        response = await api_client.post(f"{BACKTESTS}/{uuid.uuid4()}/retry", headers=ADMIN)

        assert response.status_code == 404

    async def running_job(self, api_client: AsyncClient, async_db: AsyncSession) -> dict[str, Any]:
        job = await request_backtest(api_client)
        await async_db.execute(
            update(BacktestJob)
            .where(BacktestJob.id == uuid.UUID(job["id"]))
            .values(status=JobStatus.RUNNING.value, stage="simulating")
        )
        await async_db.commit()
        return job

    async def test_backtest_abandoned_by_a_stopped_worker_is_reopened(
        self, api_client: AsyncClient, async_db: AsyncSession, market: None
    ) -> None:
        job = await self.running_job(api_client, async_db)

        response = await api_client.post(f"{BACKTESTS}/{job['id']}/retry", headers=ADMIN)

        assert response.status_code == 202
        assert response.json()["data"]["status"] == JobStatus.PENDING.value
        (entry,) = await audit_entries(async_db, backtest_api.RETRY_AUDIT_ACTION)
        assert entry.detail == {"previous_status": "running", "abandoned": True}

    async def test_backtest_that_is_really_running_is_left_running(
        self, api_client: AsyncClient, async_db: AsyncSession, market: None
    ) -> None:
        job = await self.running_job(api_client, async_db)

        with held_by_a_worker(job["id"]):
            response = await api_client.post(f"{BACKTESTS}/{job['id']}/retry", headers=ADMIN)

        assert response.status_code == 202
        data = response.json()["data"]
        assert data["status"] == JobStatus.RUNNING.value
        assert data["stage"] == "simulating"


# ---- 可以選的設定 ----
class TestOptions:
    async def test_options_list_what_can_be_chosen_and_the_defaults(
        self, api_client: AsyncClient
    ) -> None:
        response = await api_client.get(f"{BACKTESTS}/options")

        assert response.status_code == 200
        options = response.json()["data"]
        assert options["backtest_version"] == BACKTEST_VERSION
        assert set(options["versions"]) == {"rule", "setup", "feature", "backtest"}
        names = [definition["name"] for definition in options["definitions"]]
        assert names == sorted(names) and "sweep_mss_fvg_15m" in names
        sweep = next(d for d in options["definitions"] if d["name"] == "sweep_mss_fvg_15m")
        assert (sweep["model"], sweep["timeframe"]) == ("sweep_mss_fvg", "15m")
        assert sweep["bias_timeframes"] == ["4H", "1H"]
        assert options["entry_orders"] == ["limit", "market", "stop"]
        assert options["fill_rules"] == ["touch", "through"]
        assert "5m" in options["execution_timeframes"]
        assert set(options["defaults"]) == {
            "execution",
            "management",
            "account",
            "risk",
            "decision",
        }
        # 預設值本身就包含交易成本
        assert options["defaults"]["execution"]["taker_fee_pct"] > 0
        assert options["defaults"]["execution"]["slippage_pct"] > 0
        assert options["limits"]["max_ai_filters"] == 4
        assert options["dimensions"] == list(backtest_api.DIMENSIONS)

    async def test_defaults_offered_by_the_api_are_accepted_as_a_request(
        self, api_client: AsyncClient, market: None
    ) -> None:
        options = (await api_client.get(f"{BACKTESTS}/options")).json()["data"]
        spec = {
            "exchange": "okx",
            "symbols": [BTC],
            "start": RANGE_START.isoformat(),
            "end": RANGE_END.isoformat(),
            "definitions": [options["definitions"][0]["name"]],
            **options["defaults"],
        }

        response = await api_client.post(
            BACKTESTS, json={"name": "from-defaults", "spec": spec}, headers=ADMIN
        )

        assert response.status_code == 202, response.text
