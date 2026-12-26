"""Paper Trading API 的整合測試（真實測試資料庫；背景工作派送以假的派送器取代）。

`POST /paper-trading/start` 只建立帳戶並派送第一次處理；測試裡用同一個交易直接做 worker 會做的事
（`tick`）。「現在」固定在測試行情的 `T0` 之後兩分鐘，行情由假的資料來源提供。
"""

import asyncio
import uuid
from datetime import datetime, timedelta
from typing import Any

import pytest
import pytest_asyncio
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.errors import AppError
from app.models import AuditLog, MarketCandle, TradingAccount, TradingSymbol
from app.modules.backtesting.config import BACKTEST_VERSION
from app.modules.paper_trading.strategy import strategy_dict
from app.schemas.paper_trading import PaperStartRequest
from app.services import paper_api
from app.services.paper_sessions import TICK_TASK
from app.services.paper_tick import TickResult
from tests.conftest import TEST_ADMIN_KEY
from tests.fixtures.backtest_db import make_backtest_spec
from tests.fixtures.job_locks import held_lock
from tests.fixtures.paper_db import BTC, M5, T0, ReplayFeed, at, seed_market, tick

pytestmark = pytest.mark.integration

ADMIN = {"X-API-Key": TEST_ADMIN_KEY}
PAPER = "/api/v1/paper-trading"
NOW = T0 + timedelta(minutes=2)
STARTED = T0 + timedelta(minutes=5)


def payload(name: str = "live-check", **changes: Any) -> dict[str, Any]:
    """開始模擬交易的請求內容；`changes` 覆蓋策略設定最上層的欄位。"""
    return {"name": name, "spec": {**strategy_dict(make_backtest_spec()), **changes}}


@pytest.fixture(autouse=True)
def clock(monkeypatch: pytest.MonkeyPatch) -> None:
    """API 看到的「現在」。"""
    monkeypatch.setattr(paper_api, "current_time", lambda: NOW)


@pytest_asyncio.fixture
async def feed(async_db: AsyncSession, settings: Settings) -> ReplayFeed:
    """BTC：合約規格、到 `T0` 為止的 K 線與資金費率；之後的行情在回傳的資料來源手上。"""
    return (await async_db.run_sync(lambda session: seed_market(session, settings)))[1]


async def start(api_client: AsyncClient, **options: Any) -> dict[str, Any]:
    response = await api_client.post(f"{PAPER}/start", json=payload(**options), headers=ADMIN)
    assert response.status_code == 201, response.text
    return response.json()["data"]


async def advance(
    async_db: AsyncSession, session_id: str, feed: ReplayFeed, now: datetime
) -> TickResult:
    """做 worker 會做的事：把「現在」撥到 `now`，對帳戶做一次處理。"""

    def work(session: Session) -> TickResult:
        account = session.get(TradingAccount, uuid.UUID(session_id))
        assert account is not None
        return tick(session, account, feed, now)

    result = await async_db.run_sync(work)
    await async_db.commit()
    return result


async def get(api_client: AsyncClient, path: str, **params: Any) -> Any:
    response = await api_client.get(f"{PAPER}{path}", params=params)
    assert response.status_code == 200, response.text
    return response.json()


async def audit_entries(async_db: AsyncSession, action: str) -> list[AuditLog]:
    rows = await async_db.scalars(
        select(AuditLog).where(AuditLog.action == action).order_by(AuditLog.id)
    )
    return list(rows)


async def accounts(async_db: AsyncSession) -> list[TradingAccount]:
    return list((await async_db.scalars(select(TradingAccount))).all())


@pytest_asyncio.fixture
async def traded(
    api_client: AsyncClient, async_db: AsyncSession, feed: ReplayFeed
) -> dict[str, Any]:
    """一個已經處理了四天行情的模擬帳戶（有訊號、進場單、部位與已經出場的交易）。"""
    session = await start(api_client)
    await advance(async_db, session["id"], feed, at(days=4))
    return (await get(api_client, f"/sessions/{session['id']}"))["data"]


