"""Analysis API 整合測試（真實測試資料庫；背景工作派送以假的派送器取代）。

`/analysis/run` 只建立並派送分析；測試裡用同一個交易直接執行，等同 worker 做的事。
"""

import uuid
from datetime import datetime
from typing import Any

import pytest
import pytest_asyncio
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.errors import AppError
from app.core.timeframes import Timeframe
from app.models import AnalysisRun, AuditLog
from app.modules.smc.config import SmcConfig
from app.modules.smc.config_io import config_from_dict
from app.modules.smc.types import Bar
from app.repositories.market_data import find_symbol
from app.schemas.analysis import AnalysisRequest
from app.services import analysis_api
from app.services.analysis_run import run_analysis
from app.services.bootstrap import ensure_reference_data
from tests.conftest import TEST_ADMIN_KEY
from tests.fixtures.analysis import engine_output, priced_bars, store_bars
from tests.fixtures.bars import bar_time, close_time, ohlc_bars
from tests.unit.test_smc_engine import SCENARIO, SMALL
from tests.unit.test_smc_summary import BOTH_SCOPES

pytestmark = pytest.mark.integration

SYMBOL = "BTC-USDT-SWAP"
ADMIN = {"X-API-Key": TEST_ADMIN_KEY}
MAX_BARS = 10_000
SMALL_SETTINGS = SMALL.to_dict()
TARGET = {"symbol": SYMBOL, "timeframe": "15m"}


def iso(moment: datetime) -> str:
    return moment.isoformat().replace("+00:00", "Z")


async def seed(
    async_db: AsyncSession, settings: Settings, series: dict[Timeframe, list[Bar]]
) -> int:
    def arrange(session: Session) -> int:
        ensure_reference_data(session, settings)
        symbol = find_symbol(session, settings.default_exchange, SYMBOL)
        assert symbol is not None
        for timeframe, bars in series.items():
            store_bars(session, symbol.id, bars, timeframe=timeframe)
        return symbol.id

    symbol_id = await async_db.run_sync(arrange)
    await async_db.commit()
    return symbol_id


@pytest_asyncio.fixture
async def seeded(async_db: AsyncSession, settings: Settings) -> int:
    """預設標的 + 手算情境的 9 根 15m K 線。"""
    return await seed(async_db, settings, {Timeframe.M15: ohlc_bars(SCENARIO)})


def run_payload(**overrides: object) -> dict[str, object]:
    payload: dict[str, object] = {
        "symbol": SYMBOL,
        "timeframes": ["15m"],
        "config": SMALL_SETTINGS,
    }
    return {**payload, **overrides}


async def execute_pending(async_db: AsyncSession, run_ids: list[str]) -> None:
    """做 worker 會做的事：執行已建立的分析。"""

    def work(session: Session) -> None:
        for run_id in run_ids:
            run_analysis(session, uuid.UUID(run_id), max_bars=MAX_BARS)

    await async_db.run_sync(work)
    await async_db.commit()


async def analyse(
    api_client: AsyncClient, async_db: AsyncSession, **overrides: object
) -> list[dict[str, Any]]:
    response = await api_client.post(
        "/api/v1/analysis/run", json=run_payload(**overrides), headers=ADMIN
    )
    assert response.status_code == 202, response.text
    runs = response.json()["data"]
    await execute_pending(async_db, [run["id"] for run in runs])
    return runs


@pytest_asyncio.fixture
async def analysed(api_client: AsyncClient, async_db: AsyncSession, seeded: int) -> str:
    """手算情境已分析完成；回傳分析的 id。"""
    (run,) = await analyse(api_client, async_db)
    return run["id"]


async def get(api_client: AsyncClient, path: str, **params: object) -> dict[str, Any]:
    response = await api_client.get(f"/api/v1/analysis/{path}", params={**TARGET, **params})
    assert response.status_code == 200, response.text
    return response.json()


