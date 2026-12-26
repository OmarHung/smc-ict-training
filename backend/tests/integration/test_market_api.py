"""Market Data API 整合測試（真實測試資料庫；背景工作派送以假的派送器取代）。"""

import uuid
from datetime import timedelta

import pytest
import pytest_asyncio
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.errors import AppError
from app.core.timeframes import Timeframe
from app.models import AuditLog, DataSyncJob
from app.repositories.market_data import find_symbol, upsert_candles
from app.schemas.market import SyncRequest
from app.services import market_api
from app.services.bootstrap import ensure_reference_data
from app.services.market_sync import (
    SyncDataType,
    SyncMode,
    create_sync_job,
    run_sync_job,
)
from tests.conftest import TEST_ADMIN_KEY
from tests.fixtures.market import T0, FakeProvider, make_candle

pytestmark = pytest.mark.integration

SYMBOL = "BTC-USDT-SWAP"
ADMIN = {"X-API-Key": TEST_ADMIN_KEY}
NOW = T0 + timedelta(hours=48)


@pytest_asyncio.fixture
async def seeded(async_db: AsyncSession, settings: Settings) -> int:
    """建立預設標的，並寫入 10 根已收盤 + 1 根未收盤的 1H K 線。回傳 symbol id。"""

    def arrange(session: Session) -> int:
        ensure_reference_data(session, settings)
        symbol = find_symbol(session, settings.default_exchange, SYMBOL)
        assert symbol is not None
        candles = [make_candle(i) for i in range(10)] + [make_candle(10, is_closed=False)]
        upsert_candles(session, symbol.id, Timeframe.H1, candles, source="test")
        return symbol.id

    symbol_id = await async_db.run_sync(arrange)
    await async_db.commit()
    return symbol_id


# ---- symbols / candles ----
async def test_symbols_endpoint_lists_configured_symbols(
    api_client: AsyncClient, seeded: int
) -> None:
    response = await api_client.get("/api/v1/market/symbols")

    body = response.json()
    assert response.status_code == 200
    assert {s["symbol"] for s in body["data"]} == {"BTC-USDT-SWAP", "ETH-USDT-SWAP"}
    assert body["data"][0]["exchange"] == "okx"
    assert body["data"][0]["contract_value"] is None  # 尚未同步規格 → 不假造


async def test_candles_are_returned_in_time_order_and_exclude_unclosed_by_default(
    api_client: AsyncClient, seeded: int
) -> None:
    response = await api_client.get(
        "/api/v1/market/candles", params={"symbol": SYMBOL, "timeframe": "1H"}
    )

    body = response.json()
    times = [c["open_time"] for c in body["data"]]
    assert response.status_code == 200
    assert len(body["data"]) == 10
    assert times == sorted(times)
    assert all(c["is_closed"] for c in body["data"])
    assert body["meta"] == {"count": 10, "symbol": SYMBOL, "timeframe": "1H", "exchange": "okx"}


async def test_unclosed_candle_is_included_only_on_request(
    api_client: AsyncClient, seeded: int
) -> None:
    response = await api_client.get(
        "/api/v1/market/candles",
        params={"symbol": SYMBOL, "timeframe": "1H", "include_unclosed": "true"},
    )

    data = response.json()["data"]
    assert len(data) == 11
    assert data[-1]["is_closed"] is False


async def test_candle_limit_returns_the_most_recent_candles(
    api_client: AsyncClient, seeded: int
) -> None:
    response = await api_client.get(
        "/api/v1/market/candles", params={"symbol": SYMBOL, "timeframe": "1H", "limit": 3}
    )

    opens = [c["open"] for c in response.json()["data"]]
    assert opens == [107.0, 108.0, 109.0]


async def test_candles_can_be_filtered_by_time_range(api_client: AsyncClient, seeded: int) -> None:
    params = {
        "symbol": SYMBOL,
        "timeframe": "1h",
        "start": (T0 + timedelta(hours=2)).isoformat(),
        "end": (T0 + timedelta(hours=5)).isoformat(),
    }

    response = await api_client.get("/api/v1/market/candles", params=params)

    assert [c["open"] for c in response.json()["data"]] == [102.0, 103.0, 104.0]


