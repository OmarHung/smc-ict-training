"""每週型態準度：行情怎麼接起來、一週只算一次、監控與 API 讀到什麼。"""

from collections.abc import Sequence
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.timeframes import Timeframe
from app.models import MonitoringAlert, PatternHealthResult
from app.modules.monitoring.pattern_health import BASELINES, POLICY_VERSION, week_of
from app.modules.research.catalog import DEVELOPMENT
from app.modules.smc.types import Bar
from app.repositories.market_data import find_symbol
from app.services import pattern_health
from app.services.bootstrap import ensure_reference_data
from app.services.monitoring_run import run_monitoring
from app.services.pattern_health import update_pattern_health
from app.services.research_data import ResearchDataError
from app.workers import pattern_health_tasks
from tests.fixtures.analysis import store_bars
from tests.unit.test_pattern_study import random_walk

pytestmark = pytest.mark.integration
SYMBOLS = [symbol for symbol, _ in DEVELOPMENT.digests]
M5 = timedelta(minutes=5)
LIVE_DAYS = 2
WALK = random_walk(24_000)
AS_OF = week_of(WALK[-1].close_time)
NOW = AS_OF + timedelta(hours=3)
FILE_END = AS_OF - timedelta(days=LIVE_DAYS)


def five_minutes(bars: Sequence[Bar]) -> list[Bar]:
    """把每根 15 分鐘 K 線拆成三根，合併之後與原本相同。"""
    parts = []
    for bar in bars:
        for index in range(3):
            opened = bar.open_time + index * M5
            start, close = (bar.open if index == 0 else bar.close), bar.close
            high, low = (bar.high, bar.low) if index == 0 else (close, close)
            parts.append(Bar(opened, opened + M5, start, high, low, close, bar.volume / 3))
    return parts


@pytest.fixture
def market(monkeypatch: pytest.MonkeyPatch) -> None:
    fixed = [bar for bar in WALK if bar.close_time <= FILE_END]
    monkeypatch.setattr(pattern_health, "load_development", lambda *_: fixed)


def add_live_bars(session: Session, settings: Settings, until: datetime = AS_OF) -> None:
    ensure_reference_data(session, settings)
    recent = [bar for bar in WALK if bar.open_time >= FILE_END and bar.close_time <= until]
    for name in SYMBOLS:
        symbol = find_symbol(session, "okx", name)
        assert symbol is not None
        store_bars(session, symbol.id, five_minutes(recent), timeframe=Timeframe.M5)
    session.commit()


def rows(session: Session) -> list[PatternHealthResult]:
    return list(session.scalars(select(PatternHealthResult)))


def result(status: str, as_of: datetime, **changes: Any) -> PatternHealthResult:
    fields: dict[str, Any] = {
        "as_of": as_of,
        "pattern": "displacement",
        "timeframe": "4H",
        "policy_version": POLICY_VERSION,
        "window_start": as_of - timedelta(days=730),
        "status": status,
        "event_count": 400,
        "hit_rate": 0.48,
        "expected_rate": 0.5,
        "difference": -0.02,
        "low": -0.07,
        "high": 0.03,
        "baseline_difference": 0.0841,
        "z_score": -3.3,
    }
    return PatternHealthResult(**{**fields, **changes})