# ---- 建立分析 ----
async def test_run_request_requires_the_admin_key(
    api_client: AsyncClient, seeded: int, async_db: AsyncSession
) -> None:
    response = await api_client.post("/api/v1/analysis/run", json=run_payload())

    assert response.status_code == 401
    assert (await async_db.scalars(select(AnalysisRun))).all() == []


async def test_run_request_creates_and_dispatches_one_pending_run_per_timeframe(
    api_client: AsyncClient,
    async_db: AsyncSession,
    settings: Settings,
    dispatched_jobs: list[tuple[str, str]],
) -> None:
    await seed(
        async_db,
        settings,
        {
            Timeframe.M15: ohlc_bars(SCENARIO),
            Timeframe.H1: ohlc_bars(SCENARIO, timeframe=Timeframe.H1),
        },
    )

    response = await api_client.post(
        "/api/v1/analysis/run", json=run_payload(timeframes=["15m", "1h", "15m"]), headers=ADMIN
    )

    runs = response.json()["data"]
    assert response.status_code == 202
    assert [(run["timeframe"], run["status"], run["symbol"]) for run in runs] == [
        ("15m", "pending", SYMBOL),
        ("1H", "pending", SYMBOL),
    ]
    assert {run["config_fingerprint"] for run in runs} == {SMALL.fingerprint()}
    assert dispatched_jobs == [("analysis.run", run["id"]) for run in runs]


async def test_run_request_is_recorded_in_the_audit_log(
    api_client: AsyncClient, seeded: int, async_db: AsyncSession
) -> None:
    response = await api_client.post("/api/v1/analysis/run", json=run_payload(), headers=ADMIN)

    (run,) = response.json()["data"]
    entry = (await async_db.scalars(select(AuditLog))).one()
    assert (entry.actor, entry.action, entry.target_type) == (
        "admin",
        "analysis.run.request",
        "analysis_run",
    )
    assert entry.detail["run_ids"] == [run["id"]]
    assert entry.detail["config_fingerprint"] == SMALL.fingerprint()
    assert entry.detail["timeframes"] == ["15m"]


async def test_partial_settings_are_merged_with_the_defaults_and_stored_in_full(
    api_client: AsyncClient, seeded: int
) -> None:
    overrides = {"swing": {"internal_left": 1, "internal_right": 1}}

    response = await api_client.post(
        "/api/v1/analysis/run", json=run_payload(config=overrides), headers=ADMIN
    )

    (run,) = response.json()["data"]
    detail = (await api_client.get(f"/api/v1/analysis/runs/{run['id']}")).json()["data"]
    expected = config_from_dict(overrides)
    assert detail["config"] == expected.to_dict()
    assert detail["config_fingerprint"] == expected.fingerprint()
    assert detail["config"]["swing"]["external_left"] == SmcConfig().swing.external_left


async def test_run_request_without_settings_uses_the_defaults(
    api_client: AsyncClient, seeded: int
) -> None:
    payload = run_payload()
    del payload["config"]

    response = await api_client.post("/api/v1/analysis/run", json=payload, headers=ADMIN)

    (run,) = response.json()["data"]
    assert run["config_fingerprint"] == SmcConfig().fingerprint()


