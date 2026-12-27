"""固定下來的模型：存檔、核對與評分。需要 PyTorch。一律用 CPU 評分，每次的結果才會相同。"""

import hashlib
from collections.abc import Sequence
from pathlib import Path

import numpy as np
import torch
from numpy.typing import NDArray

from app.modules.pattern_net.network import PatternNet
from app.modules.pattern_net.spec import NetSpec


class FrozenModelError(Exception):
    """模型檔案和固定時的不同。"""


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def load_models(folder: Path, files: dict[str, str], spec: NetSpec) -> list[PatternNet]:
    """`files`：檔名與固定時的雜湊。"""
    models = []
    for name, expected in files.items():
        path = folder / name
        if not path.is_file() or digest(path) != expected:
            raise FrozenModelError(f"{name} 不見了，或內容和固定時不同")
        model = PatternNet(spec)
        model.load_state_dict(torch.load(path, map_location="cpu", weights_only=True))
        models.append(model.eval())
    return models


def score(
    models: Sequence[PatternNet], windows: NDArray[np.float32], context: NDArray[np.float32]
) -> NDArray[np.float64]:
    """每個模型的命中機率取平均。`windows` 要先依預測方向翻轉。"""
    if not len(windows):
        return np.empty(0)
    with torch.no_grad():
        inputs = torch.from_numpy(windows), torch.from_numpy(context)
        runs = [torch.sigmoid(model(*inputs)).numpy().astype(np.float64) for model in models]
    result: NDArray[np.float64] = np.mean(runs, axis=0)
    return result
