"""訓練與評分。模型、切分與門檻都沿用 `pattern_net` 1.0.0。需要 PyTorch，只在訓練環境匯入。"""

from collections.abc import Callable, Sequence
from dataclasses import dataclass

import numpy as np
import torch
from numpy.typing import NDArray

from app.modules.pattern_net.dataset import Dataset
from app.modules.pattern_net.folds import split_by_year
from app.modules.pattern_net.network import PatternNet
from app.modules.pattern_net.simple import fit_predict
from app.modules.pattern_net.spec import NetSpec, Stage
from app.modules.pattern_net.trainer import Samples, Trainer

type ModelState = dict[str, torch.Tensor]
type KeepModel = Callable[[int, int, tuple[int, int], ModelState], None]


class KeepingTrainer(Trainer):
    """訓練方式不變，只是把最後的模型留下來（原本的程式用完就丟）。"""

    state: ModelState

    def _fit(self, model: PatternNet, train: Samples, valid: Samples, stage: Stage) -> int:
        epoch = super()._fit(model, train, valid, stage)
        self.state = {name: value.detach().cpu() for name, value in model.state_dict().items()}
        return epoch


@dataclass(frozen=True, slots=True, eq=False)
class Predictions:
    """`event`：是哪幾次型態（測試期）；其餘依同樣的順序。"""

    event: NDArray[np.int64]
    net: NDArray[np.float64]
    simple: NDArray[np.float64]
    net_high: NDArray[np.bool_]
    simple_high: NDArray[np.bool_]


def _predict_year(
    data: Dataset, trainer: KeepingTrainer, spec: NetSpec, year: int, keep: KeepModel
) -> Predictions:
    split = split_by_year(data.time[data.event_row], data.horizon_seconds, year)
    answered = ~np.isnan(data.event_hit)
    runs = []
    for seed in spec.seeds:
        scores, epochs = trainer.predict_events(year, seed)
        runs.append(scores)
        keep(year, seed, epochs, trainer.state)
    net = np.mean(runs, axis=0)
    labels = np.where(answered, data.event_hit, 0)
    simple = fit_predict(data.event_features, labels, split.train & answered, spec.seeds[0])
    past = split.validation & answered
    return Predictions(
        event=np.flatnonzero(split.test),
        net=net[split.test],
        simple=simple[split.test],
        net_high=net[split.test] > np.median(net[past]),
        simple_high=simple[split.test] > np.median(simple[past]),
    )


def predict(
    data: Dataset, spec: NetSpec, years: Sequence[int], device: torch.device, keep: KeepModel
) -> Predictions:
    """每個測試年各自訓練，再把所有測試年的分數合在一起。"""
    trainer = KeepingTrainer(data, spec, device)
    parts = [_predict_year(data, trainer, spec, year, keep) for year in years]
    names = Predictions.__dataclass_fields__
    return Predictions(
        **{name: np.concatenate([getattr(part, name) for part in parts]) for name in names}
    )