@pytest.mark.parametrize(
    ("overrides", "status", "code"),
    [
        ({"config": {"swings": {}}}, 422, "VALIDATION_ERROR"),
        ({"config": {"swing": {"internal_left": 0}}}, 422, "VALIDATION_ERROR"),
        ({"config": {"rule_version": "0.0.1"}}, 422, "VALIDATION_ERROR"),
        (
            {
                "config": {
                    "session": {
                        "sessions": [
                            {
                                "name": "x",
                                "timezone": "Mars/Olympus",
                                "start": "01:00",
                                "end": "02:00",
                            }
                        ]
                    }
                }
            },
            422,
            "VALIDATION_ERROR",
        ),
        ({"timeframes": []}, 422, "VALIDATION_ERROR"),
        ({"timeframes": ["2H"]}, 422, "VALIDATION_ERROR"),
        ({"timeframes": ["15m"] * 50}, 422, "VALIDATION_ERROR"),
        ({"start": "2026-03-02T00:00:00"}, 422, "VALIDATION_ERROR"),  # 缺少時區
        ({"start": iso(bar_time(4)), "end": iso(bar_time(4))}, 422, "VALIDATION_ERROR"),
        ({"timeframes": ["15m", "4H"]}, 422, "NO_CANDLES"),  # 4H 沒有資料：整個請求都不建立
        ({"start": iso(bar_time(100))}, 422, "NO_CANDLES"),
        ({"symbol": "NOPE-USDT-SWAP"}, 404, "NOT_FOUND"),
        ({"exchange": "unknown-exchange"}, 404, "NOT_FOUND"),
    ],
)
async def test_invalid_run_requests_create_nothing(
    api_client: AsyncClient,
    seeded: int,
    async_db: AsyncSession,
    dispatched_jobs: list[tuple[str, str]],
    overrides: dict[str, object],
    status: int,
    code: str,
) -> None:
    response = await api_client.post(
        "/api/v1/analysis/run", json=run_payload(**overrides), headers=ADMIN
    )

    assert response.status_code == status, response.text
    assert response.json()["error"]["code"] == code
    assert (await async_db.scalars(select(AnalysisRun))).all() == []
    assert (await async_db.scalars(select(AuditLog))).all() == []
    assert dispatched_jobs == []


async def test_rejected_settings_say_which_setting_is_wrong(
    api_client: AsyncClient, seeded: int
) -> None:
    response = await api_client.post(
        "/api/v1/analysis/run",
        json=run_payload(config={"swing": {"internal_lefts": 3}}),
        headers=ADMIN,
    )

    assert "swing.internal_lefts" in response.json()["error"]["message"]


async def test_run_request_over_the_bar_limit_is_rejected(
    api_client: AsyncClient,
    seeded: int,
    async_db: AsyncSession,
    settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "analysis_max_bars", len(SCENARIO) - 1)

    response = await api_client.post("/api/v1/analysis/run", json=run_payload(), headers=ADMIN)

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "TOO_MANY_BARS"
    assert (await async_db.scalars(select(AnalysisRun))).all() == []


async def test_dispatch_failure_marks_the_runs_failed_and_reports_it(
    async_db: AsyncSession, seeded: int, settings: Settings
) -> None:
    def unreachable_queue(task_name: str, job_id: str) -> str:
        raise ConnectionError("redis://:secret@queue:6379 連線被拒絕")

    request = AnalysisRequest(symbol=SYMBOL, timeframes=["15m"])

    with pytest.raises(AppError) as caught:
        await analysis_api.request_analysis(
            async_db,
            request,
            exchange_code=settings.default_exchange,
            actor="admin",
            request_ip=None,
            dispatch=unreachable_queue,
            max_bars=MAX_BARS,
        )

    assert (caught.value.code, caught.value.status_code) == ("DISPATCH_FAILED", 503)
    assert "secret" not in caught.value.message
    (run,) = (await async_db.scalars(select(AnalysisRun))).all()
    assert run.status == "failed"
    assert "secret" not in (run.error_message or "")


