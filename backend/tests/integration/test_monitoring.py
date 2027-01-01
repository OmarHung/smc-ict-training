"""監控：從資料庫讀出現況、警示的開啟與結案、通知，以及 API。"""

import json
import logging
import uuid
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx
import pytest
from httpx import AsyncClient
from pydantic import SecretStr
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.models import (
    AuditLog,
    FundingRateRecord,
    MarketCandle,
    MonitoringAlert,
    MonitoringCheck,
    ReviewSet,
    StrategyVersion,
    TradingAccount,
    TradingPosition,
)
from app.modules.monitoring.findings import CheckName
from app.schemas.model_drift import ModelDriftReport
from app.services import monitoring_api, monitoring_run
from app.services.model_drift import save_report
from app.services.monitoring_notify import MAX_PER_RUN, NotificationError, notify, send_text
from app.services.monitoring_run import run_monitoring
from app.workers import monitoring_tasks
from tests.conftest import TEST_ADMIN_KEY
from tests.fixtures.observation import new_observation
from tests.fixtures.paper_db import M5, ReplayFeed, at, seed_market, start_session, tick

pytestmark = pytest.mark.integration
ADMIN = {"X-API-Key": TEST_ADMIN_KEY}
MONITORING = "/api/v1/monitoring"
SECRET_URL = "https://hooks.example.com/services/top-secret"


