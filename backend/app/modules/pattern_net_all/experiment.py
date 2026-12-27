"""把一個時間框架從頭跑到評分。需要 PyTorch，只在訓練環境匯入。"""

from collections.abc import Callable, Sequence

import numpy as np
import torch

from app.modules.pattern_net.folds import split_by_year
from app.modules.pattern_net.simple import fit_predict
from app.modules.pattern_net.spec import NetSpec
from app.modules.pattern_net_all.dataset import Labelled
from app.modules.pattern_net_all.evaluation import KindScores, join_years, score_year
from app.modules.pattern_net_all.spec import Kind, PassRule
from app.modules.pattern_net_all.trainer import AllTrainer, Trained

type Keep = Callable[[int, int, Trained], None]
"""每訓練完一個模型就呼叫一次（年份、種子、模型），用來顯示進度與保存。"""


def run(
    items: Labelled,
    spec: NetSpec,
    years: Sequence[int],
    device: torch.device,
    rule: PassRule,
    keep: Keep,
) -> dict[Kind, KindScores]:
    """每個測試年各自訓練，再把所有測試年的分數合在一起。"""
    data, trainer, result = items.data, AllTrainer(items, spec, device), []
    for year in years:
        split = split_by_year(data.time[data.event_row], data.horizon_seconds, year)
        runs = []
        for seed in spec.seeds:
            trained = trainer.train(year, seed)
            runs.append(trained.scores)
            keep(year, seed, trained)
        simple = fit_predict(items.simple_features, data.event_hit, split.train, spec.seeds[0])
        result.append(score_year(items, split, np.mean(runs, axis=0), simple, rule))
    return join_years(result)