# ---- 分析紀錄 ----
async def test_runs_can_be_listed_and_fetched(
    api_client: AsyncClient, async_db: AsyncSession, seeded: int
) -> None:
    (finished,) = await analyse(api_client, async_db)
    pending = (
        await api_client.post("/api/v1/analysis/run", json=run_payload(), headers=ADMIN)
    ).json()["data"][0]

    listed = (await api_client.get("/api/v1/analysis/runs")).json()["data"]
    succeeded = (
        await api_client.get("/api/v1/analysis/runs", params={"status": "succeeded"})
    ).json()["data"]
    detail = (await api_client.get(f"/api/v1/analysis/runs/{finished['id']}")).json()["data"]

    assert {run["id"] for run in listed} == {finished["id"], pending["id"]}
    assert "config" not in listed[0]  # 清單不帶完整設定
    assert [run["id"] for run in succeeded] == [finished["id"]]
    assert detail["status"] == "succeeded"
    assert detail["bars_processed"] == len(SCENARIO)
    assert detail["analysed_until"] == iso(close_time(8))
    assert detail["config"] == SMALL_SETTINGS
    assert detail["result_counts"]["market_structures"] == 3
    assert detail["summary"]["mss"] == "bearish"
    assert len(detail["input_checksum"]) == 64


async def test_runs_can_be_filtered_by_symbol_and_timeframe(
    api_client: AsyncClient, async_db: AsyncSession, seeded: int
) -> None:
    await analyse(api_client, async_db)

    same = await api_client.get("/api/v1/analysis/runs", params=TARGET)
    other_timeframe = await api_client.get(
        "/api/v1/analysis/runs", params={"symbol": SYMBOL, "timeframe": "1H"}
    )
    other_symbol = await api_client.get("/api/v1/analysis/runs", params={"symbol": "ETH-USDT-SWAP"})

    assert len(same.json()["data"]) == 1
    assert other_timeframe.json()["data"] == []
    assert other_symbol.json()["data"] == []


async def test_unknown_run_returns_404(api_client: AsyncClient, seeded: int) -> None:
    response = await api_client.get(f"/api/v1/analysis/runs/{uuid.uuid4()}")

    assert response.status_code == 404


# ---- 分析結果 ----
async def test_structure_returns_swings_breaks_and_displacements_in_time_order(
    api_client: AsyncClient, analysed: str
) -> None:
    body = await get(api_client, "structure")

    data = body["data"]
    assert [(s["kind"], s["price"], s["label"], s["confirmed_at"]) for s in data["swings"]] == [
        ("high", 103.0, None, iso(close_time(3))),
        ("low", 100.5, None, iso(close_time(4))),
        ("high", 108.5, "HH", iso(close_time(7))),
    ]
    assert [
        (b["kind"], b["scope"], b["direction"], b["level"], b["confirmed_at"])
        for b in data["breaks"]
    ] == [
        ("bos", "internal", "bullish", 103.0, iso(close_time(4))),
        ("choch", "internal", "bearish", 100.5, iso(close_time(8))),
        ("mss", "internal", "bearish", 100.5, iso(close_time(8))),
    ]
    assert [(d["direction"], d["candle_time"]) for d in data["displacements"]] == [
        ("bullish", iso(bar_time(4))),
        ("bearish", iso(bar_time(8))),
    ]
    assert body["meta"] == {
        "run_id": analysed,
        "exchange": "okx",
        "symbol": SYMBOL,
        "timeframe": "15m",
        "rule_version": SMALL_SETTINGS["rule_version"],
        "config_fingerprint": SMALL.fingerprint(),
        "analysed_until": iso(close_time(8)),
        "as_of": iso(close_time(8)),
    }


async def test_as_of_hides_everything_confirmed_later(
    api_client: AsyncClient, analysed: str
) -> None:
    body = await get(api_client, "structure", as_of=iso(close_time(4)))

    data = body["data"]
    assert [s["price"] for s in data["swings"]] == [103.0, 100.5]
    assert [b["kind"] for b in data["breaks"]] == ["bos"]
    assert [d["direction"] for d in data["displacements"]] == ["bullish"]
    assert body["meta"]["as_of"] == iso(close_time(4))


