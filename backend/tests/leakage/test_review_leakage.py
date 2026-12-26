"""Agent 看得到的一切都截止於 `as_of`：改掉之後的資料，任何工具的結果都不可以改變。"""

from dataclasses import replace
from datetime import datetime, timedelta
from typing import Any

import pytest

from app.modules.backtesting.types import Invalidation
from app.modules.smc.types import Bar
from app.modules.tool_gateway.catalog import SINGLE_AGENT, build_gateway
from app.modules.tool_gateway.snapshot import record_snapshots
from app.modules.tool_gateway.statistics import matured_samples
from tests.fixtures.agents import RUN_ID, detected, eligible_signals, make_context
from tests.fixtures.dataset_db import BTC


def _spoiled(bar: Bar) -> Bar:
    return replace(bar, open=bar.open * 3, high=bar.high * 4, low=bar.low * 2, close=bar.close * 3)


@pytest.mark.parametrize("position", [5, 60, -1])
def test_snapshots_ignore_everything_after_as_of(position: int) -> None:
    spec, series, _, _ = detected()
    moment = eligible_signals()[position].setup.detected_at
    configs = spec.smc_configs
    original = record_snapshots(BTC, series, configs, [moment])[moment]
    truncated = {
        timeframe: [bar for bar in bars if bar.close_time <= moment]
        for timeframe, bars in series.items()
    }
    spoiled = {
        timeframe: [bar if bar.close_time <= moment else _spoiled(bar) for bar in bars]
        for timeframe, bars in series.items()
    }
    assert record_snapshots(BTC, truncated, configs, [moment])[moment] == original
    assert record_snapshots(BTC, spoiled, configs, [moment])[moment] == original


def test_recording_many_moments_equals_recording_each_alone() -> None:
    spec, series, _, _ = detected()
    moments = [item.setup.detected_at for item in eligible_signals()[:40:8]]
    together = record_snapshots(BTC, series, spec.smc_configs, moments)
    for moment in moments:
        alone = record_snapshots(BTC, series, spec.smc_configs, [moment])
        assert together[moment].snapshot_id == alone[moment].snapshot_id


def _moments(value: Any, key: str = "") -> list[tuple[str, datetime]]:
    if isinstance(value, dict):
        return [found for name, item in value.items() for found in _moments(item, name)]
    if isinstance(value, list | tuple):
        return [found for item in value for found in _moments(item, key)]
    if isinstance(value, str) and len(value) >= 19 and value[4:5] == "-" and "T" in value:
        try:
            return [(key, datetime.fromisoformat(value))]
        except ValueError:
            return []
    return []


def _everything(context: Any) -> list[dict[str, Any]]:
    """一個 Agent 用最寬鬆的參數把所有工具都問一遍。"""
    setup = context.signal.setup
    frames = list(context.snapshot.timeframes)
    calls: list[tuple[str, dict[str, Any]]] = [
        ("get_market_snapshot", {"instrument": BTC, "timeframes": [name], "lookback_bars": 48})
        for name in frames
    ]
    for name in frames:
        scope = {"instrument": BTC, "timeframe": name}
        kinds = ["bos", "choch", "mss", "displacement", "swing"]
        calls.append(("get_structure_events", {**scope, "event_types": kinds, "limit": 30}))
        states = ["intact", "swept", "raided"]
        calls.append(("get_liquidity_events", {**scope, "states": states, "limit": 20}))
    calls += [
        ("get_setups", {"instrument": BTC, "states": ["valid", "rejected"], "limit": 10}),
        ("search_knowledge", {"query": "sweep mss", "top_k": 8}),
        (
            "get_setup_statistics",
            {"setup_type": setup.definition, "direction": "any", "regime": "any"},
        ),
        (
            "risk_preview",
            {"setup_id": setup.setup_id, "entry_plan_id": f"plan-{setup.setup_id}"},
        ),
    ]
    results = []
    for name, arguments in calls:
        # 每個工具都用新的 gateway：預算不影響這個檢查
        result = build_gateway(context, run_id=RUN_ID).call(SINGLE_AGENT, name, arguments)
        assert result.is_ok, (name, result.error)
        results.append(dict(result.data or {}))
    return results


def test_no_tool_result_mentions_a_later_moment() -> None:
    context = make_context()
    # 期限是 Setup 成立當下就知道的，不是未來的資料
    allowed = {"expires_at"}
    late = [
        (key, moment)
        for data in _everything(context)
        for key, moment in _moments(data)
        if key not in allowed and moment > context.as_of
    ]
    assert late == []


def test_later_setups_outcomes_and_invalidations_change_nothing() -> None:
    context = make_context(eligible_signals()[80])
    before = _everything(context)
    known = [item for item in context.signals if item.setup.detected_at <= context.as_of]
    assert len(known) < len(context.signals)
    settled = [
        item
        for item in context.samples
        if item.label and item.label.label_end_time and item.label.label_end_time <= context.as_of
    ]
    assert 0 < len(settled) < len(context.samples)
    assert _everything(replace(context, signals=known, samples=settled)) == before

    setup = context.signal.setup
    later = Invalidation(setup.setup_id, BTC, context.as_of + timedelta(minutes=1), "之後才失效")
    assert _everything(replace(context, invalidations={setup.setup_id: later})) == before


def test_statistics_exclude_setups_that_had_not_resolved_yet() -> None:
    _, _, _, samples = detected()
    pending = next(
        item
        for item in samples
        if item.label
        and item.label.label_end_time
        and item.label.label_end_time > item.setup.detected_at
    )
    name, end = pending.setup.definition, pending.label.label_end_time
    before = matured_samples(samples, end - timedelta(microseconds=1), definition=name)
    assert pending not in before
    assert pending in matured_samples(samples, end, definition=name)