class TestStart:
    async def test_start_creates_a_running_account_and_asks_a_worker_to_process_it(
        self, api_client: AsyncClient, feed: ReplayFeed, dispatched_jobs: list[tuple[str, str]]
    ) -> None:
        response = await api_client.post(f"{PAPER}/start", json=payload(), headers=ADMIN)

        assert response.status_code == 201, response.text
        session = response.json()["data"]
        assert (session["status"], session["mode"], session["name"]) == (
            "running",
            "paper",
            "live-check",
        )
        assert (session["exchange"], session["symbols"]) == ("okx", [BTC])
        assert session["balance"] == session["equity"] == session["initial_equity"] == 10_000.0
        assert (session["as_of"], session["ticks"], session["stop_reason"]) == (None, 0, None)
        assert session["requested_by"] == "admin"
        assert dispatched_jobs == [(TICK_TASK, session["id"])]
        assert response.json()["meta"] == {"dispatched": True}

    async def test_trading_starts_at_the_next_bar_and_lasts_the_default_number_of_days(
        self, api_client: AsyncClient, feed: ReplayFeed, settings: Settings
    ) -> None:
        session = await start(api_client)

        assert datetime.fromisoformat(session["started_at"]) == STARTED
        assert datetime.fromisoformat(session["expires_at"]) == STARTED + timedelta(
            days=settings.paper_default_session_days
        )
        assert session["execution_timeframe"] == "5m"

    async def test_strategy_is_stored_as_a_version_with_the_engine_versions(
        self, api_client: AsyncClient, feed: ReplayFeed
    ) -> None:
        session = await start(api_client)

        strategy = session["strategy"]
        assert (strategy["name"], strategy["version"]) == ("live-check", 1)
        assert strategy["engine_version"] == BACKTEST_VERSION
        assert (strategy["model_id"], strategy["threshold"]) == (None, None)
        detail = (await get(api_client, f"/sessions/{session['id']}"))["data"]
        assert detail["spec"]["versions"]["backtest"] == BACKTEST_VERSION
        assert "start" not in detail["spec"] and "end" not in detail["spec"]
        assert detail["spec"]["execution"]["taker_fee_pct"] > 0
        assert detail["model"] is None

    async def test_start_is_recorded_in_the_audit_log(
        self, api_client: AsyncClient, async_db: AsyncSession, feed: ReplayFeed
    ) -> None:
        session = await start(api_client)

        (entry,) = await audit_entries(async_db, paper_api.START_AUDIT_ACTION)
        assert (entry.actor, entry.target_type, entry.target_id) == (
            "admin",
            "trading_account",
            session["id"],
        )
        assert entry.detail["name"] == "live-check"
        assert entry.detail["symbols"] == [BTC]
        assert entry.detail["strategy_fingerprint"] == session["strategy"]["fingerprint"]

    async def test_starting_requires_the_admin_key(
        self, api_client: AsyncClient, async_db: AsyncSession, feed: ReplayFeed
    ) -> None:
        response = await api_client.post(f"{PAPER}/start", json=payload())

        assert response.status_code == 401
        assert await accounts(async_db) == []

    async def test_session_length_can_be_chosen_up_to_the_limit(
        self, api_client: AsyncClient, feed: ReplayFeed, settings: Settings
    ) -> None:
        body = {**payload(), "max_days": 7}
        response = await api_client.post(f"{PAPER}/start", json=body, headers=ADMIN)
        too_long = {**payload("too-long"), "max_days": settings.paper_max_session_days + 1}
        refused = await api_client.post(f"{PAPER}/start", json=too_long, headers=ADMIN)

        session = response.json()["data"]
        assert datetime.fromisoformat(session["expires_at"]) == STARTED + timedelta(days=7)
        assert refused.status_code == 422
        assert str(settings.paper_max_session_days) in refused.json()["error"]["message"]

    @pytest.mark.parametrize(
        ("changes", "message"),
        [
            ({"start": "2026-03-01T00:00:00+00:00"}, "不包含 start 與 end"),
            ({"execution": {"timeframe": "5m", "taker_fee_pct": 0.0}}, "手續費"),
            (
                {
                    "ai_filters": [
                        {"model_id": str(uuid.uuid4()), "threshold": 0.5},
                        {"model_id": str(uuid.uuid4()), "threshold": 0.5},
                    ]
                },
                "一個模型",
            ),
            ({"surprise": 1}, "surprise"),
        ],
        ids=["time-range", "no-fees", "two-models", "unknown-field"],
    )
    async def test_strategy_that_cannot_be_used_is_refused(
        self,
        api_client: AsyncClient,
        async_db: AsyncSession,
        feed: ReplayFeed,
        changes: dict[str, Any],
        message: str,
        dispatched_jobs: list[tuple[str, str]],
    ) -> None:
        response = await api_client.post(f"{PAPER}/start", json=payload(**changes), headers=ADMIN)

        assert response.status_code == 422, response.text
        assert message in response.json()["error"]["message"]
        assert await accounts(async_db) == []
        assert dispatched_jobs == []
        assert await audit_entries(async_db, paper_api.START_AUDIT_ACTION) == []

    async def test_unknown_symbol_is_refused(
        self, api_client: AsyncClient, feed: ReplayFeed
    ) -> None:
        response = await api_client.post(
            f"{PAPER}/start", json=payload(symbols=["DOGE-USDT-SWAP"]), headers=ADMIN
        )

        assert response.status_code == 422
        assert response.json()["error"]["code"] == "SYMBOL_NOT_FOUND"

    async def test_unknown_model_is_refused(
        self, api_client: AsyncClient, feed: ReplayFeed
    ) -> None:
        missing = str(uuid.uuid4())
        response = await api_client.post(
            f"{PAPER}/start",
            json=payload(ai_filters=[{"model_id": missing, "threshold": 0.5}]),
            headers=ADMIN,
        )

        assert response.status_code == 422
        assert response.json()["error"]["code"] == "MODEL_NOT_FOUND"

    async def test_symbol_without_a_contract_spec_is_refused(
        self, api_client: AsyncClient, async_db: AsyncSession, feed: ReplayFeed
    ) -> None:
        symbol = (
            await async_db.scalars(select(TradingSymbol).where(TradingSymbol.symbol == BTC))
        ).one()
        symbol.tick_size = None
        await async_db.commit()

        response = await api_client.post(f"{PAPER}/start", json=payload(), headers=ADMIN)

        assert response.status_code == 409
        error = response.json()["error"]
        assert error["code"] == "MARKET_DATA_NOT_READY"
        assert "尚未同步合約規格" in error["message"]

    async def test_timeframe_without_any_candles_is_refused(
        self, api_client: AsyncClient, async_db: AsyncSession, feed: ReplayFeed
    ) -> None:
        # 行情更新只補最新的幾根；完全沒有資料的時間框架要先做一般的市場資料同步
        await async_db.execute(
            MarketCandle.__table__.delete().where(MarketCandle.timeframe == "1H")
        )
        await async_db.commit()

        response = await api_client.post(f"{PAPER}/start", json=payload(), headers=ADMIN)

        assert response.status_code == 409
        error = response.json()["error"]
        assert error["code"] == "MARKET_DATA_NOT_READY"
        assert f"{BTC} 1H" in error["message"]
        assert await accounts(async_db) == []

    async def test_new_session_is_refused_while_too_many_are_running(
        self, api_client: AsyncClient, async_db: AsyncSession, feed: ReplayFeed, settings: Settings
    ) -> None:
        limit = settings.paper_max_running_sessions
        for index in range(limit):
            await start(api_client, name=f"running-{index}")

        response = await api_client.post(f"{PAPER}/start", json=payload("extra"), headers=ADMIN)

        assert response.status_code == 429
        assert response.json()["error"]["code"] == "TOO_MANY_PAPER_SESSIONS"
        assert len(await accounts(async_db)) == limit

    async def test_second_session_with_the_same_name_is_refused_while_the_first_is_running(
        self, api_client: AsyncClient, feed: ReplayFeed
    ) -> None:
        await start(api_client)

        response = await api_client.post(f"{PAPER}/start", json=payload(), headers=ADMIN)

        assert response.status_code == 409
        assert response.json()["error"]["code"] == "PAPER_SESSION_ALREADY_RUNNING"

    async def test_session_that_would_outgrow_the_bar_limit_before_it_ends_is_refused(
        self, async_db: AsyncSession, feed: ReplayFeed, settings: Settings
    ) -> None:
        # 每一次處理都從頭重算：跑到期限以前一定會超過上限的設定，之後每一次都會失敗
        tight = settings.model_copy(update={"backtest_max_bars": 1000})

        with pytest.raises(AppError) as refused:
            await paper_api.start_session(
                async_db,
                PaperStartRequest(**payload()),
                actor="admin",
                request_ip=None,
                dispatch=lambda task_name, job_id: "task",
                settings=tight,
            )

        assert (refused.value.code, refused.value.status_code) == ("VALIDATION_ERROR", 422)
        assert "超過上限 1000 根" in refused.value.message
        assert await accounts(async_db) == []

    async def test_start_waits_for_another_start_that_is_still_in_progress(
        self, api_client: AsyncClient, async_db: AsyncSession, feed: ReplayFeed
    ) -> None:
        # 名額與名稱的檢查要看得到前一個開始請求的結果：同時送出的請求一個一個來，
        # 否則兩個請求可能各自通過檢查，超過名額或出現兩個同名的帳戶
        with held_lock(paper_api.START_LOCK_KEY):
            pending = asyncio.create_task(
                api_client.post(f"{PAPER}/start", json=payload(), headers=ADMIN)
            )
            await asyncio.sleep(0.5)
            is_waiting = not pending.done()

        response = await pending

        assert is_waiting
        assert response.status_code == 201
        assert [account.name for account in await accounts(async_db)] == ["live-check"]

    async def test_queue_outage_does_not_lose_the_session(
        self, async_db: AsyncSession, feed: ReplayFeed, settings: Settings
    ) -> None:
        def broken(task_name: str, job_id: str) -> str:
            raise ConnectionError("redis://user:secret@queue:6379")

        session, dispatched = await paper_api.start_session(
            async_db,
            PaperStartRequest(**payload()),
            actor="admin",
            request_ip=None,
            dispatch=broken,
            settings=settings,
        )

        # 排程每分鐘會處理所有進行中的帳戶：第一次處理沒有派送成功，只是晚一點開始
        assert dispatched is False
        assert session.status == "running"
        assert [account.status for account in await accounts(async_db)] == ["running"]