async def test_fvg_endpoint_returns_gaps_with_their_final_lifecycle(
    api_client: AsyncClient, analysed: str
) -> None:
    gaps = (await get(api_client, "fvg"))["data"]

    assert [(g["id"], g["kind"], g["direction"], g["status"]) for g in gaps] == [
        (2, "fvg", "bullish", "invalidated"),
        (3, "inverse_fvg", "bearish", "mitigated"),
        (5, "fvg", "bearish", "active"),
    ]
    first = gaps[0]
    assert (first["bottom"], first["top"], first["midpoint"]) == (102.8, 105.0, 103.9)
    assert first["invalidation_price"] == 102.8  # 多方缺口：跌破下緣失效
    assert (first["candle_time"], first["confirmed_at"]) == (iso(bar_time(4)), iso(close_time(5)))
    assert (first["mitigated_at"], first["invalidated_at"]) == (
        iso(close_time(6)),
        iso(close_time(7)),
    )
    assert first["fill_ratio"] == 1.0
    assert gaps[1]["origin_zone_id"] == 2


@pytest.mark.parametrize(
    ("moment", "expected"),
    [
        (4, []),  # 第 3 根 K 線還沒收盤，缺口不存在
        (5, [(2, "active", None, None)]),
        (6, [(2, "mitigated", 6, None)]),
        (7, [(2, "invalidated", 6, 7), (3, "active", None, None)]),
    ],
)
async def test_fvg_as_of_shows_the_state_known_at_that_moment(
    api_client: AsyncClient, analysed: str, moment: int, expected: list[tuple[Any, ...]]
) -> None:
    gaps = (await get(api_client, "fvg", as_of=iso(close_time(moment))))["data"]

    def at(index: int | None) -> str | None:
        return None if index is None else iso(close_time(index))

    assert [(g["id"], g["status"], g["mitigated_at"], g["invalidated_at"]) for g in gaps] == [
        (zone_id, status, at(mitigated), at(invalidated))
        for zone_id, status, mitigated, invalidated in expected
    ]
    # 深入比例只有「分析結束時」的值，過去的時刻不提供
    assert all(g["fill_ratio"] is None for g in gaps)


async def test_open_only_keeps_zones_that_are_still_valid_at_that_moment(
    api_client: AsyncClient, analysed: str
) -> None:
    now = (await get(api_client, "fvg", open_only="true"))["data"]
    earlier = (await get(api_client, "fvg", open_only="true", as_of=iso(close_time(6))))["data"]
    after_invalidation = (await get(api_client, "fvg", open_only="true", as_of=iso(close_time(7))))[
        "data"
    ]

    assert [g["id"] for g in now] == [3, 5]
    assert [g["id"] for g in earlier] == [2]
    assert [g["id"] for g in after_invalidation] == [3]


async def test_order_blocks_endpoint_includes_breakers_and_structure_context(
    api_client: AsyncClient, analysed: str
) -> None:
    blocks = (await get(api_client, "order-blocks"))["data"]

    assert [
        (b["id"], b["kind"], b["direction"], b["status"], b["scope"], b["break_kind"])
        for b in blocks
    ] == [
        (1, "order_block", "bullish", "invalidated", "internal", "bos"),
        (4, "breaker", "bearish", "active", "internal", None),
        (6, "order_block", "bearish", "active", "internal", "choch"),
    ]
    assert blocks[1]["origin_zone_id"] == 1
    assert (blocks[2]["with_displacement"], blocks[2]["with_fvg"]) == (True, True)
    assert blocks[2]["invalidation_price"] == 108.0  # 空方區域：突破上緣失效


async def test_zone_window_returns_zones_that_existed_during_it(
    api_client: AsyncClient, analysed: str
) -> None:
    # 缺口 2 在第 7 根收盤時失效 → 之後的視窗看不到它；結束於第 7 根收盤前的視窗看不到之後才建立的
    late = (await get(api_client, "fvg", start=iso(close_time(8))))["data"]
    early = (await get(api_client, "fvg", end=iso(close_time(7))))["data"]
    touching = (await get(api_client, "fvg", start=iso(close_time(7))))["data"]

    assert [g["id"] for g in late] == [3, 5]
    assert [g["id"] for g in early] == [2]
    assert [g["id"] for g in touching] == [2, 3, 5]


