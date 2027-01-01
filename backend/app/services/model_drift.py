"""模型漂移的每週結果：存檔與讀取。計算在 `scripts/check_model_drift.py`，因為模型檔在主機上。"""

import os
from datetime import datetime
from pathlib import Path

from pydantic import ValidationError

from app.core.errors import AppError
from app.modules.monitoring.findings import Finding
from app.modules.monitoring.model_drift import (
    POLICY_VERSION,
    drift_finding,
    integrity_finding,
    stale_finding,
)
from app.schemas.model_drift import DriftPart, ModelDrift, ModelDriftReport


class ModelDriftError(AppError):
    def __init__(self, name: str) -> None:
        super().__init__(
            "MODEL_DRIFT_UNREADABLE", f"模型漂移的結果 {name} 讀不出來", status_code=500
        )


def report_folder(ml_dir: Path) -> Path:
    return ml_dir / "experiments" / "model_drift" / POLICY_VERSION


def report_path(ml_dir: Path, as_of: datetime) -> Path:
    return report_folder(ml_dir) / f"{as_of:%Y-%m-%d}.json"


def save_report(ml_dir: Path, report: ModelDriftReport) -> Path:
    """已經有同一週的結果時拒絕，不覆蓋。"""
    path = report_path(ml_dir, report.as_of)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(f".{os.getpid()}.tmp")
    temporary.write_text(report.model_dump_json(indent=2), encoding="utf-8")
    try:
        os.link(temporary, path)  # 目標已經存在時會失敗，讀取的一方也不會看到寫到一半的檔案
    finally:
        temporary.unlink()
    return path


def latest_report(ml_dir: Path) -> ModelDriftReport | None:
    """最近一週的結果；從來沒有算過時是 None。"""
    paths = sorted(report_folder(ml_dir).glob("????-??-??.json"))
    if not paths:
        return None
    try:
        return ModelDriftReport.model_validate_json(paths[-1].read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, ValidationError) as exc:
        raise ModelDriftError(paths[-1].name) from exc


def _part_finding(model: ModelDrift, part: DriftPart, *, is_input: bool) -> Finding | None:
    if part.status != "drifted" or part.score is None or part.limit is None:
        return None
    return drift_finding(
        model.key,
        model.name,
        is_input=is_input,
        score=part.score,
        limit=part.limit,
        changed=part.changed,
    )


def report_findings(report: ModelDriftReport, now: datetime) -> list[Finding]:
    found: list[Finding | None] = [stale_finding(report.as_of, now)]
    for model in report.models:
        if model.problems:
            found.append(integrity_finding(model.key, model.name, model.problems))
        found.append(_part_finding(model, model.inputs, is_input=True))
        found.append(_part_finding(model, model.outputs, is_input=False))
    return [item for item in found if item is not None]