@pytest.fixture(autouse=True)
def no_drift_reports(settings: Settings, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """不讀這台電腦上真正的模型漂移結果。"""
    monkeypatch.setattr(settings, "ml_dir", tmp_path / "none")


def drift_report(as_of: datetime, status: str) -> ModelDriftReport:
    drifted = status == "drifted"
    part = {"status": "stable", "score": 1.0, "limit": 2.0, "changed": [], "psi": {}}
    changes = {"status": status, "score": 3.0, "changed": ["atr_pct"]} if drifted else {}
    model = {
        "key": "ob",
        "name": "OB",
        "window_start": as_of,
        "sample_count": 120,
        "min_samples": 100,
        "outside_count": 0,
        "problems": [],
        "inputs": {**part, **changes},
        "outputs": part,
        "performance": None,
    }
    return ModelDriftReport.model_validate(
        {"policy_version": "1.0.0", "as_of": as_of, "computed_at": as_of, "models": [model]}
    )


def active(session: Session) -> dict[str, MonitoringAlert]:
    rows = session.scalars(select(MonitoringAlert).where(MonitoringAlert.resolved_at.is_(None)))
    return {f"{row.code}:{row.subject_name}": row for row in rows}


def started(session: Session, settings: Settings) -> tuple[TradingAccount, ReplayFeed]:
    """一個處理到 `at(hours=2)` 的帳戶；監控在那一刻之前已經跑過一輪。"""
    _, feed = seed_market(session, settings)
    account = start_session(session)
    account.created_at = at(minutes=2)
    tick(session, account, feed, at(hours=2))
    run_monitoring(session, settings, now=at(hours=2, minutes=1))
    return account, feed


class TestRun:
    def test_a_healthy_account_raises_nothing(
        self, db_session: Session, settings: Settings
    ) -> None:
        started(db_session, settings)

        statuses = run_monitoring(db_session, settings, now=at(hours=2, minutes=6))

        assert statuses == {check.value: "ok" for check in CheckName}
        assert active(db_session) == {}
        counts = {
            row.name: row.subject_count for row in db_session.scalars(select(MonitoringCheck))
        }
        assert counts["paper_accounts"] == counts["strategy_performance"] == 1
        assert counts["market_feed"] >= 2

    def test_opens_once_updates_and_resolves(self, db_session: Session, settings: Settings) -> None:
        account, feed = started(db_session, settings)
        for minutes in (10, 20, 30, 40):  # 行情與處理都停在 02:00，監控照常每一輪都在跑
            run_monitoring(db_session, settings, now=at(hours=2, minutes=minutes))

        found = active(db_session)
        assert {"account_stalled:paper-test", "feed_late:BTC-USDT-SWAP 5m"} <= set(found)
        late = found["feed_late:BTC-USDT-SWAP 5m"]
        assert late.first_seen_at < late.last_seen_at == at(hours=2, minutes=40)

        tick(db_session, account, feed, at(hours=2, minutes=45))
        run_monitoring(db_session, settings, now=at(hours=2, minutes=46))
        assert active(db_session) == {}
        assert late.resolved_at == at(hours=2, minutes=46)

        for minutes in (55, 65, 75):  # 再次發生是新的一筆
            run_monitoring(db_session, settings, now=at(hours=2, minutes=minutes))
        assert active(db_session)["feed_late:BTC-USDT-SWAP 5m"].id != late.id

    def test_the_first_run_after_a_pause_does_not_cry_wolf(
        self, db_session: Session, settings: Settings
    ) -> None:
        started(db_session, settings)
        resumed = at(hours=9)  # 電腦睡了一晚：模擬交易也才剛要開始補資料

        run_monitoring(db_session, settings, now=resumed)
        assert active(db_session) == {}

        run_monitoring(db_session, settings, now=resumed + timedelta(minutes=5))
        assert "account_stalled:paper-test" in active(db_session)

    def test_finds_a_hole_in_the_candles(self, db_session: Session, settings: Settings) -> None:
        started(db_session, settings)
        hole = at(hours=-3)
        db_session.execute(
            delete(MarketCandle).where(
                MarketCandle.open_time == hole, MarketCandle.timeframe == M5.value
            )
        )

        run_monitoring(db_session, settings, now=at(hours=2, minutes=6))

        alert = active(db_session)["feed_gap:BTC-USDT-SWAP 5m"]
        assert (alert.severity, alert.details) == ("warning", {"missing": 1})

    def test_late_funding(self, db_session: Session, settings: Settings) -> None:
        started(db_session, settings)
        latest = db_session.scalars(
            select(FundingRateRecord).order_by(FundingRateRecord.funding_time.desc())
        ).first()
        assert latest is not None
        db_session.delete(latest)

        run_monitoring(db_session, settings, now=at(hours=2, minutes=6))

        assert "feed_late:BTC-USDT-SWAP 資金費率" in active(db_session)

    def test_performance_reads_trades_and_the_limit_of_the_strategy(
        self, db_session: Session, settings: Settings
    ) -> None:
        account, _ = started(db_session, settings)
        db_session.execute(delete(TradingPosition).where(TradingPosition.account_id == account.id))
        db_session.add_all(losing_trade(account, number) for number in range(1, 41))
        account.snapshot = {**(account.snapshot or {}), "risk": {"drawdown_pct": 19.0}}
        db_session.flush()

        run_monitoring(db_session, settings, now=at(hours=2, minutes=6))

        found = active(db_session)
        assert found["review_failed:paper-test"].details == {"trades": 40, "mean_r": -1.0}
        assert found["drawdown_high:paper-test"].severity == "warning"
        assert account.status == "running"  # 只提醒，不停止帳戶

    def test_failed_observation_and_unusable_strategy(
        self, db_session: Session, settings: Settings
    ) -> None:
        account, _ = started(db_session, settings)
        observation = new_observation(db_session, account)
        record = db_session.get(ReviewSet, observation.id)
        assert record is not None
        record.status, record.finished_at = "failed", at(hours=2)
        version = db_session.get(StrategyVersion, account.strategy_version_id)
        assert version is not None
        version.spec = {**version.spec, "versions": {"rule": "0"}}
        db_session.flush()

        statuses = run_monitoring(db_session, settings, now=at(hours=2, minutes=6))

        assert [row.code for row in active(db_session).values()] == ["observation_failed"]
        assert statuses["market_feed"] == "ok"

    def test_a_broken_check_keeps_its_alerts_and_does_not_stop_the_others(
        self, db_session: Session, settings: Settings, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        account, _ = started(db_session, settings)
        account.status, account.stopped_at = "failed", at(hours=2)
        run_monitoring(db_session, settings, now=at(hours=2, minutes=6))
        assert len(active(db_session)) == 1

        def broken(*_: object) -> Any:
            raise RuntimeError("boom")

        checks = {**monitoring_run.CHECKS, CheckName.PAPER_ACCOUNTS: broken}
        monkeypatch.setattr(monitoring_run, "CHECKS", checks)
        statuses = run_monitoring(db_session, settings, now=at(hours=2, minutes=11))

        assert statuses["paper_accounts"] == "error"
        assert statuses["market_feed"] == "ok"
        assert len(active(db_session)) == 1


def losing_trade(account: TradingAccount, number: int) -> TradingPosition:
    moment = at(minutes=number)
    return TradingPosition(
        account_id=account.id,
        setup_id=f"s{number}",
        symbol="BTC-USDT-SWAP",
        definition="d",
        model="m",
        timeframe="5m",
        direction="long",
        status="closed",
        sequence=number,
        detected_at=moment,
        entry_time=moment,
        entry_price=100,
        initial_contracts=1,
        contracts=0,
        notional=100,
        initial_stop_loss=99,
        stop_loss=99,
        take_profit=101,
        initial_risk=1,
        fees=0,
        funding=0,
        exit_time=moment,
        r_net=-1.0,
        sessions=[],
        scores={},
        fills=[],
        notes=[],
    )


def alert(session: Session, **changes: Any) -> MonitoringAlert:
    values: dict[str, Any] = {
        "id": uuid.uuid4(),
        "check_name": "paper_accounts",
        "code": f"code-{uuid.uuid4().hex[:8]}",
        "severity": "critical",
        "subject_type": "paper_account",
        "subject_id": "a1",
        "subject_name": "forward",
        "message": "帳戶停住了",
        "details": {},
        "first_seen_at": at(),
        "last_seen_at": at(),
        **changes,
    }
    row = MonitoringAlert(**values)
    session.add(row)
    session.commit()
    return row


def with_webhook(settings: Settings) -> Settings:
    return settings.model_copy(update={"alert_webhook_url": SecretStr(SECRET_URL)})


def client_that(answer: Callable[[httpx.Request], httpx.Response]) -> httpx.Client:
    return httpx.Client(transport=httpx.MockTransport(answer))


class TestNotify:
    def test_tells_once_about_the_problem_and_once_about_the_recovery(
        self, db_session: Session, settings: Settings
    ) -> None:
        sent: list[str] = []

        def answer(request: httpx.Request) -> httpx.Response:
            body = json.loads(request.content)
            assert body["text"] == body["content"] and body["allowed_mentions"] == {"parse": []}
            sent.append(body["text"])
            return httpx.Response(200)

        used, client = with_webhook(settings), client_that(answer)
        row = alert(db_session)
        alert(db_session, resolved_at=at())  # 還沒通知就恢復的：不用再打擾
        assert [notify(db_session, used, client=client) for _ in range(2)] == [1, 0]
        row.resolved_at = at(hours=1)
        assert [notify(db_session, used, client=client) for _ in range(2)] == [1, 0]

        assert sent == ["[需要處理] 帳戶停住了", "[已恢復] 帳戶停住了"]

    def test_retries_later_and_never_logs_the_url(
        self, db_session: Session, settings: Settings, caplog: pytest.LogCaptureFixture
    ) -> None:
        caplog.set_level(logging.INFO)
        row = alert(db_session)
        used = with_webhook(settings)

        def refuse(request: httpx.Request) -> httpx.Response:
            raise httpx.ConnectError(f"cannot reach {request.url}")

        assert notify(db_session, used, client=client_that(refuse)) == 0
        assert notify(db_session, used, client=client_that(lambda _: httpx.Response(302))) == 0
        assert row.notified_at is None
        assert notify(db_session, used, client=client_that(lambda _: httpx.Response(204))) == 1
        assert "下一輪再試" in caplog.text
        assert "top-secret" not in caplog.text

    def test_limits_one_run_and_does_nothing_when_not_configured(
        self, db_session: Session, settings: Settings
    ) -> None:
        for _ in range(MAX_PER_RUN + 2):
            alert(db_session)
        client = client_that(lambda _: httpx.Response(200))

        assert notify(db_session, settings, client=client) == 0
        assert notify(db_session, with_webhook(settings), client=client) == MAX_PER_RUN
        with pytest.raises(NotificationError, match="沒有設定"):
            send_text(settings, "x")


class TestModelDrift:
    def test_alerts_open_and_resolve_with_the_weekly_report(
        self, db_session: Session, settings: Settings, tmp_path: Path
    ) -> None:
        local = settings.model_copy(update={"ml_dir": tmp_path})
        now = datetime(2026, 12, 29, tzinfo=UTC)
        week = datetime(2026, 12, 28, tzinfo=UTC)
        save_report(tmp_path, drift_report(week, "drifted"))
        run_monitoring(db_session, local, now=now)
        assert set(active(db_session)) == {"model_input_drift:OB"}

        save_report(tmp_path, drift_report(week + timedelta(days=7), "stable"))
        run_monitoring(db_session, local, now=now + timedelta(days=7))
        assert active(db_session) == {}

    def test_an_unreadable_report_is_a_failed_check(
        self, db_session: Session, settings: Settings, tmp_path: Path
    ) -> None:
        path = save_report(tmp_path, drift_report(datetime(2026, 12, 28, tzinfo=UTC), "stable"))
        path.write_text("{", encoding="utf-8")
        local = settings.model_copy(update={"ml_dir": tmp_path})
        assert run_monitoring(db_session, local)["model_drift"] == "error"

    async def test_api_returns_the_latest_report(
        self, api_client: AsyncClient, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        report = drift_report(datetime(2026, 12, 28, tzinfo=UTC), "stable")
        monkeypatch.setattr(monitoring_api, "latest_report", lambda _: report)
        data = (await api_client.get(f"{MONITORING}/models")).json()["data"]
        assert data["models"][0]["inputs"]["status"] == "stable"
        monkeypatch.setattr(monitoring_api, "latest_report", lambda _: None)
        assert (await api_client.get(f"{MONITORING}/models")).json()["data"] is None


class TestApi:
    async def test_no_run_yet_is_stale_not_healthy(self, api_client: AsyncClient) -> None:
        data = (await api_client.get(MONITORING)).json()["data"]

        assert data["is_stale"] is True and data["checked_at"] is None
        assert (data["alerts"], data["notifications_enabled"]) == ([], False)

    async def test_overview_acknowledge_and_history(
        self, api_client: AsyncClient, async_db: AsyncSession, settings: Settings
    ) -> None:
        def seed(session: Session) -> str:
            run_monitoring(session, settings)
            alert(session, severity="warning")
            alert(session, message="舊的", resolved_at=at())
            return str(alert(session).id)

        alert_id = await async_db.run_sync(seed)
        overview = (await api_client.get(MONITORING)).json()["data"]
        assert overview["is_stale"] is False
        assert [check["name"] for check in overview["checks"]] == [item.value for item in CheckName]
        assert [item["severity"] for item in overview["alerts"]] == ["critical", "warning"]
        assert overview["unacknowledged_count"] == 2

        path = f"{MONITORING}/alerts/{alert_id}/acknowledge"
        assert (await api_client.post(path)).status_code == 401
        first = (await api_client.post(path, headers=ADMIN)).json()["data"]
        second = (await api_client.post(path, headers=ADMIN)).json()["data"]
        assert first["acknowledged_at"] == second["acknowledged_at"] is not None
        actions = await async_db.scalars(
            select(AuditLog.action).where(AuditLog.target_id == alert_id)
        )
        assert list(actions) == ["monitoring.alert.acknowledge"]
        assert (await api_client.get(MONITORING)).json()["data"]["unacknowledged_count"] == 1

        resolved = (await api_client.get(f"{MONITORING}/alerts/resolved")).json()
        assert [item["message"] for item in resolved["data"]] == ["舊的"]
        assert resolved["meta"]["total"] == 1

    async def test_goes_stale_when_the_scheduler_stops(
        self, api_client: AsyncClient, async_db: AsyncSession, settings: Settings
    ) -> None:
        old = datetime.now(UTC) - timedelta(seconds=4 * settings.monitoring_interval_seconds)
        await async_db.run_sync(lambda session: run_monitoring(session, settings, now=old))

        assert (await api_client.get(MONITORING)).json()["data"]["is_stale"] is True

    async def test_unknown_alert(self, api_client: AsyncClient) -> None:
        path = f"{MONITORING}/alerts/{uuid.uuid4()}/acknowledge"
        assert (await api_client.post(path, headers=ADMIN)).status_code == 404

    async def test_test_notification(
        self, api_client: AsyncClient, settings: Settings, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        path = f"{MONITORING}/test-notification"
        assert (await api_client.post(path, headers=ADMIN)).status_code == 409

        app = api_client._transport.app  # type: ignore[attr-defined]
        app.dependency_overrides[get_settings] = lambda: with_webhook(settings)
        sent: list[str] = []
        monkeypatch.setattr(monitoring_api, "send_text", lambda _, text: sent.append(text))
        assert (await api_client.post(path)).status_code == 401
        assert (await api_client.post(path, headers=ADMIN)).json()["data"] == {"sent": True}
        assert len(sent) == 1

        def fail(*_: object) -> None:
            raise NotificationError("通知沒有送出：對方回應 HTTP 404")

        monkeypatch.setattr(monitoring_api, "send_text", fail)
        response = await api_client.post(path, headers=ADMIN)
        assert (response.status_code, response.json()["error"]["code"]) == (
            502,
            "NOTIFICATION_FAILED",
        )
        assert "top-secret" not in (await api_client.get(MONITORING)).text


def test_the_task_runs_and_closes_its_session(
    db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(monitoring_tasks, "get_session_factory", lambda: lambda: db_session)

    result = monitoring_tasks.monitor_task()

    assert set(result["checks"]) == {check.value for check in CheckName}
    assert result["notified"] == 0


def test_two_workers_do_not_run_at_the_same_time(db_session: Session, settings: Settings) -> None:
    with monitoring_run.advisory_lock(db_session, monitoring_run.LOCK_KEY):
        assert run_monitoring(db_session, settings) == {}