async def test_candle_response_includes_close_time(api_client: AsyncClient, seeded: int) -> None:
    response = await api_client.get(
        "/api/v1/market/candles", params={"symbol": SYMBOL, "timeframe": "1H", "limit": 1}
    )

    candle = response.json()["data"][0]
    assert candle["open_time"] == "2026-01-01T09:00:00Z"
    assert candle["close_time"] == "2026-01-01T10:00:00Z"


@pytest.mark.parametrize(
    ("params", "status", "code"),
    [
        ({"symbol": "NOPE", "timeframe": "1H"}, 404, "NOT_FOUND"),
        ({"symbol": SYMBOL, "timeframe": "1M"}, 422, "VALIDATION_ERROR"),
        (
            {"symbol": SYMBOL, "timeframe": "1H", "start": "2026-01-01T00:00:00"},
            422,
            "VALIDATION_ERROR",
        ),
        ({"symbol": SYMBOL, "timeframe": "1H", "limit": 0}, 422, "VALIDATION_ERROR"),
        # 極端的時間：同一條規則適用於所有時間參數
        (
            {"symbol": SYMBOL, "timeframe": "1H", "start": "0001-01-01T00:00:00+14:00"},
            422,
            "VALIDATION_ERROR",
        ),
        (
            {"symbol": SYMBOL, "timeframe": "1H", "end": "9999-12-31T23:59:59-12:00"},
            422,
            "VALIDATION_ERROR",
        ),
        ({"timeframe": "1H"}, 422, "VALIDATION_ERROR"),
        # 控制字元要在驗證階段擋下，不可以傳到資料庫才出錯（500）
        ({"symbol": "BTC\x00", "timeframe": "1H"}, 422, "VALIDATION_ERROR"),
        ({"symbol": SYMBOL, "timeframe": "1H", "exchange": "okx\x00"}, 422, "VALIDATION_ERROR"),
    ],
)
async def test_invalid_candle_queries_are_rejected(
    api_client: AsyncClient, seeded: int, params: dict[str, object], status: int, code: str
) -> None:
    response = await api_client.get("/api/v1/market/candles", params=params)

    assert response.status_code == status
    assert response.json()["error"]["code"] == code


@pytest.mark.parametrize(
    ("path", "params"),
    [
        ("symbols", {"exchange": "okx\x00"}),
        ("sync-jobs", {"symbol": "BTC\x00"}),
        ("quality-reports", {"symbol": "BTC\x00"}),
        ("capabilities", {"exchange": "okx\x00"}),
    ],
)
async def test_names_with_control_characters_are_rejected(
    api_client: AsyncClient, seeded: int, path: str, params: dict[str, str]
) -> None:
    response = await api_client.get(f"/api/v1/market/{path}", params=params)

    assert response.status_code == 422


async def test_error_for_a_very_long_timeframe_does_not_echo_it_back(
    api_client: AsyncClient, seeded: int
) -> None:
    response = await api_client.get(
        "/api/v1/market/candles", params={"symbol": "BTC-USDT-SWAP", "timeframe": "x" * 20_000}
    )

    assert response.status_code == 422
    assert len(response.content) < 2_000


async def test_error_for_a_very_long_field_name_does_not_echo_it_back(
    api_client: AsyncClient, seeded: int
) -> None:
    payload = {"symbols": ["BTC-USDT-SWAP"], "y" * 300_000: 1}

    response = await api_client.post("/api/v1/market/sync", json=payload, headers=ADMIN)

    assert response.status_code == 422
    assert len(response.content) < 2_000
    assert "共 300000 個字元" in response.text


async def test_a_long_list_of_validation_problems_is_cut_short(
    api_client: AsyncClient, seeded: int
) -> None:
    payload = {"symbols": ["BTC-USDT-SWAP"], **{f"field_{index}": 1 for index in range(500)}}

    response = await api_client.post("/api/v1/market/sync", json=payload, headers=ADMIN)

    details = response.json()["error"]["details"]
    assert response.status_code == 422
    assert len(details) == 51
    assert details[-1] == {"loc": [], "msg": "另有 450 個問題沒有列出", "type": "truncated"}


