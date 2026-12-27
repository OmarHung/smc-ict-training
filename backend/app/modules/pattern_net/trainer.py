"""訓練：先用所有 K 線打底，再用型態微調。需要 PyTorch，只在訓練環境匯入。"""

from copy import deepcopy
from dataclasses import dataclass

import numpy as np
import torch
from numpy.typing import NDArray
from torch import Tensor
from torch.nn.functional import binary_cross_entropy_with_logits

from app.modules.pattern_net.dataset import MIRROR_SIGN, Dataset, mirror
from app.modules.pattern_net.folds import split_by_year
from app.modules.pattern_net.network import PatternNet
from app.modules.pattern_net.spec import NetSpec, Stage

PREDICT_BATCH = 4096


def pick_device() -> torch.device:
    if torch.cuda.is_available():
        return torch.device("cuda")
    return torch.device("mps" if torch.backends.mps.is_available() else "cpu")


@dataclass(frozen=True, slots=True, eq=False)
class Samples:
    """要學的題目：第幾根 K 線、預測哪個方向、答案。"""

    row: Tensor
    side: Tensor
    target: Tensor


class Trainer:
    """一個時間框架的資料放在 GPU 上，供每個切分與種子重複使用。"""

    def __init__(self, data: Dataset, spec: NetSpec, device: torch.device) -> None:
        self._data = data
        self._spec = spec
        self._device = device
        self._windows = torch.from_numpy(data.windows).to(device)
        self._context = torch.from_numpy(data.context).to(device)
        self._sign = torch.tensor(MIRROR_SIGN, device=device)

    def _samples(
        self, row: NDArray[np.int64], side: NDArray[np.int64], target: NDArray[np.float32]
    ) -> Samples:
        known = ~np.isnan(target)
        return Samples(
            row=torch.from_numpy(row[known]).to(self._device),
            side=torch.from_numpy(side[known]).to(self._device),
            target=torch.from_numpy(target[known]).to(self._device),
        )

    def _bars(self, mask: NDArray[np.bool_]) -> Samples:
        """每根 K 線問兩次：先漲還是先跌。"""
        row = np.flatnonzero(mask)
        side = np.repeat(np.array([1, -1], dtype=np.int64), len(row))
        target = np.concatenate([self._data.up[row], self._data.down[row]])
        return self._samples(np.concatenate([row, row]), side, target)

    def _events(self, mask: NDArray[np.bool_]) -> Samples:
        data = self._data
        return self._samples(data.event_row[mask], data.event_side[mask], data.event_hit[mask])

    def _logits(self, model: PatternNet, row: Tensor, side: Tensor) -> Tensor:
        windows = self._windows[row]
        flipped = mirror(windows, self._sign)
        windows = torch.where((side > 0)[:, None, None], windows, flipped)
        output: Tensor = model(windows, self._context[row])
        return output

    def _predict(self, model: PatternNet, row: Tensor, side: Tensor) -> Tensor:
        model.eval()
        with torch.no_grad():
            batches = zip(row.split(PREDICT_BATCH), side.split(PREDICT_BATCH), strict=True)
            return torch.cat([self._logits(model, *batch) for batch in batches])

    def _loss(self, model: PatternNet, samples: Samples) -> float:
        logits = self._predict(model, samples.row, samples.side)
        return float(binary_cross_entropy_with_logits(logits, samples.target))

    def _epoch(
        self, model: PatternNet, samples: Samples, size: int, optimizer: torch.optim.Optimizer
    ) -> None:
        model.train()
        order = torch.randperm(len(samples.row)).to(self._device)
        for batch in order.split(size):
            optimizer.zero_grad(set_to_none=True)
            logits = self._logits(model, samples.row[batch], samples.side[batch])
            binary_cross_entropy_with_logits(logits, samples.target[batch]).backward()
            optimizer.step()

    def _fit(self, model: PatternNet, train: Samples, valid: Samples, stage: Stage) -> int:
        """訓練到驗證損失不再進步，模型停在最好的一輪；回傳是第幾輪（0 是還沒訓練）。"""
        optimizer = torch.optim.AdamW(
            model.parameters(), lr=stage.learning_rate, weight_decay=self._spec.weight_decay
        )
        best_loss, best_epoch = self._loss(model, valid), 0
        best_state = deepcopy(model.state_dict())
        for epoch in range(1, stage.max_epochs + 1):
            self._epoch(model, train, stage.batch_size, optimizer)
            loss = self._loss(model, valid)
            if loss < best_loss:
                best_loss, best_epoch = loss, epoch
                best_state = deepcopy(model.state_dict())
            elif epoch - best_epoch >= stage.patience:
                break
        model.load_state_dict(best_state)
        return best_epoch

    def predict_events(self, year: int, seed: int) -> tuple[NDArray[np.float64], tuple[int, int]]:
        """訓練一個模型，回傳每次型態的命中機率，以及兩個階段各停在第幾輪。

        訓練與停止只用測試年之前的資料；回傳全部型態的分數，由呼叫端取測試年的部分。
        """
        data = self._data
        torch.manual_seed(seed)
        bars = split_by_year(data.time, data.horizon_seconds, year)
        events = split_by_year(data.time[data.event_row], data.horizon_seconds, year)
        model = PatternNet(self._spec).to(self._device)
        epochs = (
            self._fit(
                model, self._bars(bars.train), self._bars(bars.validation), self._spec.pretrain
            ),
            self._fit(
                model,
                self._events(events.train),
                self._events(events.validation),
                self._spec.finetune,
            ),
        )
        row = torch.from_numpy(data.event_row).to(self._device)
        side = torch.from_numpy(data.event_side).to(self._device)
        logits = self._predict(model, row, side)
        return torch.sigmoid(logits).cpu().numpy().astype(np.float64), epochs
