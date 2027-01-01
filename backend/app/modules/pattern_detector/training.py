"""Train on earlier years, tune thresholds on validation, and score the frozen test year."""

import hashlib
from dataclasses import asdict, dataclass
from pathlib import Path
from time import monotonic

import numpy as np
import torch
from numpy.typing import NDArray
from sklearn.metrics import average_precision_score, precision_recall_curve
from torch import Tensor

from app.modules.pattern_detector.data import SYMBOLS, TARGET_NAMES, WINDOW, canonical_hash
from app.modules.pattern_detector.model import DILATIONS, RECENT_BARS, WIDTH, CandleDetector


@dataclass(frozen=True, slots=True)
class TrainingPlan:
    seed: int = 31
    batch: int = 512
    max_epochs: int = 18
    patience: int = 5
    learning_rate: float = 0.002
    weight_decay: float = 0.01


PLAN = TrainingPlan()


def _threshold(y: NDArray, scores: NDArray) -> float:
    precision, recall, candidates = precision_recall_curve(y, scores)
    den = precision[:-1] + recall[:-1]
    f1 = np.divide(2 * precision[:-1] * recall[:-1], den, out=np.zeros_like(den), where=den > 0)
    return float(candidates[np.argmax(f1)])


def _metrics(y: NDArray, scores: NDArray, prediction: NDArray) -> dict:
    tp = int(np.count_nonzero(y & prediction))
    fp = int(np.count_nonzero(~y & prediction))
    fn = int(np.count_nonzero(y & ~prediction))
    return {
        "candles": len(y),
        "positives": tp + fn,
        "prevalence": float(y.mean()),
        "average_precision": float(average_precision_score(y, scores)) if y.any() else None,
        "precision": tp / (tp + fp) if tp + fp else 0.0,
        "recall": tp / (tp + fn) if tp + fn else 0.0,
        "f1": 2 * tp / (2 * tp + fp + fn) if 2 * tp + fp + fn else 0.0,
        "true_positive": tp,
        "false_positive": fp,
        "false_negative": fn,
    }


def _report(y: NDArray, probability: NDArray, thresholds: NDArray) -> dict:
    predictions = probability >= thresholds
    results = {
        name: _metrics(y[:, i], probability[:, i], predictions[:, i])
        for i, name in enumerate(TARGET_NAMES)
    }
    for kind, columns in (("fvg", slice(0, 2)), ("order_block", slice(2, 4))):
        results[kind] = _metrics(
            y[:, columns].any(1), probability[:, columns].max(1), predictions[:, columns].any(1)
        )
        predicted_dir = predictions[:, columns]
        true_dir = y[:, columns]
        results[kind]["correct_type_and_direction"] = int((predicted_dir & true_dir).any(1).sum())
    return results


class Trainer:
    def __init__(self, data: dict[str, NDArray], device: torch.device) -> None:
        self.ohlcv = torch.from_numpy(data["ohlcv"]).to(device)
        self.targets = torch.from_numpy(data["targets"]).to(device, dtype=torch.float32)
        self.offsets = torch.arange(1 - WINDOW, 1, device=device)
        self.device = device
        self.model = CandleDetector().to(device)

    def logits(self, rows: Tensor) -> Tensor:
        with torch.autocast(device_type=self.device.type, dtype=torch.bfloat16):
            return self.model(self.ohlcv[rows[:, None] + self.offsets]).float()

    @torch.inference_mode()
    def predict(self, rows: Tensor) -> NDArray:
        self.model.eval()
        return (
            torch.cat([self.logits(chunk).sigmoid() for chunk in rows.split(PLAN.batch)])
            .cpu()
            .numpy()
        )

    def epoch(self, rows: Tensor, optimizer: torch.optim.Optimizer, loss) -> None:
        self.model.train()
        order = torch.randperm(len(rows), device=self.device)
        for chunk in rows[order].split(PLAN.batch):
            optimizer.zero_grad(set_to_none=True)
            error = loss(self.logits(chunk), self.targets[chunk])
            error.backward()
            optimizer.step()


