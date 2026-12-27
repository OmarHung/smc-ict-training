"""把一個時間框架從頭跑到評分：新版、沒有新資料的對照、簡單模型。需要 PyTorch。"""

from collections.abc import Callable, Sequence
from dataclasses import fields

import numpy as np
import torch
from numpy.typing import NDArray

from app.modules.pattern_net.evaluation import Scored
from app.modules.pattern_net.folds import Split, split_by_year
from app.modules.pattern_net.simple import fit_predict
from app.modules.pattern_net.spec import NetSpec
from app.modules.pattern_net_all.evaluation import join_years, score_year
from app.modules.pattern_net_all.spec import KINDS, Kind
from app.modules.pattern_net_all.trainer import AllTrainer, Trained
from app.modules.pattern_net_flow.dataset import Pair, net_r
from app.modules.pattern_net_flow.evaluation import KindResult
from app.modules.pattern_net_flow.spec import PASS_RULE
from app.modules.pattern_net_flow.trainer import FlowTrainer

type Floats = NDArray[np.float64]
type Mask = NDArray[np.bool_]
type Keep = Callable[[str, int, int, Trained], None]
"""每訓練完一個模型就呼叫一次（哪一種模型、年份、種子、模型）。"""


def _versus(pair: Pair, split: Split, rich: Floats, plain: Floats, mask: Mask) -> Scored:
    """`net` 是新版、`simple` 是沒有新資料的模型；門檻都是驗證期的中位數。"""
    data = pair.plain.data
    test, valid = split.test & mask, split.validation & mask
    return Scored(
        year=data.event_year[test],
        block=data.event_block[test],
        hit=data.event_hit[test].astype(np.float64),
        expected=data.event_expected[test].astype(np.float64),
        net=rich[test],
        simple=plain[test],
        net_high=rich[test] > np.median(rich[valid]),
        simple_high=plain[test] > np.median(plain[valid]),
    )


def _join(parts: Sequence[Scored]) -> Scored:
    names = [item.name for item in fields(Scored)]
    return Scored(**{name: np.concatenate([getattr(p, name) for p in parts]) for name in names})


def _mean_scores(name: str, trainer: AllTrainer, spec: NetSpec, year: int, keep: Keep) -> Floats:
    runs = []
    for seed in spec.seeds:
        trained = trainer.train(year, seed)
        runs.append(trained.scores)
        keep(name, year, seed, trained)
    result: Floats = np.mean(runs, axis=0)
    return result


def run(
    pair: Pair, spec: NetSpec, years: Sequence[int], device: torch.device, keep: Keep
) -> tuple[dict[Kind, KindResult], Scored]:
    """每一種型態的結果，以及所有型態合在一起的「新版對沒有新資料」。"""
    data = pair.plain.data
    trainers = {
        "flow": FlowTrainer(pair.rich, spec, device),
        "plain": AllTrainer(pair.plain, spec, device),
    }
    everything = np.ones(len(data.event_hit), dtype=bool)
    by_kind, pooled, money = [], [], net_r(data)
    versus: dict[Kind, list[Scored]] = {kind: [] for kind in KINDS}
    earned: dict[Kind, list[Floats]] = {kind: [] for kind in KINDS}
    for year in years:
        split = split_by_year(data.time[data.event_row], data.horizon_seconds, year)
        rich, plain = (
            _mean_scores(name, item, spec, year, keep) for name, item in trainers.items()
        )
        simple = fit_predict(pair.rich.simple_features, data.event_hit, split.train, spec.seeds[0])
        scores = score_year(pair.rich, split, rich, simple, PASS_RULE)
        by_kind.append(scores)
        pooled.append(_versus(pair, split, rich, plain, everything))
        for kind in scores:
            mask = pair.plain.kinds[:, KINDS.index(kind)]
            versus[kind].append(_versus(pair, split, rich, plain, mask))
            earned[kind].append(money[split.test & mask])
    tested = {
        kind: KindResult(scores, _join(versus[kind]), np.concatenate(earned[kind]))
        for kind, scores in join_years(by_kind).items()
    }
    return tested, _join(pooled)