class TestStrategyVersions:
    async def stop_now(
        self, api_client: AsyncClient, async_db: AsyncSession, feed: ReplayFeed, session_id: str
    ) -> None:
        response = await api_client.post(
            f"{PAPER}/stop", json={"session_id": session_id}, headers=ADMIN
        )
        assert response.status_code == 202, response.text
        await advance(async_db, session_id, feed, NOW)

    async def test_same_settings_reuse_the_version_and_changed_settings_make_a_new_one(
        self, api_client: AsyncClient, async_db: AsyncSession, feed: ReplayFeed
    ) -> None:
        first = await start(api_client)
        await self.stop_now(api_client, async_db, feed, first["id"])
        again = await start(api_client)
        await self.stop_now(api_client, async_db, feed, again["id"])
        changed = await start(api_client, account={"initial_equity": 5_000.0})

        assert again["strategy"]["version_id"] == first["strategy"]["version_id"]
        assert again["strategy"]["version"] == 1
        assert changed["strategy"]["version"] == 2
        assert changed["strategy"]["fingerprint"] != first["strategy"]["fingerprint"]
        assert changed["initial_equity"] == 5_000.0


class TestStop:
    async def test_stop_is_carried_out_by_the_worker_on_its_next_pass(
        self,
        api_client: AsyncClient,
        async_db: AsyncSession,
        feed: ReplayFeed,
        dispatched_jobs: list[tuple[str, str]],
    ) -> None:
        session = await start(api_client)
        await advance(async_db, session["id"], feed, at(days=2))

        response = await api_client.post(
            f"{PAPER}/stop", json={"session_id": session["id"]}, headers=ADMIN
        )

        assert response.status_code == 202, response.text
        stopping = response.json()["data"]
        assert (stopping["status"], stopping["stop_requested_by"]) == ("stopping", "admin")
        assert dispatched_jobs[-1] == (TICK_TASK, session["id"])
        await advance(async_db, session["id"], feed, at(days=2, minutes=1))
        stopped = (await get(api_client, f"/sessions/{session['id']}"))["data"]
        assert (stopped["status"], stopped["stop_reason"]) == ("stopped", "requested")
        assert stopped["snapshot"]["open_positions"] == 0
        assert stopped["snapshot"]["pending_orders"] == 0

    async def test_stop_without_a_session_id_stops_the_one_that_is_running(
        self, api_client: AsyncClient, async_db: AsyncSession, feed: ReplayFeed
    ) -> None:
        session = await start(api_client)

        response = await api_client.post(f"{PAPER}/stop", json={}, headers=ADMIN)

        assert response.status_code == 202
        assert response.json()["data"]["id"] == session["id"]
        (entry,) = await audit_entries(async_db, paper_api.STOP_AUDIT_ACTION)
        assert (entry.actor, entry.target_id) == ("admin", session["id"])

    async def test_stop_without_a_session_id_is_refused_when_several_are_running(
        self, api_client: AsyncClient, feed: ReplayFeed
    ) -> None:
        await start(api_client, name="first")
        await start(api_client, name="second")

        response = await api_client.post(f"{PAPER}/stop", json={}, headers=ADMIN)

        assert response.status_code == 409
        assert response.json()["error"]["code"] == "PAPER_SESSION_AMBIGUOUS"

    async def test_stopping_twice_changes_nothing(
        self, api_client: AsyncClient, async_db: AsyncSession, feed: ReplayFeed
    ) -> None:
        session = await start(api_client)
        body = {"session_id": session["id"]}
        await api_client.post(f"{PAPER}/stop", json=body, headers=ADMIN)

        response = await api_client.post(f"{PAPER}/stop", json=body, headers=ADMIN)

        assert response.status_code == 202
        assert response.json()["data"]["status"] == "stopping"
        assert len(await audit_entries(async_db, paper_api.STOP_AUDIT_ACTION)) == 1

    async def test_session_that_has_already_ended_cannot_be_stopped(
        self, api_client: AsyncClient, async_db: AsyncSession, feed: ReplayFeed
    ) -> None:
        session = await start(api_client)
        body = {"session_id": session["id"]}
        await api_client.post(f"{PAPER}/stop", json=body, headers=ADMIN)
        await advance(async_db, session["id"], feed, NOW)

        response = await api_client.post(f"{PAPER}/stop", json=body, headers=ADMIN)

        assert response.status_code == 409
        assert response.json()["error"]["code"] == "PAPER_SESSION_NOT_ACTIVE"

    async def test_stop_reports_when_nothing_is_running(self, api_client: AsyncClient) -> None:
        response = await api_client.post(f"{PAPER}/stop", json={}, headers=ADMIN)
        unknown = await api_client.post(
            f"{PAPER}/stop", json={"session_id": str(uuid.uuid4())}, headers=ADMIN
        )

        assert (response.status_code, unknown.status_code) == (404, 404)

    async def test_stopping_requires_the_admin_key(
        self, api_client: AsyncClient, async_db: AsyncSession, feed: ReplayFeed
    ) -> None:
        session = await start(api_client)

        response = await api_client.post(f"{PAPER}/stop", json={"session_id": session["id"]})

        assert response.status_code == 401
        assert [account.status for account in await accounts(async_db)] == ["running"]


