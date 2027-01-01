"""An OHLCV-only detector for new bullish and bearish FVGs and Order Blocks."""

import torch
from torch import Tensor, nn

from app.modules.pattern_detector.data import CHANNELS, WINDOW
from app.modules.pattern_net.network import ResidualBlock
from app.modules.pattern_net.spec import NetSpec

CHANNEL_COUNT = len(CHANNELS)
RECENT_BARS = 3
WIDTH = 24
DILATIONS = (1, 3, 9, 27)


def normalize(windows: Tensor) -> Tensor:
    """Scale every window independently. The five raw OHLCV columns are the only input."""
    ohlc, volumes = windows[..., :4], windows[..., 4:]
    close = ohlc[:, -1:, 3:4]
    scale = (ohlc[..., 1:2] - ohlc[..., 2:3]).mean(dim=1, keepdim=True)
    price = (ohlc - close) / torch.maximum(scale, close * 1e-6)
    relative_volume = torch.log1p(volumes / volumes.mean(dim=1, keepdim=True).clamp_min(1e-12))
    return torch.cat((price, relative_volume), dim=-1).float()


class CandleDetector(nn.Module):
    """One classification logit per pattern/direction, at the final candle's close."""

    def __init__(self) -> None:
        super().__init__()
        options = NetSpec(channels=WIDTH, dropout=0.08)
        recent_size = RECENT_BARS * CHANNEL_COUNT
        self.fvg = nn.Sequential(nn.Linear(recent_size, 48), nn.GELU(), nn.Linear(48, 2))
        self.structure = nn.Sequential(
            nn.Conv1d(CHANNEL_COUNT, WIDTH, 1),
            *(ResidualBlock(options, dilation) for dilation in DILATIONS),
        )
        self.order_block = nn.Sequential(
            nn.Linear(WIDTH * 3 + recent_size, 48), nn.GELU(), nn.Linear(48, 2)
        )

    def forward(self, ohlcv: Tensor) -> Tensor:
        if ohlcv.ndim != 3 or ohlcv.shape[1:] != (WINDOW, CHANNEL_COUNT):
            raise ValueError(f"Expected (batch, {WINDOW}, {CHANNEL_COUNT}) raw OHLCV")
        x = normalize(ohlcv)
        recent = x[:, -RECENT_BARS:].flatten(1)
        encoded = self.structure(x.transpose(1, 2).contiguous())
        order_input = torch.cat((encoded[:, :, -1], encoded.mean(2), encoded.amax(2), recent), 1)
        return torch.cat((self.fvg(recent), self.order_block(order_input)), 1)
