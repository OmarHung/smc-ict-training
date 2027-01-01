"""模型漂移的門檻：只用訓練期的特徵算出，存成 `model_drift_policy.json`。已經有同一版時拒絕覆蓋。

python -m scripts.calibrate_model_drift
"""

import json
import sys
from concurrent.futures import ProcessPoolExecutor
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import numpy as np

from app.core.config import get_settings
from app.modules.monitoring import drift_calibration as calibration
from app.modules.monitoring.model_drift import POLICY_VERSION, Floats, bin_counts, bin_edges
from app.modules.monitoring.pattern_health import week_of
from app.modules.research.catalog import DEVELOPMENT
from app.services.research_data import load_development
from scripts.model_drift_sources import PASSED, NetModel, Samples, all_models, digest

POLICY_FILE = Path(calibration.__file__).with_name("model_drift_policy.json")
PARTS = 2
WEEK_SECONDS = timedelta(weeks=1).total_seconds()


def weekly_counts(time: Floats, columns: dict[str, Floats], edges: dict) -> Any:
    """每一週、每一組的次數；欄位依序排在同一列。"""
    first = week_of(datetime.fromtimestamp(time.min(), UTC)).timestamp()
    week = ((time - first) // WEEK_SECONDS).astype(np.int64)
    parts = []
    for name, values in columns.items():
        table = np.zeros((week.max() + 1, len(edges[name]) + 1), dtype=np.int64)
        np.add.at(table, (week, np.searchsorted(edges[name], values, side="right")), 1)
        parts.append(table)
    return np.concatenate(parts, axis=1)


def _groups(edges: dict[str, tuple[float, ...]]) -> list[tuple[str, slice]]:
    groups, start = [], 0
    for name, found in edges.items():
        groups.append((name, slice(start, start + len(found) + 1)))
        start += len(found) + 1
    return groups


def part_policy(
    time: Floats, columns: dict[str, Floats], window_weeks: int, false_alarm: float
) -> dict[str, Any]:
    """訓練期裡只有一種值的欄位沒有分布可以比，只檢查有沒有超出範圍。"""
    edges = {name: bin_edges(values) for name, values in columns.items()}
    used = {name: values for name, values in columns.items() if edges[name]}
    kept = {name: edges[name] for name in used}
    weekly = weekly_counts(time, used, kept)
    found = calibration.calibrate(
        calibration.block_draw(weekly, window_weeks), _groups(kept), window_weeks, false_alarm
    )
    references = {
        name: {
            "edges": list(edges[name]),
            "counts": bin_counts(values, edges[name]).tolist(),
            "scale": found.scales.get(name, 1.0),
            "low": float(values.min()),
            "high": float(values.max()),
        }
        for name, values in columns.items()
    }
    return {"limit": found.limit, "references": references}


def net_outputs(model: NetModel, samples: Samples, false_alarm: float) -> dict[str, Any]:
    """高分門檻是驗證期分數的中位數，所以當時剛好一半是高分。"""
    count = int(model.frozen["validation_events"])
    events = weekly_counts(samples.time, {"all": samples.time}, {"all": ()})[:, 0]
    draw = calibration.share_draw(events, count, 0.5, model.window_weeks)
    groups = [(PASSED, slice(0, 2))]
    found = calibration.calibrate(draw, groups, model.window_weeks, false_alarm)
    reference = {
        "edges": [0.5],
        "counts": [count - count // 2, count // 2],
        "scale": found.scales[PASSED],
        "low": 0.0,
        "high": 1.0,
    }
    return {"limit": found.limit, "references": {PASSED: reference}}


def model_policy(index: int) -> tuple[str, dict[str, Any]]:
    models = all_models()
    model = models[index]
    alarm = calibration.FALSE_ALARM / (len(models) * PARTS)
    data_dir = get_settings().data_dir
    is_net = isinstance(model, NetModel)
    bases = {s: load_development(data_dir, s, d) for s, d in DEVELOPMENT.digests if is_net}
    samples = model.training(bases)
    inputs = part_policy(samples.time, dict(samples.inputs), model.window_weeks, alarm)
    outputs = (
        net_outputs(model, samples, alarm)
        if isinstance(model, NetModel)
        else part_policy(samples.time, dict(samples.outputs), model.window_weeks, alarm)
    )
    return model.key, {
        "model_sha256": digest(model.manifest),
        "window_weeks": model.window_weeks,
        "training_count": len(samples.time),
        "inputs": inputs,
        "outputs": outputs,
    }


def main() -> None:
    if POLICY_FILE.exists():
        sys.exit(f"{POLICY_FILE.name} 已經存在：門檻寫定之後不能重算，要改就遞增版本")
    with ProcessPoolExecutor(3) as pool:
        models = dict(pool.map(model_policy, range(len(all_models()))))
    content = {"version": POLICY_VERSION, "models": models}
    POLICY_FILE.write_text(
        json.dumps(content, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n"
    )
    for key, item in models.items():
        limits = f"輸入 {item['inputs']['limit']:.2f} 輸出 {item['outputs']['limit']:.2f}"
        print(f"{key}：訓練 {item['training_count']} 筆，門檻 {limits}")


if __name__ == "__main__":
    main()
