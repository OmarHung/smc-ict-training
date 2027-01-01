"""Prepare an OHLCV detector dataset and train a separate FVG/Order Block model."""

import argparse
import csv
import hashlib
import json
from datetime import UTC, datetime
from pathlib import Path

import numpy as np

from app.modules.pattern_detector.data import (
    CHANNELS,
    FRAME,
    SPLITS,
    TARGET_NAMES,
    VERSION,
    WINDOW,
    manifest,
    prepare,
)

ROOT = Path(__file__).resolve().parents[2]
OUTPUT = ROOT / "ml" / "experiments" / "pattern_detector" / VERSION


def write_json(path: Path, data: dict) -> None:
    pending = path.with_suffix(".tmp")
    pending.write_text(
        json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8"
    )
    pending.replace(path)


def file_digest(path: Path) -> str:
    with path.open("rb") as source:
        return hashlib.file_digest(source, "sha256").hexdigest()


def _prepare(output: Path) -> None:
    output.mkdir(parents=True, exist_ok=True)
    output_path = output / "dataset.npz"
    if output_path.exists() or (output / "dataset.json").exists():
        raise FileExistsError("Dataset already exists for this run")
    arrays = prepare(ROOT / "data")
    splits = {}
    for name in SPLITS:
        target = arrays["targets"][arrays[name]]
        positives = np.count_nonzero(target, axis=0)
        if (positives == 0).any() or (positives == len(target)).any():
            raise ValueError(f"{name} needs positives and negatives for every target")
        splits[name] = {
            "candles": len(target),
            "positive": dict(zip(TARGET_NAMES, positives.tolist(), strict=True)),
        }
    np.savez_compressed(output_path, **arrays)
    write_json(
        output / "dataset.json",
        {"plan": manifest(), "sha256": file_digest(output_path), "splits": splits},
    )
    print(json.dumps(splits), flush=True)


def _train(output: Path) -> None:
    from app.modules.pattern_detector.training import train

    if (output / "report.json").exists():
        raise FileExistsError("This run already has a final report")
    metadata = json.loads((output / "dataset.json").read_text(encoding="utf-8"))
    path = output / "dataset.npz"
    if metadata["plan"] != manifest() or metadata["sha256"] != file_digest(path):
        raise ValueError("Dataset no longer matches the frozen plan")
    with np.load(path, allow_pickle=False) as data:
        report = train(dict(data), output)
    write_json(output / "report.json", {"dataset": metadata, **report})


def _predict(output: Path, path: Path) -> dict:
    import torch

    from app.modules.pattern_detector.model import CandleDetector

    with path.open(encoding="utf-8-sig", newline="") as source:
        candles = list(csv.DictReader(source))[-WINDOW:]
    if len(candles) != WINDOW:
        raise ValueError(f"At least {WINDOW} closed hourly candles are required")
    opened = [datetime.fromisoformat(candle["open_time"]) for candle in candles]
    first = opened[0]
    if (
        first.utcoffset() is None
        or not FRAME.is_aligned(first)
        or any(
            time.utcoffset() is None or time != first + index * FRAME.delta
            for index, time in enumerate(opened)
        )
    ):
        raise ValueError("Provide consecutive hourly candle opens with timezones")
    confirmed = opened[-1] + FRAME.delta
    if confirmed > datetime.now(UTC):
        raise ValueError("Last candle has not closed")
    raw = np.array([[float(candle[name]) for name in CHANNELS] for candle in candles])
    if not np.isfinite(raw).all() or (raw[:, :4] <= 0).any() or (raw[:, 4] < 0).any():
        raise ValueError("Invalid OHLCV")
    if (raw[:, 1] < np.maximum(raw[:, 0], raw[:, 3])).any() or (
        raw[:, 2] > np.minimum(raw[:, 0], raw[:, 3])
    ).any():
        raise ValueError("High and low must enclose open and close")
    report = json.loads((output / "report.json").read_text(encoding="utf-8"))
    checkpoint = output / "model.pt"
    if report["model_sha256"] != file_digest(checkpoint) or report["dataset"]["plan"] != manifest():
        raise ValueError("Model does not match the saved report and input plan")
    model = CandleDetector().eval()
    model.load_state_dict(torch.load(checkpoint, map_location="cpu", weights_only=True))
    with torch.inference_mode():
        scores = model(torch.from_numpy(raw[None])).sigmoid().flatten().tolist()
    thresholds = report["thresholds_from_validation"]
    return {
        "as_of": confirmed.astimezone(UTC).isoformat(),
        "scores": dict(zip(TARGET_NAMES, scores, strict=True)),
        "detected": [
            target
            for target, score in zip(TARGET_NAMES, scores, strict=True)
            if score >= thresholds[target]
        ],
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("prepare", "train", "predict"))
    parser.add_argument("--output", type=Path, default=OUTPUT)
    parser.add_argument("--csv", type=Path, help="Raw hourly OHLCV file for CPU inference")
    args = parser.parse_args()
    if args.action == "prepare":
        _prepare(args.output)
    elif args.action == "train":
        _train(args.output)
    else:
        if args.csv is None:
            parser.error("predict requires --csv")
        print(json.dumps(_predict(args.output, args.csv), indent=2, allow_nan=False))


if __name__ == "__main__":
    main()
