"""多看新資料的網路：只有第一層的輸入欄位變多，其他和 2.0.0 相同。需要 PyTorch。"""

import numpy as np
import torch
from torch import Tensor, nn

from app.modules.pattern_net.dataset import CHANNELS, MIRROR_ORDER, MIRROR_SIGN
from app.modules.pattern_net.folds import split_by_year
from app.modules.pattern_net.spec import NetSpec
from app.modules.pattern_net_all.dataset import Labelled
from app.modules.pattern_net_all.trainer import AllTrainer, PatternNetAll, Scaler, Trained
from app.modules.pattern_net_flow import flow


class FlowNet(PatternNetAll):
    def __init__(self, spec: NetSpec, extras: int) -> None:
        super().__init__(spec, extras)
        self.stem = nn.Conv1d(len(CHANNELS) + len(flow.CHANNELS), spec.channels, 1)


class FlowTrainer(AllTrainer):
    """訓練步驟和 2.0.0 相同，只是換成 `FlowNet`。"""

    def __init__(self, items: Labelled, spec: NetSpec, device: torch.device) -> None:
        super().__init__(items, spec, device)
        extra = np.arange(len(flow.CHANNELS)) + len(CHANNELS)
        self._order = torch.tensor([*MIRROR_ORDER, *extra.tolist()], device=device)
        self._flow_sign = torch.tensor([*MIRROR_SIGN, *flow.CHANNEL_SIGN.tolist()], device=device)

    def _logits(self, model: nn.Module, row: Tensor, side: Tensor) -> Tensor:
        windows = self._windows[row]
        flipped = windows[:, self._order] * self._flow_sign[:, None]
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
        model = FlowNet(spec, extras.shape[1]).to(self._device)
        first = self._fit(model, self._bars(bars.train), self._bars(bars.validation), spec.pretrain)
        second = self._fit(
            model, self._events(events.train), self._events(events.validation), spec.finetune
        )
        row = torch.from_numpy(data.event_row).to(self._device)
        side = torch.from_numpy(data.event_side).to(self._device)
        scores = torch.sigmoid(self._predict(model, row, side)).cpu().numpy().astype(np.float64)
        state = {name: value.cpu() for name, value in model.state_dict().items()}
        return Trained(scores, (first, second), state, scaler)
