"""型態準度的判斷：標準、每週一次、提醒的內容。"""

from dataclasses import replace
from datetime import UTC, datetime, timedelta

import pytest

from app.modules.monitoring.pattern_health import (
    BASELINE_RULE_VERSION,
    BASELINES,
    STALE_AFTER,
    HealthStatus,
    baseline_of,
    is_ready,
    judge,
    stale_finding,
    standard_error,
    week_of,
    worse_finding,
)
from app.modules.pattern_study.scoring import Effect
from app.modules.research.catalog import PATTERNS
from app.modules.smc.config import RULE_VERSION

BASE = replace(BASELINES[0], difference=0.10, error=0.02)
MONDAY = datetime(2026, 12, 21, tzinfo=UTC)


def effect(difference: float, half_width: float = 0.04, count: int = 400) -> Effect:
    return Effect(
        count,
        0.5 + difference,
        0.5,
        difference,
        difference - half_width,
        difference + half_width,
        0,
    )


def test_the_baselines_belong_to_the_current_rules() -> None:
    """規則引擎改版時這裡會失敗：先用 calibrate_pattern_health 重算基準，再更新版本。"""
    assert BASELINE_RULE_VERSION == RULE_VERSION
    assert {item.pattern for item in BASELINES} <= PATTERNS.keys()
    assert len({item.key for item in BASELINES}) == len(BASELINES)


@pytest.mark.parametrize(
    ("recent", "status"),
    [
        (effect(0.09), HealthStatus.HOLDING),
        (effect(0.03), HealthStatus.UNCLEAR),
        (effect(-0.01), HealthStatus.WORSE),
        # 仍然比隨機好，但和當初相差太多：以變差為準
        (effect(0.012, half_width=0.01), HealthStatus.WORSE),
        # 差距很大但樣本少，分不出來
        (effect(-0.01, half_width=0.2), HealthStatus.UNCLEAR),
        (effect(-0.5, count=29), HealthStatus.INSUFFICIENT),
        (replace(effect(-0.5), low=None, high=None), HealthStatus.INSUFFICIENT),
        (None, HealthStatus.INSUFFICIENT),
    ],
)
def test_statuses(recent: Effect | None, status: HealthStatus) -> None:
    health = judge(BASE, recent)
    assert health.status is status
    assert (health.z_score is None) == (status is HealthStatus.INSUFFICIENT)


def test_an_interval_without_width_has_no_error() -> None:
    assert standard_error(effect(0.1, half_width=0.0)) is None


def test_one_result_per_week() -> None:
    assert week_of(MONDAY) == MONDAY
    assert week_of(MONDAY + timedelta(days=6, hours=23)) == MONDAY
    assert week_of(MONDAY - timedelta(seconds=1)) == MONDAY - timedelta(days=7)


def test_waits_until_every_series_has_arrived() -> None:
    late = MONDAY - timedelta(minutes=5)
    assert is_ready([MONDAY, MONDAY], MONDAY)
    assert not is_ready([MONDAY, late], MONDAY)
    assert not is_ready([MONDAY, None], MONDAY)
    assert not is_ready([], MONDAY)


def test_findings_explain_themselves() -> None:
    worse = worse_finding(BASE, -0.021, -3.4)
    assert "-2.1" in worse.message and "+10.0" in worse.message
    assert worse.subject_id == "1H:displacement"
    assert stale_finding(MONDAY, MONDAY + STALE_AFTER) is None
    stale = stale_finding(MONDAY, MONDAY + STALE_AFTER + timedelta(minutes=1))
    assert stale is not None and "2026-12-21" in stale.message


def test_unknown_patterns_have_no_baseline() -> None:
    assert baseline_of("displacement", "1H") is BASELINES[0]
    assert baseline_of("displacement", "1D") is None
