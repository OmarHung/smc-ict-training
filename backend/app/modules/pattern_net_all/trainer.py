"""在 1.0.0 的網路與訓練流程上，加入型態種類與數字。需要 PyTorch，只在訓練環境匯入。"""

from dataclasses import dataclass

import numpy as np
import torch
from numpy.typing import NDArray
from torch import Tensor, nn

from app.modules.pattern_net.dataset import CHANNELS, CONTEXT, mirror
from app.modules.pattern_net.folds import split_by_year
from app.modules.pattern_net.network import ResidualBlock
from app.modules.pattern_net.spec import NetSpec
from app.modules.pattern_net.trainer import Trainer
from app.modules.pattern_net_all.dataset import Labelled

LIMIT = 5.0


class PatternNetAll(nn.Module):
    """和 1.0.0 相同的卷積，最後判斷時多看 `extras`（種類、有沒有值、數字）。"""

    def __init__(self, spec: NetSpec, extras: int) -> None:
        super().__init__()
        self.stem = nn.Conv1d(len(CHANNELS), spec.channels, 1)
        self.blocks = nn.Sequential(*(ResidualBlock(spec, item) for item in spec.dilations))
        self.head = nn.Sequential(
            nn.Linear(2 * spec.channels + len(CONTEXT) + extras, spec.channels),
            nn.GELU(),
            nn.Dropout(spec.dropout),
            nn.Linear(spec.channels, 1),
        )

    def forward(self, windows: Tensor, context: Tensor, extras: Tensor) -> Tensor:
        x = self.blocks(self.stem(windows))
        pooled = torch.cat([x.mean(dim=2), x[:, :, -1], context, extras], dim=1)
        output: Tensor = self.head(pooled).squeeze(1)
        return output


@dataclass(frozen=True, slots=True, eq=False)
class Scaler:
    """數字的標準化；只用訓練期的型態計算。"""

    mean: NDArray[np.float64]
    std: NDArray[np.float64]

    @classmethod
    def fit(cls, numbers: NDArray[np.float32]) -> "Scaler":
        known = ~np.isnan(numbers)
        count = np.maximum(known.sum(axis=0), 1)
        filled = np.where(known, numbers, 0.0).astype(np.float64)
        mean = filled.sum(axis=0) / count
        spread = np.where(known, filled - mean, 0.0)
        std = np.sqrt((spread**2).sum(axis=0) / count)
        return cls(mean, np.where(std > 0, std, 1.0))

    def extras(self, items: Labelled) -> NDArray[np.float32]:
        """沒有的數字：值是 0，而且「有沒有值」也是 0。"""
        numbers = items.data.event_features
        known = ~np.isnan(numbers)
        scaled = np.clip((np.where(known, numbers, 0.0) - self.mean) / self.std, -LIMIT, LIMIT)
        return np.hstack([items.kinds, known, np.where(known, scaled, 0.0)]).astype(np.float32)


@dataclass(frozen=True, slots=True, eq=False)
class Trained:
    scores: NDArray[np.float64]
    epochs: tuple[int, int]
    state: dict[str, Tensor]
    scaler: Scaler


class AllTrainer(Trainer):
    """每根 K 線、每個方向最多一次型態；不是型態的 K 線，額外輸入全部是 0。"""

    def __init__(self, items: Labelled, spec: NetSpec, device: torch.device) -> None:
        super().__init__(items.data, spec, device)
        self._items = items
        count = len(items.data.event_row)
        lookup = np.full((len(items.data.time), 2), count, dtype=np.int64)
        lookup[items.data.event_row, (items.data.event_side > 0).astype(int)] = np.arange(count)
        self._lookup = torch.from_numpy(lookup).to(device)
        self._extras = torch.zeros((count + 1, 1), device=device)

    def _logits(self, model: nn.Module, row: Tensor, side: Tensor) -> Tensor:
        windows = self._windows[row]
        flipped = mirror(windows, self._sign)
        windows = torch.where((side > 0)[:, None, None], windows, flipped)
        extras = self._extras[self._lookup[row, (side > 0).long()]]
        output: Tensor = model(windows, self._context[row], extras)
        return output

    def train(self, year: int, seed: int) -> Trained:
        """訓練與停止只用測試年之前的資料；回傳全部型態的分數，由呼叫端取測試年的部分。"""
        data, spec = self._data, self._spec
        torch.manual_seed(seed)
        bars = split_by_year(data.time, data.horizon_seconds, year)
        events = split_by_year(data.time[data.event_row], data.horizon_seconds, year)
        scaler = Scaler.fit(data.event_features[events.train])
        extras = scaler.extras(self._items)
        empty = np.zeros((1, extras.shape[1]), dtype=np.float32)
        self._extras = torch.from_numpy(np.concatenate([extras, empty])).to(self._device)
        model = PatternNetAll(spec, extras.shape[1]).to(self._device)
        first = self._fit(model, self._bars(bars.train), self._bars(bars.validation), spec.pretrain)
        second = self._fit(
            model, self._events(events.train), self._events(events.validation), spec.finetune
        )
        row = torch.from_numpy(data.event_row).to(self._device)
        side = torch.from_numpy(data.event_side).to(self._device)
        scores = torch.sigmoid(self._predict(model, row, side)).cpu().numpy().astype(np.float64)
        state = {name: value.cpu() for name, value in model.state_dict().items()}
        return Trained(scores, (first, second), state, scaler)