def train(data: dict[str, NDArray], output: Path) -> dict:
    if not torch.cuda.is_available() or not torch.cuda.is_bf16_supported():
        raise RuntimeError("This training plan requires CUDA BF16")
    device = torch.device("cuda")
    torch.manual_seed(PLAN.seed)
    torch.cuda.reset_peak_memory_stats()
    started = monotonic()
    trainer = Trainer(data, device)
    train_rows = torch.from_numpy(data["train"]).to(device)
    val_rows = torch.from_numpy(data["validation"]).to(device)
    validation_y = data["targets"][data["validation"]]
    positive = trainer.targets[train_rows].sum(0)
    weights = ((len(train_rows) - positive) / positive).sqrt()
    loss = torch.nn.BCEWithLogitsLoss(pos_weight=weights)
    optimizer = torch.optim.AdamW(
        trainer.model.parameters(), lr=PLAN.learning_rate, weight_decay=PLAN.weight_decay
    )
    config = asdict(PLAN) | {"width": WIDTH, "dilations": DILATIONS, "recent_bars": RECENT_BARS}
    print(f"Training on {torch.cuda.get_device_name()} via CUDA BF16", flush=True)
    best_score = -1.0
    best_epoch = 0
    checkpoint = output / "model.pt"
    history = []
    for epoch in range(1, PLAN.max_epochs + 1):
        trainer.epoch(train_rows, optimizer, loss)
        probability = trainer.predict(val_rows)
        ap = average_precision_score(validation_y, probability, average=None)
        score = float(ap.mean())
        if not np.isfinite(score):
            raise ValueError("Validation score became non-finite")
        if score > best_score:
            best_score, best_epoch = score, epoch
            temporary = checkpoint.with_suffix(".tmp")
            torch.save(trainer.model.state_dict(), temporary)
            temporary.replace(checkpoint)
        history.append({"epoch": epoch, "validation_macro_ap": score, "per_target_ap": ap.tolist()})
        print(
            f"epoch {epoch:02d}: validation macro AP {score:.4f} ({monotonic() - started:.0f}s)",
            flush=True,
        )
        if epoch - best_epoch >= PLAN.patience:
            break

    trainer.model.load_state_dict(torch.load(checkpoint, weights_only=True))
    validation_scores = trainer.predict(val_rows)
    thresholds = np.array(
        [_threshold(y, score) for y, score in zip(validation_y.T, validation_scores.T, strict=True)]
    )
    test_rows = data["test"]
    test_scores = trainer.predict(torch.from_numpy(test_rows).to(device))
    test_y = data["targets"][test_rows]
    symbols = data["symbols"][test_rows]
    np.savez_compressed(
        output / "test_predictions.npz",
        candle_open=data["opens"][test_rows],
        symbol_index=symbols,
        targets=test_y,
        scores=test_scores,
    )
    with checkpoint.open("rb") as source:
        digest = hashlib.file_digest(source, "sha256").hexdigest()
    return {
        "training": config,
        "training_plan_sha256": canonical_hash(config),
        "torch": torch.__version__,
        "gpu": torch.cuda.get_device_name(),
        "model_sha256": digest,
        "parameter_count": sum(p.numel() for p in trainer.model.parameters()),
        "elapsed_seconds": round(monotonic() - started, 2),
        "gpu_peak_allocated_mib": round(torch.cuda.max_memory_allocated() / 2**20),
        "gpu_peak_reserved_mib": round(torch.cuda.max_memory_reserved() / 2**20),
        "best_epoch": best_epoch,
        "epochs": history,
        "thresholds_from_validation": dict(zip(TARGET_NAMES, thresholds.tolist(), strict=True)),
        "validation": _report(validation_y, validation_scores, thresholds),
        "test": _report(test_y, test_scores, thresholds),
        "test_by_symbol": {
            name: _report(test_y[symbols == i], test_scores[symbols == i], thresholds)
            for i, name in enumerate(SYMBOLS)
        },
    }