@pytest.mark.parametrize("value", ["\x00", "running\x00", "done", "a" * 5000, "RUNNING"])
async def test_sync_jobs_only_accept_the_four_job_statuses(
    api_client: AsyncClient, seeded: int, value: str
) -> None:
    response = await api_client.get("/api/v1/market/sync-jobs", params={"status": value})

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "VALIDATION_ERROR"


# ---- sync ----
def sync_payload(**overrides: object) -> dict[str, object]:
    payload: dict[str, object] = {
        "symbols": [SYMBOL],
        "timeframes": ["1H", "4H"],
        "mode": "backfill",
        "start": T0.isoformat(),
        "end": NOW.isoformat(),
    }
    return {**payload, **overrides}


async def test_sync_requires_the_admin_key(
    api_client: AsyncClient, seeded: int, dispatched_jobs: list[tuple[str, str]]
) -> None:
    response = await api_client.post("/api/v1/market/sync", json=sync_payload())

    assert response.status_code == 401
    assert dispatched_jobs == []


async def test_sync_creates_and_dispatches_one_job_per_target(
    api_client: AsyncClient, seeded: int, dispatched_jobs: list[tuple[str, str]]
) -> None:
    response = await api_client.post("/api/v1/market/sync", json=sync_payload(), headers=ADMIN)

    jobs = response.json()["data"]
    assert response.status_code == 202
    # 每個標的：1 個合約規格 + 每個時間框架 1 個 K 線工作
    assert sorted((j["data_type"], j["timeframe"]) for j in jobs) == [
        ("candles", "1H"),
        ("candles", "4H"),
        ("instrument", None),
    ]
    assert all(j["status"] == "pending" and j["symbol"] == SYMBOL for j in jobs)
    assert [job_id for _, job_id in dispatched_jobs] == [j["id"] for j in jobs]
    assert {task for task, _ in dispatched_jobs} == {"market.run_sync_job"}


async def test_sync_exchange_code_is_not_case_sensitive(
    api_client: AsyncClient, seeded: int, dispatched_jobs: list[tuple[str, str]]
) -> None:
    response = await api_client.post(
        "/api/v1/market/sync", json=sync_payload(exchange="OKX"), headers=ADMIN
    )

    assert response.status_code == 202
    assert len(dispatched_jobs) == len(response.json()["data"]) == 3


async def test_sync_refuses_fields_it_does_not_know(
    api_client: AsyncClient, seeded: int, dispatched_jobs: list[tuple[str, str]]
) -> None:
    """打錯的欄位名稱（例如把 end 打成 endd）不可以被默默忽略、改用預設範圍。"""
    response = await api_client.post(
        "/api/v1/market/sync",
        json=sync_payload(endd="2026-01-02T00:00:00Z"),
        headers=ADMIN,
    )

    assert response.status_code == 422
    assert "endd" in str(response.json()["error"])
    assert dispatched_jobs == []


async def test_sync_request_is_recorded_in_the_audit_log(
    api_client: AsyncClient, seeded: int, async_db: AsyncSession
) -> None:
    await api_client.post("/api/v1/market/sync", json=sync_payload(), headers=ADMIN)

    entry = (await async_db.scalars(select(AuditLog))).one()
    assert (entry.actor, entry.action) == ("admin", "market.sync.request")
    assert entry.detail["symbols"] == [SYMBOL]
    assert len(entry.detail["job_ids"]) == 3


