"""模型漂移：分布的比較、門檻的模擬、結果的存取與警示。"""

from datetime import UTC, datetime, timedelta
from pathlib import Path

import numpy as np
import pytest

from app.modules.monitoring import drift_calibration as calibration
from app.modules.monitoring.model_drift import (
    DriftStatus,
    Reference,
    bin_counts,
    bin_edges,
    compare,
    missing_count,
    outside_count,
    psi,
)
from app.schemas.model_drift import DriftPart, ModelDrift, ModelDriftReport
from app.services.model_drift import (
    ModelDriftError,
    latest_report,
    report_findings,
    report_folder,
    save_report,
)

pytestmark = pytest.mark.unit
AS_OF = datetime(2026, 12, 28, tzinfo=UTC)
RNG = np.random.default_rng(7)
TRAIN = RNG.normal(size=1000)


def reference(values: np.ndarray, scale: float = 0.1) -> Reference:
    edges = bin_edges(values)
    counts = tuple(bin_counts(values, edges).tolist())
    return Reference(edges, counts, scale, float(values.min()), float(values.max()))


class TestCompare:
    def test_bins_follow_the_training_data(self) -> None:
        assert bin_counts(TRAIN, bin_edges(TRAIN)).tolist() == [200] * 5
        flags = np.array([0.0, 1.0, 1.0])
        assert bin_edges(flags) == (0.5,)
        assert bin_counts(flags, (0.5,)).tolist() == [1, 2]
        assert bin_edges(np.ones(5)) == ()

    def test_psi_is_zero_for_the_same_shares_and_finite_for_empty_bins(self) -> None:
        assert psi(np.array([50, 50]), np.array([50, 50])) == pytest.approx(0)
        assert 0 < psi(np.array([100, 0]), np.array([0, 100])) < np.inf

    def test_a_shift_is_reported_and_the_same_distribution_is_not(self) -> None:
        references = {"x": reference(TRAIN)}
        same = compare(references, {"x": RNG.normal(size=300)}, 2)
        moved = compare(references, {"x": RNG.normal(1.5, size=300)}, 2)

        assert same.status is DriftStatus.STABLE
        assert moved.status is DriftStatus.DRIFTED and moved.score > 2

    def test_too_few_samples_are_never_judged(self) -> None:
        references = {"x": reference(TRAIN)}
        found = compare(references, {"x": np.full(99, 9.0)}, 2)
        assert (found.status, found.score) == (DriftStatus.INSUFFICIENT, None)
        assert compare(references, {"x": np.empty(0)}, 2).sample_count == 0
        missing = compare(references, {"x": np.full(200, np.nan)}, 2)
        assert missing.status is DriftStatus.INSUFFICIENT

    def test_missing_and_out_of_range_rows_are_counted_once(self) -> None:
        recent = {"a": np.array([0.0, np.nan, 99.0]), "b": np.array([0.0, np.nan, 99.0])}
        both = {name: reference(TRAIN) for name in recent}
        assert (missing_count(recent), outside_count(both, recent)) == (1, 1)


class TestCalibration:
    def test_weeks_come_in_consecutive_blocks(self) -> None:
        weeks = calibration.sample_weeks(np.random.default_rng(1), 50, 30)
        assert len(weeks) == 30
        assert set(np.diff(weeks[: calibration.BLOCK_WEEKS]) % 50) == {1}

    def test_false_alarms_stay_near_the_target(self) -> None:
        weekly = np.random.default_rng(2).poisson(3, size=(200, 5))
        draw = calibration.block_draw(weekly, 26)
        found = calibration.calibrate(draw, [("x", slice(0, 5))], 26, 0.05, simulations=300)
        rng, alarms = np.random.default_rng(99), 0
        for _ in range(300):
            old, weeks = draw(rng)
            recent = calibration._windows(weeks, 26)
            alarms += bool((psi(old, recent) / found.scales["x"]).max() > found.limit)
        assert alarms / 300 < 0.12

    def test_share_draw_keeps_the_weekly_totals(self) -> None:
        events = np.full(30, 4)
        old, weeks = calibration.share_draw(events, 94, 0.5, 52)(np.random.default_rng(3))
        assert old.sum() == 94
        assert weeks.shape == (52 + calibration.LOOKS - 1, 2)
        assert set(weeks.sum(axis=1)) == {4}

    def test_never_enough_samples_is_an_error(self) -> None:
        draw = calibration.block_draw(np.ones((30, 2), dtype=np.int64), 26)
        with pytest.raises(ValueError, match="太少"):
            calibration.calibrate(draw, [("x", slice(0, 2))], 26, 0.05, simulations=3)


def part(status: str = "stable", score: float | None = 0.5) -> DriftPart:
    return DriftPart(
        status=status, score=score, limit=2.0, changed=["atr_pct"] if score == 3 else [], psi={}
    )


def report(as_of: datetime = AS_OF, **changes: object) -> ModelDriftReport:
    values = {
        "key": "ob",
        "name": "OB 篩選",
        "window_start": as_of - timedelta(weeks=26),
        "sample_count": 120,
        "min_samples": 100,
        "outside_count": 0,
        "problems": [],
        "inputs": part(),
        "outputs": part(),
        "performance": None,
        **changes,
    }
    model = ModelDrift.model_validate(values)
    return ModelDriftReport(policy_version="1.0.0", as_of=as_of, computed_at=as_of, models=[model])


class TestReports:
    def test_the_latest_week_is_read_and_nothing_is_overwritten(self, tmp_path: Path) -> None:
        assert latest_report(tmp_path) is None
        save_report(tmp_path, report(AS_OF - timedelta(weeks=1)))
        save_report(tmp_path, report())

        assert latest_report(tmp_path) == report()
        with pytest.raises(FileExistsError):
            save_report(tmp_path, report(sample_count=1))
        assert latest_report(tmp_path) == report()
        assert not list(report_folder(tmp_path).glob("*.tmp"))

    def test_a_broken_file_is_an_error_not_an_empty_result(self, tmp_path: Path) -> None:
        path = save_report(tmp_path, report())
        path.write_text("{", encoding="utf-8")
        with pytest.raises(ModelDriftError, match="2026-12-28"):
            latest_report(tmp_path)

    def test_findings(self) -> None:
        now = AS_OF + timedelta(days=3)
        assert report_findings(report(), now) == []
        drifted = report(
            inputs=part("drifted", 3), outputs=part("drifted", 3), problems=["檔案不見了"]
        )
        found = report_findings(drifted, now)
        assert [(item.code, item.severity.value) for item in found] == [
            ("model_integrity", "critical"),
            ("model_input_drift", "warning"),
            ("model_output_drift", "warning"),
        ]
        assert "atr_pct" in found[1].message and "不代表模型已經失效" in found[1].message
        late = report_findings(report(), AS_OF + timedelta(days=12))
        assert [item.code for item in late] == ["model_drift_stale"]
