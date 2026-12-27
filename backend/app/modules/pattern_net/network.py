"""小型的一維卷積網路（約三萬個參數）。需要 PyTorch，只在訓練環境匯入。"""

import torch
from torch import Tensor, nn

from app.modules.pattern_net.dataset import CHANNELS, CONTEXT
from app.modules.pattern_net.spec import NetSpec

NORM_GROUPS = 4


class ResidualBlock(nn.Module):
    def __init__(self, spec: NetSpec, dilation: int) -> None:
        super().__init__()
        padding = dilation * (spec.kernel - 1) // 2
        self.layers = nn.Sequential(
            nn.GroupNorm(NORM_GROUPS, spec.channels),
            nn.GELU(),
            nn.Conv1d(
                spec.channels, spec.channels, spec.kernel, padding=padding, dilation=dilation
            ),
            nn.Dropout(spec.dropout),
        )

    def forward(self, x: Tensor) -> Tensor:
        return x + self.layers(x)


class PatternNet(nn.Module):
    """輸入一段 K 線與當下的環境，輸出「先往預測方向走」的 logit。

    整個視窗都是過去的資料，所以卷積可以左右都看，不會看到未來。
    """

    def __init__(self, spec: NetSpec) -> None:
        super().__init__()
        self.stem = nn.Conv1d(len(CHANNELS), spec.channels, 1)
        self.blocks = nn.Sequential(*(ResidualBlock(spec, item) for item in spec.dilations))
        self.head = nn.Sequential(
            nn.Linear(2 * spec.channels + len(CONTEXT), spec.channels),
            nn.GELU(),
            nn.Dropout(spec.dropout),
            nn.Linear(spec.channels, 1),
        )

    def forward(self, windows: Tensor, context: Tensor) -> Tensor:
        x = self.blocks(self.stem(windows))
        pooled = torch.cat([x.mean(dim=2), x[:, :, -1], context], dim=1)
        output: Tensor = self.head(pooled).squeeze(1)
        return output