async def test_liquidity_endpoint_returns_levels_and_events(
    api_client: AsyncClient, analysed: str
) -> None:
    data = (await get(api_client, "liquidity"))["data"]

    assert [
        (level["id"], level["side"], level["kind"], level["price"], level["status"], level["label"])
        for level in data["levels"]
    ] == [
        (1, "buy_side", "swing", 103.0, "raided", ""),
        (2, "sell_side", "swing", 100.5, "raided", ""),
        (3, "buy_side", "swing", 108.5, "intact", "HH"),
    ]
    assert (data["levels"][0]["upper"], data["levels"][0]["lower"]) == (103.0, 103.0)
    assert [(e["level_id"], e["event_type"], e["confirmed_at"]) for e in data["events"]] == [
        (1, "raid", iso(close_time(4))),
        (2, "raid", iso(close_time(8))),
    ]


async def test_liquidity_as_of_shows_levels_as_they_were(
    api_client: AsyncClient, analysed: str
) -> None:
    data = (await get(api_client, "liquidity", as_of=iso(close_time(5))))["data"]
    still_open = (await get(api_client, "liquidity", as_of=iso(close_time(5)), open_only="true"))[
        "data"
    ]

    assert [(level["id"], level["status"], level["raided_at"]) for level in data["levels"]] == [
        (1, "raided", iso(close_time(4))),
        (2, "intact", None),
    ]
    assert [e["level_id"] for e in data["events"]] == [1]
    assert [level["id"] for level in still_open["levels"]] == [2]


async def test_event_window_filters_on_the_confirmation_time(
    api_client: AsyncClient, analysed: str
) -> None:
    data = (await get(api_client, "structure", start=iso(close_time(4)), end=iso(close_time(8))))[
        "data"
    ]

    # [第 4 根收盤, 第 8 根收盤)：含起點、不含終點
    assert [s["price"] for s in data["swings"]] == [100.5, 108.5]
    assert [b["kind"] for b in data["breaks"]] == ["bos"]


async def test_limit_returns_the_most_recent_results_in_time_order(
    api_client: AsyncClient, analysed: str
) -> None:
    data = (await get(api_client, "structure", limit=2))["data"]

    assert [s["price"] for s in data["swings"]] == [100.5, 108.5]
    assert [b["kind"] for b in data["breaks"]] == ["choch", "mss"]


async def test_results_come_from_the_latest_finished_run_unless_a_run_is_named(
    api_client: AsyncClient, async_db: AsyncSession, analysed: str
) -> None:
    # 第二次分析只涵蓋前 5 根 K 線，結果不同
    (second,) = await analyse(api_client, async_db, end=iso(bar_time(5)))

    latest = await get(api_client, "structure")
    named = await get(api_client, "structure", run_id=analysed)

    assert latest["meta"]["run_id"] == second["id"]
    assert [b["kind"] for b in latest["data"]["breaks"]] == ["bos"]
    assert named["meta"]["run_id"] == analysed
    assert len(named["data"]["breaks"]) == 3


@pytest.mark.parametrize(
    "path", ["structure", "liquidity", "order-blocks", "fvg", "premium-discount", "sessions"]
)
async def test_results_are_404_until_an_analysis_has_finished(
    api_client: AsyncClient, seeded: int, path: str
) -> None:
    await api_client.post("/api/v1/analysis/run", json=run_payload(), headers=ADMIN)  # 還沒執行

    response = await api_client.get(f"/api/v1/analysis/{path}", params=TARGET)

    assert response.status_code == 404
    assert "分析" in response.json()["error"]["message"]


