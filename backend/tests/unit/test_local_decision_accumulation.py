from dataclasses import replace
from datetime import timedelta
from types import SimpleNamespace

import pytest

from app.modules.backtesting.spec_io import spec_from_dict
from app.modules.backtesting.types import ExitReason
from app.modules.llm_evaluation.comparison import MIN_SETUPS
from scripts import accumulate_local_decision as follow
from scripts import backtest_local_decision as replay
from tests.fixtures.backtests import make_spec


def _seed():
    start = replay.DEVELOPMENT_END
    return make_spec(start=start.isoformat(), end=(start + timedelta(days=5)).isoformat())


def test_sample_gate_does_not_count_end_of_backtest_liquidation(monkeypatch, tmp_path):
    trades = [SimpleNamespace(exit_reason=ExitReason.TAKE_PROFIT)] * (MIN_SETUPS - 1)
    trades.append(SimpleNamespace(exit_reason=ExitReason.END_OF_BACKTEST))
    monkeypatch.setattr(replay, "_market_sources", lambda archive: [])
    monkeypatch.setattr(replay, "simulate", lambda *args: SimpleNamespace(trades=trades))

    def unexpected_runtime(*args):
        pytest.fail("Below the sample floor, no model should be loaded")

    monkeypatch.setattr(replay, "_candidates", unexpected_runtime)
    report = tmp_path / "comparison.json"
    progress = replay._run({"spec": _seed().to_dict()}, {}, report, minimum_closed=MIN_SETUPS)
    assert progress["natural_rule_trades"] == MIN_SETUPS - 1
    assert not progress["report_complete"]
    assert not report.exists()


def test_frozen_cutoff_resumes_after_inference_failure(monkeypatch, tmp_path):
    spec = _seed()
    seed = {"spec": spec.to_dict()}
    baseline = {"plan_sha256": "test"}
    cutoff = spec.end + timedelta(days=1)
    downloaded = []

    def extend(archive, end):
        downloaded.append(end)
        return {"spec": replace(spec_from_dict(archive["spec"]), end=end).to_dict()}

    def interrupted(archive, baseline, output, *, minimum_closed, on_ready):
        assert minimum_closed == MIN_SETUPS
        on_ready()
        raise RuntimeError("Local inference interrupted")

    def finished(archive, baseline, output, *, minimum_closed, on_ready):
        assert spec_from_dict(archive["spec"]).end == cutoff
        assert minimum_closed == MIN_SETUPS
        return {
            "report_complete": True,
            "natural_rule_trades": MIN_SETUPS,
            "common_trades": MIN_SETUPS,
        }

    monkeypatch.setattr(follow, "_extend", extend)
    monkeypatch.setattr(follow, "_run", interrupted)
    with pytest.raises(RuntimeError, match="interrupted"):
        follow._update(seed, baseline, tmp_path, cutoff)

    monkeypatch.setattr(follow, "_run", finished)
    follow._update(seed, baseline, tmp_path, cutoff + timedelta(days=1))
    state = replay._read(tmp_path / "status.json")
    assert state["done"] and state["end"] == cutoff.isoformat()
    assert downloaded == [cutoff]