@pytest.mark.parametrize(
    ("overrides", "status"),
    [
        ({"start": None}, 422),  # 回補必須有起點
        ({"end": T0.isoformat()}, 422),  # 結束時間必須晚於開始
        ({"timeframes": ["2H"]}, 422),
        ({"timeframes": []}, 422),  # K 線同步必須指定時間框架
        ({"symbols": []}, 422),
        ({"start": "2026-01-01T00:00:00"}, 422),  # 缺少時區
        ({"mode": "import"}, 422),  # 檔案匯入不能透過同步 API 請求
        ({"mode": "snapshot"}, 422),  # snapshot 由系統依資料類型決定，不能由請求指定
        ({"mode": "incremental"}, 422),  # 增量同步的起點由系統決定，不接受 start
        ({"start": "2999-01-01T00:00:00Z", "end": None}, 422),  # 起點在未來
        ({"start": "0001-01-01T00:00:00+14:00"}, 422),  # 極端的時間
        ({"end": "9999-12-31T23:59:59-12:00"}, 422),
        ({"timeframes": ["1H"] * 50}, 422),
        ({"data_types": ["candles"] * 50}, 422),
        ({"symbols": ["NOPE-USDT-SWAP"]}, 404),
        ({"exchange": "unknown-exchange"}, 404),
        ({"symbols": ["BTC\x00USDT"]}, 422),
        ({"exchange": "okx\x00"}, 422),
    ],
)
async def test_invalid_sync_requests_create_no_jobs(
    api_client: AsyncClient,
    seeded: int,
    async_db: AsyncSession,
    dispatched_jobs: list[tuple[str, str]],
    overrides: dict[str, object],
    status: int,
) -> None:
    response = await api_client.post(
        "/api/v1/market/sync", json=sync_payload(**overrides), headers=ADMIN
    )

    assert response.status_code == status
    assert (await async_db.scalars(select(DataSyncJob))).all() == []
    assert dispatched_jobs == []


async def test_duplicate_targets_in_one_request_create_a_single_job(
    api_client: AsyncClient, seeded: int, dispatched_jobs: list[tuple[str, str]]
) -> None:
    payload = sync_payload(
        symbols=[SYMBOL, SYMBOL], timeframes=["1H", "1h", "1H"], data_types=["candles", "candles"]
    )

    response = await api_client.post("/api/v1/market/sync", json=payload, headers=ADMIN)

    assert response.status_code == 202
    assert [(j["data_type"], j["timeframe"]) for j in response.json()["data"]] == [
        ("candles", "1H")
    ]
    assert len(dispatched_jobs) == 1


async def test_dispatching_stops_at_the_first_failure_and_fails_every_remaining_job(
    async_db: AsyncSession, seeded: int
) -> None:
    # Arrange：佇列連不上。每次嘗試都要等逾時，所以不可以逐一嘗試每個工作
    attempts: list[str] = []

    def unreachable_queue(task_name: str, job_id: str) -> str:
        attempts.append(job_id)
        raise ConnectionError("redis://:secret@queue:6379 連線被拒絕")

    request = SyncRequest(symbols=[SYMBOL], timeframes=["1H", "4H", "1D"], start=T0, end=NOW)

    # Act
    with pytest.raises(AppError) as caught:
        await market_api.request_sync(
            async_db,
            request,
            exchange_code="okx",
            actor="admin",
            request_ip=None,
            dispatch=unreachable_queue,
        )

    # Assert
    assert (caught.value.code, caught.value.status_code) == ("DISPATCH_FAILED", 503)
    assert "secret" not in caught.value.message
    assert len(attempts) == 1
    jobs = (await async_db.scalars(select(DataSyncJob))).all()
    assert len(jobs) == 4
    assert {job.status for job in jobs} == {"failed"}
    assert all("secret" not in (job.error_message or "") for job in jobs)


async def test_incremental_sync_does_not_need_a_time_range(
    api_client: AsyncClient, seeded: int
) -> None:
    payload = {"symbols": [SYMBOL], "timeframes": ["1H"], "mode": "incremental"}

    response = await api_client.post("/api/v1/market/sync", json=payload, headers=ADMIN)

    assert response.status_code == 202


async def test_funding_rate_sync_can_be_requested_without_timeframes(
    api_client: AsyncClient, seeded: int
) -> None:
    payload = sync_payload(timeframes=[], data_types=["funding_rate"])

    response = await api_client.post("/api/v1/market/sync", json=payload, headers=ADMIN)

    assert response.status_code == 202
    assert [j["data_type"] for j in response.json()["data"]] == ["funding_rate"]