@pytest.mark.usefixtures("market")
class TestUpdate:
    def test_calculates_every_pattern_once_a_week(
        self, db_session: Session, settings: Settings, tmp_path: Path
    ) -> None:
        add_live_bars(db_session, settings)

        assert update_pattern_health(db_session, tmp_path, now=NOW) == len(BASELINES)
        assert update_pattern_health(db_session, tmp_path, now=NOW + timedelta(days=1)) == 0

        found = rows(db_session)
        assert {(row.pattern, row.timeframe) for row in found} == {
            (item.pattern, item.timeframe.value) for item in BASELINES
        }
        assert {row.as_of for row in found} == {AS_OF}
        hourly = next(row for row in found if row.timeframe == "1H")
        assert hourly.event_count > 100 and hourly.z_score is not None

    def test_waits_for_the_market_data(
        self, db_session: Session, settings: Settings, tmp_path: Path
    ) -> None:
        assert update_pattern_health(db_session, tmp_path, now=NOW) == 0  # 標的還沒有建立
        add_live_bars(db_session, settings, until=AS_OF - timedelta(hours=1))
        assert update_pattern_health(db_session, tmp_path, now=NOW) == 0
        assert rows(db_session) == []

    def test_joins_the_file_and_the_database_without_a_seam(
        self, db_session: Session, settings: Settings, tmp_path: Path
    ) -> None:
        add_live_bars(db_session, settings)
        joined = pattern_health._load(db_session, tmp_path, SYMBOLS[0], "", AS_OF)
        expected = [bar for bar in WALK if bar.close_time <= AS_OF]
        assert [bar.open_time for bar in joined] == [bar.open_time for bar in expected]
        assert joined[-1].high == pytest.approx(expected[-1].high)
        assert joined[-1].close == pytest.approx(expected[-1].close)

    def test_only_one_worker_calculates(self, db_session: Session, tmp_path: Path) -> None:
        with pattern_health.advisory_lock(db_session, pattern_health.LOCK_KEY):
            assert update_pattern_health(db_session, tmp_path, now=NOW) == 0


class TestMonitoring:
    def alerts(self, session: Session) -> dict[str, MonitoringAlert]:
        found = session.scalars(
            select(MonitoringAlert).where(
                MonitoringAlert.check_name == "pattern_health",
                MonitoringAlert.resolved_at.is_(None),
            )
        )
        return {row.code: row for row in found}

    def test_warns_until_it_recovers(self, db_session: Session, settings: Settings) -> None:
        db_session.add(result("worse", AS_OF))
        db_session.add(result("unclear", AS_OF, timeframe="1H"))
        run_monitoring(db_session, settings, now=NOW)
        assert set(self.alerts(db_session)) == {"pattern_worse"}

        later = AS_OF + timedelta(days=7)
        db_session.add(result("holding", later))
        run_monitoring(db_session, settings, now=later + timedelta(hours=1))
        assert self.alerts(db_session) == {}

        run_monitoring(db_session, settings, now=later + timedelta(days=12))
        assert set(self.alerts(db_session)) == {"pattern_health_stale"}

    def test_results_of_an_older_policy_are_ignored(
        self, db_session: Session, settings: Settings
    ) -> None:
        db_session.add(result("worse", AS_OF, policy_version="0"))
        run_monitoring(db_session, settings, now=NOW)
        assert self.alerts(db_session) == {}

    async def test_the_api_lists_the_latest_week(
        self, api_client: AsyncClient, async_db: AsyncSession
    ) -> None:
        path = "/api/v1/monitoring/patterns"
        assert (await api_client.get(path)).json()["data"] == []
        async_db.add_all([result("holding", AS_OF - timedelta(days=7)), result("worse", AS_OF)])
        await async_db.commit()

        [item] = (await api_client.get(path)).json()["data"]

        assert (item["status"], item["label"]) == ("worse", "Displacement 後延續")
        assert item["baseline_difference"] == 0.0841


def test_the_task_reports_missing_files_instead_of_failing(
    db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(pattern_health_tasks, "get_session_factory", lambda: lambda: db_session)
    monkeypatch.setattr(pattern_health_tasks, "update_pattern_health", lambda *_: 3)
    assert pattern_health_tasks.pattern_health_task() == {"written": 3}

    def missing(*_: object) -> int:
        raise ResearchDataError("找不到研究資料")

    monkeypatch.setattr(pattern_health_tasks, "update_pattern_health", missing)
    assert pattern_health_tasks.pattern_health_task() == {"written": 0}