class TestSessions:
    async def test_sessions_are_listed_newest_first_and_can_be_filtered_by_status(
        self, api_client: AsyncClient, async_db: AsyncSession, feed: ReplayFeed
    ) -> None:
        first = await start(api_client, name="first")
        await api_client.post(f"{PAPER}/stop", json={"session_id": first["id"]}, headers=ADMIN)
        await advance(async_db, first["id"], feed, NOW)
        second = await start(api_client, name="second")

        everything = (await get(api_client, "/sessions"))["data"]
        running = (await get(api_client, "/sessions", status="running"))["data"]

        assert {item["id"] for item in everything} == {first["id"], second["id"]}
        assert [item["id"] for item in running] == [second["id"]]
        assert "snapshot" not in everything[0]

    async def test_session_detail_shows_the_account_as_of_the_last_processed_bar(
        self, traded: dict[str, Any]
    ) -> None:
        snapshot = traded["snapshot"]

        assert datetime.fromisoformat(traded["as_of"]) == at(days=4)
        assert datetime.fromisoformat(snapshot["as_of"]) == at(days=4)
        assert (snapshot["balance"], snapshot["equity"]) == (traded["balance"], traded["equity"])
        assert snapshot["equity"] == pytest.approx(snapshot["balance"] + snapshot["unrealized_pnl"])
        assert snapshot["realized_pnl"] == pytest.approx(traded["balance"] - 10_000.0)
        assert {"daily_pnl", "exposure", "risk", "used_margin"} <= set(snapshot)
        assert traded["total_return_pct"] == pytest.approx((traded["equity"] / 10_000.0 - 1) * 100)
        assert traded["performance"]["costs_included"] is True
        assert datetime.fromisoformat(traded["source_data"]["end"]) == at(days=4)
        assert isinstance(traded["warnings"], list)
        assert len(traded["history_checksum"]) == 64

    async def test_unknown_session_is_not_found(self, api_client: AsyncClient) -> None:
        response = await api_client.get(f"{PAPER}/sessions/{uuid.uuid4()}")

        assert response.status_code == 404
        assert response.json()["error"]["code"] == "NOT_FOUND"


