"""每週一次：固定的模型最近的輸入、輸出和訓練期相比有沒有明顯不同。

python -m scripts.check_model_drift

算到最近的星期一 00:00 UTC。同一週已經有結果時什麼都不做。只提醒，不會停用或更換模型。
會下載公開的 15 分鐘 K 線；不連資料庫，不讀封存資料。規則：docs/concepts/MODEL_DRIFT.md。
"""

import json
import sys
from collections.abc import Mapping
from datetime import UTC, datetime, timedelta
from typing import Any

from app.core.config import get_settings
from app.modules.market_data.errors import MarketDataError
from app.modules.monitoring.model_drift import (
    MIN_SAMPLES,
    POLICY_VERSION,
    DriftStatus,
    Floats,
    Reference,
    compare,
    missing_count,
    outside_count,
)
from app.modules.monitoring.pattern_health import week_of
from app.modules.research.catalog import DEVELOPMENT
from app.schemas.model_drift import DriftPart, ModelDrift, ModelDriftReport
from app.services.model_drift import report_path, save_report
from app.services.research_data import ResearchDataError, load_development
from scripts.calibrate_model_drift import POLICY_FILE
from scripts.forward_candles import CandleGapError, new_candles
from scripts.model_drift_sources import Bases, Model, SourceError, all_models, digest

LABELS = {
    "stable": "沒有明顯改變",
    "drifted": "明顯不同",
    "insufficient": "資料不足",
    "not_checked": "沒有檢查",
}


def read_policy() -> dict[str, Any]:
    policy: dict[str, Any] = json.loads(POLICY_FILE.read_text(encoding="utf-8"))
    if policy["version"] != POLICY_VERSION:
        raise SourceError("門檻的版本和程式不同")
    models: dict[str, Any] = policy["models"]
    return models


def _references(part: Mapping[str, Any]) -> dict[str, Reference]:
    return {
        name: Reference(
            tuple(item["edges"]), tuple(item["counts"]), item["scale"], item["low"], item["high"]
        )
        for name, item in part["references"].items()
    }


def _compare(part: Mapping[str, Any], recent: Mapping[str, Floats]) -> DriftPart:
    references, limit = _references(part), float(part["limit"])
    found = compare(references, recent, limit)
    is_drifted = found.status is DriftStatus.DRIFTED
    ranked = sorted(found.psi, key=lambda name: -found.psi[name] / references[name].scale)
    changed = [name for name in ranked if found.psi[name] / references[name].scale > limit]
    return DriftPart(
        status=found.status.value,
        score=found.score,
        limit=limit,
        changed=changed if is_drifted else [],
        psi=dict(found.psi),
    )


def _not_checked() -> DriftPart:
    status = DriftStatus.NOT_CHECKED.value
    return DriftPart(status=status, score=None, limit=None, changed=[], psi={})


def check(
    model: Model, policy: Mapping[str, Any], bases: Bases, as_of: datetime, now: datetime
) -> ModelDrift:
    start = as_of - timedelta(weeks=model.window_weeks)
    shared = {"key": model.key, "name": model.name, "window_start": start}
    try:
        if digest(model.manifest) != policy["model_sha256"]:
            raise SourceError(f"{model.manifest.name} 和校準門檻時不同")
        problems = model.verify(now)
        recent = model.recent(bases, start, as_of)
        performance = model.performance()
    except (SourceError, KeyError, TypeError, ValueError) as exc:
        return ModelDrift(
            **shared,
            sample_count=0,
            min_samples=MIN_SAMPLES,
            outside_count=0,
            problems=[f"{exc}" if isinstance(exc, SourceError) else f"模型檔讀不出來：{exc!r}"],
            inputs=_not_checked(),
            outputs=_not_checked(),
            performance=None,
        )
    missing = missing_count(recent.inputs)
    return ModelDrift(
        **shared,
        sample_count=len(recent.time),
        min_samples=MIN_SAMPLES,
        outside_count=outside_count(_references(policy["inputs"]), recent.inputs),
        problems=[*problems, *([f"{missing} 筆候選的特徵有缺值"] if missing else [])],
        inputs=_compare(policy["inputs"], recent.inputs),
        outputs=_compare(policy["outputs"], recent.outputs),
        performance=performance,
    )


def show(report: ModelDriftReport) -> None:
    print(f"算到 {report.as_of:%Y-%m-%d %H:%M} UTC")
    for model in report.models:
        print(f"{model.name}：{model.sample_count} 筆，{model.outside_count} 筆超出訓練期範圍")
        for name, part in (("輸入", model.inputs), ("分數", model.outputs)):
            score = "" if part.score is None else f" {part.score:.2f}（門檻 {part.limit:.2f}）"
            print(f"  {name} {LABELS[part.status]}{score} {'、'.join(part.changed)}")
        for problem in model.problems:
            print(f"  問題：{problem}")


def main() -> None:
    now = datetime.now(UTC)
    as_of = week_of(now)
    settings = get_settings()
    path = report_path(settings.ml_dir, as_of)
    if path.exists():
        print(f"{path.name} 已經有結果，不重算")
        return
    try:
        policy = read_policy()
        bases = {
            symbol: [
                bar
                for bar in (
                    *load_development(settings.data_dir, symbol, expected),
                    *new_candles(symbol, now),
                )
                if bar.close_time <= as_of
            ]
            for symbol, expected in DEVELOPMENT.digests
        }
    except (SourceError, CandleGapError, MarketDataError, ResearchDataError, OSError) as exc:
        sys.exit(f"這次沒有計算：{exc}")
    models = [check(model, policy[model.key], bases, as_of, now) for model in all_models()]
    report = ModelDriftReport(
        policy_version=POLICY_VERSION, as_of=as_of, computed_at=now, models=models
    )
    save_report(settings.ml_dir, report)
    show(report)


if __name__ == "__main__":
    main()