async def test_named_run_must_be_finished_and_belong_to_the_target(
    api_client: AsyncClient, async_db: AsyncSession, analysed: str
) -> None:
    pending = (
        await api_client.post("/api/v1/analysis/run", json=run_payload(), headers=ADMIN)
    ).json()["data"][0]

    not_ready = await api_client.get(
        "/api/v1/analysis/structure", params={**TARGET, "run_id": pending["id"]}
    )
    wrong_target = await api_client.get(
        "/api/v1/analysis/structure",
        params={"symbol": SYMBOL, "timeframe": "1H", "run_id": analysed},
    )
    unknown = await api_client.get(
        "/api/v1/analysis/structure", params={**TARGET, "run_id": str(uuid.uuid4())}
    )

    assert (not_ready.status_code, not_ready.json()["error"]["code"]) == (409, "RUN_NOT_READY")
    assert wrong_target.status_code == 404
    assert unknown.status_code == 404


@pytest.mark.parametrize(
    "params",
    [
        {"timeframe": "2H"},
        {"limit": 0},
        {"limit": 100_000},
        {"as_of": "2026-03-02T00:00:00"},  # 缺少時區
        {"run_id": "not-a-uuid"},
    ],
)
async def test_invalid_result_queries_are_rejected(
    api_client: AsyncClient, analysed: str, params: dict[str, object]
) -> None:
    response = await api_client.get("/api/v1/analysis/structure", params={**TARGET, **params})

    assert response.status_code == 422


# ---- 預設設定：Dealing Range、時段、開盤價 ----
@pytest_asyncio.fixture
async def default_run(
    api_client: AsyncClient, async_db: AsyncSession, settings: Settings
) -> tuple[str, list[Bar]]:
    bars = priced_bars(400, seed=11)
    await seed(async_db, settings, {Timeframe.M15: bars})
    (run,) = await analyse(api_client, async_db, config={})
    return run["id"], bars


async def test_premium_discount_endpoint_returns_dealing_ranges(
    api_client: AsyncClient, default_run: tuple[str, list[Bar]]
) -> None:
    ranges = (await get(api_client, "premium-discount"))["data"]

    assert len(ranges) > 0
    for item in ranges:
        assert item["low"] < item["ote_low"] < item["ote_high"] < item["high"]
        assert item["equilibrium"] == pytest.approx((item["high"] + item["low"]) / 2)
        assert item["direction"] in ("bullish", "bearish")
    confirmed = [item["confirmed_at"] for item in ranges]
    assert confirmed == sorted(confirmed)


async def test_sessions_endpoint_returns_closed_sessions_and_opening_prices(
    api_client: AsyncClient, default_run: tuple[str, list[Bar]]
) -> None:
    _, bars = default_run

    data = (await get(api_client, "sessions"))["data"]

    assert {"asia", "london", "london_killzone"} <= {item["name"] for item in data["sessions"]}
    assert {item["category"] for item in data["sessions"]} == {"session", "killzone", "macro"}
    assert all(item["confirmed_at"] == item["end_time"] for item in data["sessions"])
    assert {item["name"] for item in data["opens"]} == {"midnight_open", "daily_open"}
    # 每日開盤價就是 UTC 00:00 那根 K 線的開盤價
    by_open_time = {iso(bar.open_time): bar.open for bar in bars}
    daily = [item for item in data["opens"] if item["name"] == "daily_open"]
    assert all(item["price"] == by_open_time[item["candle_time"]] for item in daily)


