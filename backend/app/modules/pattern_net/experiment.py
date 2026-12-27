"""把一個時間框架從頭跑到評分。需要 PyTorch，只在訓練環境匯入。"""

from collections.abc import Callable, Sequence

import numpy as np
import torch
from numpy.typing import NDArray

from app.modules.pattern_net.dataset import Dataset
from app.modules.pattern_net.evaluation import Scored
from app.modules.pattern_net.folds import split_by_year
from app.modules.pattern_net.simple import fit_predict
from app.modules.pattern_net.spec import NetSpec
from app.modules.pattern_net.trainer import Trainer

type Progress = Callable[[int, int, tuple[int, int]], None]


def _score_year(
    data: Dataset, trainer: Trainer, spec: NetSpec, year: int, progress: Progress
) -> Scored:
    split = split_by_year(data.time[data.event_row], data.horizon_seconds, year)
    runs = []
    for seed in spec.seeds:
        scores, epochs = trainer.predict_events(year, seed)
        runs.append(scores)
        progress(year, seed, epochs)
    net = np.mean(runs, axis=0)
    simple = fit_predict(data.event_features, data.event_hit, split.train, spec.seeds[0])

    def is_high(score: NDArray[np.float64]) -> NDArray[np.bool_]:
        """門檻是驗證期分數的中位數：測試年開始之前就知道。"""
        return score[split.test] > np.median(score[split.validation])

    return Scored(
        year=data.event_year[split.test],
        block=data.event_block[split.test],
        hit=data.event_hit[split.test].astype(np.float64),
        expected=data.event_expected[split.test].astype(np.float64),
        net=net[split.test],
        simple=simple[split.test],
        net_high=is_high(net),
        simple_high=is_high(simple),
    )


def _join(parts: Sequence[Scored]) -> Scored:
    names = Scored.__dataclass_fields__
    return Scored(**{name: np.concatenate([getattr(p, name) for p in parts]) for name in names})


def run(
    data: Dataset, spec: NetSpec, years: Sequence[int], device: torch.device, progress: Progress
) -> Scored:
    """每個測試年各自訓練，再把所有測試年的分數合在一起。"""
    trainer = Trainer(data, spec, device)
    return _join([_score_year(data, trainer, spec, year, progress) for year in years])