# ---- sync jobs / coverage / quality / capabilities ----
@pytest_asyncio.fixture
async def finished_job(async_db: AsyncSession, seeded: int) -> uuid.UUID:
    """實際跑完一個回補工作（假資料來源，其中缺 2 根 K 線）。"""

    def arrange(session: Session) -> uuid.UUID:
        job = create_sync_job(
            session,
            symbol_id=seeded,
            data_type=SyncDataType.CANDLES,
            mode=SyncMode.BACKFILL,
            timeframe=Timeframe.H4,
            range_start=T0,
            range_end=NOW,
            requested_by="test",
        )
        present = [make_candle(i, Timeframe.H4) for i in range(12) if i not in (3, 4)]
        run_sync_job(session, FakeProvider(present), job.id, now=NOW)
        return job.id

    job_id = await async_db.run_sync(arrange)
    await async_db.commit()
    return job_id


async def test_sync_jobs_can_be_listed_and_fetched(
    api_client: AsyncClient, finished_job: uuid.UUID
) -> None:
    listing = await api_client.get("/api/v1/market/sync-jobs", params={"status": "succeeded"})
    detail = await api_client.get(f"/api/v1/market/sync-jobs/{finished_job}")

    assert [j["id"] for j in listing.json()["data"]] == [str(finished_job)]
    job = detail.json()["data"]
    assert (job["status"], job["rows_inserted"], job["timeframe"]) == ("succeeded", 10, "4H")
    assert job["symbol"] == SYMBOL


async def test_unknown_sync_job_returns_404(api_client: AsyncClient, seeded: int) -> None:
    response = await api_client.get(f"/api/v1/market/sync-jobs/{uuid.uuid4()}")

    assert response.status_code == 404


async def test_coverage_summarises_stored_candles_per_timeframe(
    api_client: AsyncClient, finished_job: uuid.UUID
) -> None:
    response = await api_client.get("/api/v1/market/coverage")

    rows = {row["timeframe"]: row for row in response.json()["data"]}
    assert (rows["1H"]["total_rows"], rows["1H"]["closed_rows"]) == (11, 10)
    assert rows["4H"]["total_rows"] == 10
    assert rows["4H"]["first_open_time"] == "2026-01-01T00:00:00Z"


async def test_coverage_is_cached_briefly_instead_of_rescanning_on_every_request(
    api_client: AsyncClient, seeded: int, async_db: AsyncSession
) -> None:
    first = await api_client.get("/api/v1/market/coverage")
    await async_db.run_sync(
        lambda session: upsert_candles(
            session, seeded, Timeframe.H1, [make_candle(20)], source="test"
        )
    )
    await async_db.commit()

    cached = await api_client.get("/api/v1/market/coverage")
    market_api.clear_coverage_cache()
    refreshed = await api_client.get("/api/v1/market/coverage")

    assert cached.json()["data"] == first.json()["data"]
    assert refreshed.json()["data"][0]["total_rows"] == first.json()["data"][0]["total_rows"] + 1


async def test_quality_reports_expose_gaps(
    api_client: AsyncClient, finished_job: uuid.UUID
) -> None:
    response = await api_client.get(
        "/api/v1/market/quality-reports", params={"symbol": SYMBOL, "timeframe": "4H"}
    )

    report = response.json()["data"][0]
    assert (report["status"], report["missing_count"], report["expected_rows"]) == ("warn", 2, 12)
    assert report["gaps"][0]["missing"] == 2
    assert report["sync_job_id"] == str(finished_job)


async def test_capabilities_report_what_the_adapter_really_supports(
    api_client: AsyncClient,
) -> None:
    response = await api_client.get("/api/v1/market/capabilities")

    capabilities = {c["capability"]: c for c in response.json()["data"]}
    assert capabilities["candles"]["supported"] is True
    assert capabilities["liquidations"]["supported"] is False
    assert capabilities["liquidations"]["note"]
