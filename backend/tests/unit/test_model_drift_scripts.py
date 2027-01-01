"""模型漂移的腳本：模型檔的核對、最近的候選，以及每週的執行。"""

import hashlib
import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import numpy as np
import polars as pl
import pytest

from app.modules.llm_evaluation.local_comparison import content_hash
from app.modules.pattern_net_trade import forward_spec
from app.modules.research.catalog import DEVELOPMENT
from app.modules.smc.types import Bar
from app.services.model_drift import latest_report
from scripts import calibrate_model_drift, check_model_drift, forward_candles
from scripts.model_drift_sources import (
    FilterModel,
    NetModel,
    Samples,
    SourceError,
    all_models,
    digest,
)

pytestmark = pytest.mark.unit
NOW = datetime(2026, 12, 30, tzinfo=UTC)
AS_OF = datetime(2026, 12, 28, tzinfo=UTC)
QUARTER = timedelta(minutes=15)


def sha(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def write(path: Path, content: Any) -> None:
    path.write_text(json.dumps(content), encoding="utf-8")


@pytest.fixture
def filter_model(tmp_path: Path) -> FilterModel:
    for name in ("fill", "net_r"):
        (tmp_path / f"{name}.txt").write_text(name, encoding="utf-8")
    plan = {"features": ["a", "b"], "threshold": 0.0}
    rows = [
        {"detected_at": "2024-01-01T00:00:00+00:00", "features": [1, 2], "split": split}
        for split in ("train", "validation")
    ]
    write(tmp_path / "development.json", {"rows": rows})
    write(
        tmp_path / "model.json",
        {
            "plan": plan,
            "plan_sha256": content_hash(plan),
            "weights": {name: sha(name) for name in ("fill", "net_r")},
            "development_sha256": digest(tmp_path / "development.json"),
        },
    )
    return FilterModel("ob", "OB", tmp_path, 26)


@pytest.fixture
def net_model(tmp_path: Path) -> NetModel:
    (tmp_path / "model_1.pt").write_text("net", encoding="utf-8")
    write(
        tmp_path / "manifest.json",
        {
            "fingerprint": forward_spec.fingerprint(),
            "files": {"model_1.pt": sha("net")},
            "started_at": (AS_OF - timedelta(days=1)).timestamp(),
            "validation_events": 94,
        },
    )
    return NetModel("net", "NET", tmp_path, 52)


def trade(opened: datetime, *, is_high: bool) -> dict[str, Any]:
    return {
        "symbol": "BTC-USDT-SWAP",
        "opened_at": opened.timestamp(),
        "side": 1,
        "entry": 1.0,
        "atr": 1.0,
        "score": 0.6,
        "is_high": is_high,
        "recorded_at": opened.timestamp(),
        "closed_at": opened.timestamp() + 60,
        "exit_reason": "stop",
        "exit": 1.0,
        "gross_r": -1.0,
        "net_r": -1.1,
    }


class TestFilterModel:
    def test_only_training_rows_are_the_reference(
        self, filter_model: FilterModel, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(FilterModel, "_predict", lambda _, x: x[:, 0] - 5)
        found = filter_model.training({})
        assert len(found.time) == 1
        assert found.inputs["b"].tolist() == [2] and found.outputs["passed"].tolist() == [0]
        assert filter_model.verify(NOW) == [] and filter_model.performance() is None

    def test_changed_weights_are_refused(self, filter_model: FilterModel) -> None:
        (filter_model.folder / "fill.txt").write_text("other", encoding="utf-8")
        with pytest.raises(SourceError, match=r"fill\.txt"):
            filter_model.verify(NOW)

    def test_performance_comes_from_the_filtered_variant(self, filter_model: FilterModel) -> None:
        metrics = {"trades": 2, "total_r": 1.5}
        write(
            filter_model.folder / "comparison.json",
            {"variants": {"filtered": {"metrics": metrics}}},
        )
        found = filter_model.performance()
        assert found is not None and (found.trades, found.total_r) == (2, 1.5)


class TestNetModel:
    def test_only_signals_after_the_freeze_count(
        self, net_model: NetModel, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        before, after = AS_OF - timedelta(days=2), AS_OF - timedelta(hours=4)
        write(net_model.ledger, [trade(before, is_high=False), trade(after, is_high=True)])
        seen: list[float] = []

        def signals(_: Any, since: float, until: float) -> SimpleNamespace:
            seen.extend((since, until))
            return SimpleNamespace(opened_at=np.array([since + 1]), context=np.ones((1, 4)))

        monkeypatch.setattr("scripts.model_drift_sources.find_signals", signals)
        found = net_model.recent({"x": []}, AS_OF - timedelta(weeks=52), AS_OF)

        assert seen == [net_model.frozen["started_at"], AS_OF.timestamp()]
        assert found.outputs["passed"].tolist() == [1] and len(found.time) == 1
        performance = net_model.performance()
        assert performance is not None
        assert (performance.trades, performance.decision) == (1, "continue")

    def test_a_ledger_nobody_updates_is_a_problem(self, net_model: NetModel) -> None:
        assert "還沒有帳本" in net_model.verify(NOW)[0] and net_model.performance() is None
        write(net_model.ledger, [])
        written = datetime.fromtimestamp(net_model.ledger.stat().st_mtime, UTC)
        assert net_model.verify(written) == []
        assert "沒有更新" in net_model.verify(written + timedelta(days=12))[0]

    def test_changed_rules_are_refused(self, net_model: NetModel) -> None:
        manifest = json.loads(net_model.manifest.read_text(encoding="utf-8"))
        write(net_model.manifest, {**manifest, "fingerprint": "x"})
        with pytest.raises(SourceError, match="規則"):
            net_model.verify(NOW)


class FakeModel:
    key, name, window_weeks = "ob", "OB", 26

    def __init__(self, folder: Path, values: np.ndarray, error: Exception | None = None) -> None:
        self.manifest = folder / "model.json"
        self.manifest.write_text("{}", encoding="utf-8")
        self.values, self.error = values, error

    def verify(self, now: datetime) -> list[str]:
        if self.error:
            raise self.error
        return []

    def _samples(self) -> Samples:
        time = AS_OF.timestamp() - np.arange(len(self.values)) * 86400.0
        constant = np.ones(len(time))
        return Samples(time, {"x": self.values, "same": constant}, {"score": self.values})

    def training(self, bases: Any) -> Samples:
        return self._samples()

    def recent(self, bases: Any, start: datetime, end: datetime) -> Samples:
        return self._samples()

    def performance(self) -> None:
        return None


@pytest.fixture
def weekly(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> FakeModel:
    """用少量模擬算出門檻，再把每週執行的外部資料都換掉。"""
    monkeypatch.setattr(calibrate_model_drift.calibration, "SIMULATIONS", 20)
    monkeypatch.setattr(calibrate_model_drift.calibration.calibrate, "__defaults__", (20,))
    model = FakeModel(tmp_path, np.random.default_rng(4).normal(size=900))
    monkeypatch.setattr(calibrate_model_drift, "all_models", lambda: (model,))
    monkeypatch.setattr(check_model_drift, "all_models", lambda: (model,))
    key, policy = calibrate_model_drift.model_policy(0)
    path = tmp_path / "policy.json"
    write(path, {"version": "1.0.0", "models": {key: policy}})
    monkeypatch.setattr(check_model_drift, "POLICY_FILE", path)
    settings = SimpleNamespace(ml_dir=tmp_path, data_dir=tmp_path)
    monkeypatch.setattr(check_model_drift, "get_settings", lambda: settings)
    monkeypatch.setattr(check_model_drift, "load_development", lambda *_: [])
    monkeypatch.setattr(check_model_drift, "new_candles", lambda *_: [])
    return model


class TestWeeklyRun:
    def test_one_result_a_week(
        self, weekly: FakeModel, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        check_model_drift.main()
        report = latest_report(tmp_path)
        assert report is not None
        assert report.models[0].inputs.status == report.models[0].outputs.status == "stable"
        assert set(report.models[0].inputs.psi) == {"x"}  # 只有一種值的欄位沒有分布可以比
        check_model_drift.main()
        assert "不重算" in capsys.readouterr().out

    def test_a_moved_distribution_names_the_field(self, weekly: FakeModel, tmp_path: Path) -> None:
        weekly.values = np.full(200, 9.0)
        check_model_drift.main()
        report = latest_report(tmp_path)
        assert report is not None
        assert report.models[0].inputs.status == "drifted"
        assert report.models[0].inputs.changed == ["x"]
        assert report.models[0].outside_count == 200

    def test_a_broken_model_is_reported_instead_of_judged(
        self, weekly: FakeModel, tmp_path: Path
    ) -> None:
        weekly.error = SourceError("找不到 fill.txt")
        check_model_drift.main()
        report = latest_report(tmp_path)
        assert report is not None
        assert report.models[0].problems == ["找不到 fill.txt"]
        assert report.models[0].inputs.status == "not_checked"

    def test_missing_candles_leave_no_result(
        self, weekly: FakeModel, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        def gap(*_: Any) -> None:
            raise forward_candles.CandleGapError("有缺漏")

        monkeypatch.setattr(check_model_drift, "new_candles", gap)
        with pytest.raises(SystemExit, match="缺漏"):
            check_model_drift.main()
        assert latest_report(tmp_path) is None


def test_the_committed_policy_covers_every_model() -> None:
    policy = check_model_drift.read_policy()
    assert set(policy) == {model.key for model in all_models()}
    with pytest.raises(SystemExit, match="不能重算"):
        calibrate_model_drift.main()


def test_net_output_policy_uses_an_even_split(
    net_model: NetModel, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(calibrate_model_drift.calibration.calibrate, "__defaults__", (20,))
    time = np.arange(1500) * 86400.0 * 1.5
    found = calibrate_model_drift.net_outputs(net_model, Samples(time, {}, {}), 0.05)
    assert found["references"]["passed"]["counts"] == [47, 47] and found["limit"] > 0


def test_candles_are_extended_without_gaps(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def rows(_: str, start: datetime, end: datetime) -> pl.DataFrame:
        times = [start + i * QUARTER for i in range((end - start) // QUARTER)]
        return pl.DataFrame({"open_time": times, **{n: [1.0] * len(times) for n in "ohlcv"}})

    monkeypatch.setattr(forward_candles, "fetch", rows)
    start = DEVELOPMENT.end
    assert forward_candles.new_candles("X", start, tmp_path) == []
    assert (
        len(forward_candles.new_candles("X", start + timedelta(hours=1, minutes=2), tmp_path)) == 4
    )
    later = forward_candles.new_candles("X", start + timedelta(hours=2, minutes=2), tmp_path)
    assert later[-1] == Bar(start + 7 * QUARTER, start + 8 * QUARTER, 1, 1, 1, 1, 1)
    monkeypatch.setattr(forward_candles, "fetch", lambda *a: rows(*a)[1:])
    with pytest.raises(forward_candles.CandleGapError):
        forward_candles.new_candles("X", start + timedelta(hours=3, minutes=2), tmp_path)
    assert len(pl.read_parquet(tmp_path / "X.parquet")) == 8