class TestLedger:
    async def test_open_positions_are_marked_at_the_last_processed_close(
        self, api_client: AsyncClient, async_db: AsyncSession, feed: ReplayFeed
    ) -> None:
        session = await start(api_client)
        # 找一個處理完還有部位的時刻
        for hours in range(30, 150):
            await advance(async_db, session["id"], feed, at(hours=hours))
            positions = (await get(api_client, "/positions", session_id=session["id"]))["data"]
            if positions:
                break
        detail = (await get(api_client, f"/sessions/{session['id']}"))["data"]

        assert positions, "這段行情應該要有持倉的時刻"
        assert len(positions) == detail["snapshot"]["open_positions"]
        assert sum(item["unrealized_pnl"] for item in positions) == pytest.approx(
            detail["snapshot"]["unrealized_pnl"]
        )
        for item in positions:
            assert item["mark_price"] > 0 and item["contracts"] > 0
            assert "exit_time" not in item

    async def test_closed_trades_are_listed_latest_first_with_their_costs(
        self, api_client: AsyncClient, traded: dict[str, Any]
    ) -> None:
        body = await get(api_client, "/trades", session_id=traded["id"], limit=3)

        trades = body["data"]
        assert body["meta"] == {
            "total": traded["snapshot"]["closed_positions"],
            "limit": 3,
            "offset": 0,
        }
        assert body["meta"]["total"] > 3 and len(trades) == 3
        assert [item["sequence"] for item in trades] == sorted(
            (item["sequence"] for item in trades), reverse=True
        )
        for item in trades:
            assert item["fees"] > 0
            assert item["net_pnl"] == pytest.approx(
                item["gross_pnl"] - item["fees"] - item["slippage_cost"] - item["funding"]
            )

    async def test_trade_detail_explains_why_it_was_entered(
        self, api_client: AsyncClient, traded: dict[str, Any]
    ) -> None:
        trade = (await get(api_client, "/trades/1", session_id=traded["id"]))["data"]

        assert trade["sequence"] == 1
        assert trade["fills"][0]["kind"] == "entry"
        signal = trade["signal"]
        assert signal["setup_id"] == trade["setup_id"]
        assert signal["action"] in ("buy", "sell")
        assert all(check["passed"] for check in signal["checks"])
        assert signal["setup"]["conditions"]
        assert signal["risk_amount"] > 0 and signal["contracts"] > 0

    async def test_unknown_trade_is_not_found(
        self, api_client: AsyncClient, traded: dict[str, Any]
    ) -> None:
        response = await api_client.get(f"{PAPER}/trades/9999", params={"session_id": traded["id"]})

        assert response.status_code == 404

    async def test_every_setup_is_kept_including_the_ones_that_were_not_traded(
        self, api_client: AsyncClient, traded: dict[str, Any]
    ) -> None:
        everything = await get(api_client, "/signals", session_id=traded["id"], limit=500)
        waited = await get(api_client, "/signals", session_id=traded["id"], action="wait")

        actions = [item["action"] for item in everything["data"]]
        assert everything["meta"]["total"] == len(actions)
        assert {"buy", "sell"} & set(actions), "這段行情應該要有送出進場單的 Setup"
        assert waited["meta"]["total"] == actions.count("wait") > 0
        assert all(item["action"] == "wait" and item["reason"] for item in waited["data"])
        assert "features" not in everything["data"][0]

    async def test_signal_detail_keeps_the_checks_and_features_of_that_moment(
        self, api_client: AsyncClient, traded: dict[str, Any]
    ) -> None:
        waited = (
            await get(api_client, "/signals", session_id=traded["id"], action="wait", limit=1)
        )["data"][0]

        detail = (await get(api_client, f"/signals/{waited['setup_id']}", session_id=traded["id"]))[
            "data"
        ]

        assert detail["reason"] == waited["reason"]
        assert any(not check["passed"] for check in [*detail["checks"], *detail["risk_checks"]])
        assert detail["setup"]["setup_id"] == waited["setup_id"]
        assert detail["features"]

    async def test_unknown_signal_and_unknown_action_are_refused(
        self, api_client: AsyncClient, traded: dict[str, Any]
    ) -> None:
        missing = await api_client.get(
            f"{PAPER}/signals/no-such-setup", params={"session_id": traded["id"]}
        )
        invalid = await api_client.get(f"{PAPER}/signals", params={"action": "hold"})

        assert (missing.status_code, invalid.status_code) == (404, 422)

    async def test_orders_can_be_filtered_by_status(
        self, api_client: AsyncClient, traded: dict[str, Any]
    ) -> None:
        everything = await get(api_client, "/orders", session_id=traded["id"], limit=500)
        filled = await get(api_client, "/orders", session_id=traded["id"], status="filled")

        assert everything["meta"]["total"] == len(everything["data"]) > 0
        assert {item["status"] for item in filled["data"]} == {"filled"}
        assert filled["meta"]["total"] >= traded["snapshot"]["closed_positions"]

    async def test_transactions_add_up_to_the_change_in_balance(
        self, api_client: AsyncClient, traded: dict[str, Any]
    ) -> None:
        body = await get(api_client, "/transactions", session_id=traded["id"], limit=500)

        rows = body["data"]
        assert body["meta"]["total"] == len(rows) > 0
        assert sum(row["amount"] for row in rows) == pytest.approx(traded["balance"] - 10_000.0)
        assert {row["kind"] for row in rows} >= {"entry"}
        assert rows[0]["sequence"] == len(rows)

    async def test_equity_curve_runs_from_the_starting_capital_to_the_current_equity(
        self, api_client: AsyncClient, traded: dict[str, Any]
    ) -> None:
        points = (await get(api_client, "/equity", session_id=traded["id"]))["data"]

        assert datetime.fromisoformat(points[0]["time"]) == STARTED
        assert points[0]["equity"] == 10_000.0
        assert points[-1]["time"] == traded["as_of"]
        assert points[-1]["equity"] == traded["equity"]
        assert max(point["drawdown_pct"] for point in points) == pytest.approx(
            traded["performance"]["max_drawdown_pct"]
        )
        assert len(points) <= 2_100

    async def test_performance_reports_the_account_and_its_statistics_after_costs(
        self, api_client: AsyncClient, traded: dict[str, Any]
    ) -> None:
        report = (await get(api_client, "/performance", session_id=traded["id"]))["data"]

        assert report["session_id"] == traded["id"]
        assert report["costs_included"] is True
        assert report["snapshot"] == traded["snapshot"]
        assert report["metrics"]["trades"] == traded["snapshot"]["closed_positions"]
        assert report["metrics"]["net_profit"] == pytest.approx(traded["balance"] - 10_000.0)
        assert report["is_small_sample"] is (report["metrics"]["trades"] < 30)

    async def test_performance_is_empty_before_the_first_bar_has_been_processed(
        self, api_client: AsyncClient, feed: ReplayFeed
    ) -> None:
        session = await start(api_client)

        report = (await get(api_client, "/performance", session_id=session["id"]))["data"]

        assert (report["as_of"], report["snapshot"], report["metrics"]) == (None, None, None)
        assert report["is_small_sample"] is True

    async def test_latest_session_is_used_when_none_is_named(
        self, api_client: AsyncClient, traded: dict[str, Any]
    ) -> None:
        named = await get(api_client, "/trades", session_id=traded["id"])
        latest = await get(api_client, "/trades")

        assert latest == named

    @pytest.mark.parametrize(
        "path",
        [
            "/positions",
            "/trades",
            "/signals",
            "/orders",
            "/transactions",
            "/equity",
            "/performance",
        ],
    )
    async def test_ledger_reports_when_there_is_no_session(
        self, api_client: AsyncClient, path: str
    ) -> None:
        nothing = await api_client.get(f"{PAPER}{path}")
        unknown = await api_client.get(f"{PAPER}{path}", params={"session_id": str(uuid.uuid4())})

        assert (nothing.status_code, unknown.status_code) == (404, 404)


class TestOptions:
    async def test_options_describe_the_limits_and_that_live_trading_does_not_exist(
        self, api_client: AsyncClient, settings: Settings
    ) -> None:
        options = (await get(api_client, "/options"))["data"]

        assert options["live_trading_enabled"] is False
        assert options["limits"] == {
            "max_running_sessions": settings.paper_max_running_sessions,
            "default_session_days": settings.paper_default_session_days,
            "max_session_days": settings.paper_max_session_days,
            "max_ai_filters": 1,
        }
        assert options["tick_interval_seconds"] == settings.paper_tick_interval_seconds
        assert options["strategy"]["backtest_version"] == BACKTEST_VERSION
        assert options["strategy"]["definitions"]


def test_execution_timeframe_of_the_fixture_is_five_minutes() -> None:
    assert make_backtest_spec().execution.timeframe is M5