@pytest.mark.leakage
async def test_as_of_results_equal_an_analysis_that_never_saw_later_candles(
    api_client: AsyncClient, default_run: tuple[str, list[Bar]]
) -> None:
    """API 回傳的「T 時刻狀態」必須和「只給到 T 為止的 K 線」直接執行引擎的結果一致。"""
    _, bars = default_run

    for cut in (60, 150, 275, 399):
        moment = bars[cut - 1].close_time
        engine, _ = engine_output(bars[:cut], SmcConfig())
        params = {"as_of": iso(moment), "limit": 5000}

        gaps = (await get(api_client, "fvg", **params))["data"]
        blocks = (await get(api_client, "order-blocks", **params))["data"]
        liquidity = (await get(api_client, "liquidity", **params))["data"]
        structure = (await get(api_client, "structure", **params))["data"]

        zones = {zone["id"]: zone for zone in [*gaps, *blocks]}
        assert sorted(zones) == [zone.id for zone in engine.zones()], cut
        for zone in engine.zones():
            shown = zones[zone.id]
            assert shown["status"] == zone.status.value, (cut, zone.id)
            assert shown["mitigated_at"] == (zone.mitigated_at and iso(zone.mitigated_at))
            assert shown["invalidated_at"] == (zone.invalidated_at and iso(zone.invalidated_at))
            assert shown["filled_at"] == (zone.filled_at and iso(zone.filled_at))
        assert [(level["id"], level["status"]) for level in liquidity["levels"]] == [
            (level.id, level.status.value) for level in engine.liquidity_levels()
        ], cut
        latest = max(
            item["confirmed_at"]
            for group in (structure["swings"], structure["breaks"], liquidity["events"])
            for item in group
        )
        assert latest <= iso(moment)


# ---- 多時間框架的標準化輸出 ----
async def test_snapshot_combines_the_latest_run_of_each_timeframe(
    api_client: AsyncClient, async_db: AsyncSession, settings: Settings
) -> None:
    # 15m 只走到向上突破；1H 已經反轉向下
    hourly = ohlc_bars(SCENARIO, timeframe=Timeframe.H1)
    await seed(async_db, settings, {Timeframe.M15: ohlc_bars(SCENARIO[:5]), Timeframe.H1: hourly})
    await analyse(api_client, async_db, timeframes=["15m", "1H"], config=BOTH_SCOPES.to_dict())

    response = await api_client.get("/api/v1/analysis/snapshot", params={"symbol": SYMBOL})

    snapshot = response.json()["data"]
    assert response.status_code == 200
    assert snapshot["symbol"] == SYMBOL
    assert list(snapshot["timeframes"]) == ["15m", "1H"]
    assert snapshot["timeframes"]["15m"]["bias"] == "bullish"
    assert snapshot["timeframes"]["1H"]["bias"] == "bearish"
    assert snapshot["timeframes"]["1H"]["as_of"] == iso(hourly[-1].close_time)
    assert snapshot["market_bias"] == "bearish"  # 預設以最大的時間框架為準
    assert snapshot["timestamp"] == iso(hourly[-1].close_time)


async def test_snapshot_bias_is_neutral_when_the_chosen_timeframes_disagree(
    api_client: AsyncClient, async_db: AsyncSession, settings: Settings
) -> None:
    hourly = ohlc_bars(SCENARIO, timeframe=Timeframe.H1)
    await seed(async_db, settings, {Timeframe.M15: ohlc_bars(SCENARIO[:5]), Timeframe.H1: hourly})
    await analyse(api_client, async_db, timeframes=["15m", "1H"], config=BOTH_SCOPES.to_dict())

    response = await api_client.get(
        "/api/v1/analysis/snapshot", params={"symbol": SYMBOL, "bias_timeframes": ["15m", "1H"]}
    )
    missing = await api_client.get(
        "/api/v1/analysis/snapshot", params={"symbol": SYMBOL, "bias_timeframes": ["4H"]}
    )

    assert response.json()["data"]["market_bias"] == "neutral"
    assert missing.status_code == 422  # 指定的時間框架沒有分析結果


async def test_snapshot_is_404_without_any_finished_analysis(
    api_client: AsyncClient, seeded: int
) -> None:
    response = await api_client.get("/api/v1/analysis/snapshot", params={"symbol": SYMBOL})

    assert response.status_code == 404
