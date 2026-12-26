"""訓練測試用的合成樣本：特徵與結果之間的關係是已知的，所以可以檢查模型有沒有學到。

- `signal_0` 越大越容易停利、`signal_1` 越大越容易停損；`noise_*` 與結果無關。
- `cond_a_only` 只有定義 `alpha` 的樣本才有（其他定義是空值），模擬各定義專屬的條件特徵。
- 樣本每小時一筆，標籤在 30 分鐘後確定，所以切分之間沒有重疊。
"""

from dataclasses import replace
from datetime import UTC, datetime, timedelta

import numpy as np
import pytest

from app.modules.training.algorithms import unavailable_reason
from app.modules.training.samples import TrainingSample
from app.modules.training.spec import Algorithm

T0 = datetime(2026, 1, 1, tzinfo=UTC)
FEATURE_NAMES = ("signal_0", "signal_1", "noise_0", "noise_1", "risk_reward", "cond_a_only")
DEFINITIONS = ("alpha", "beta")
LABEL_DELAY = timedelta(minutes=30)
COST_R = 0.1


def _split(index: int, count: int) -> str:
    if index < count * 0.7:
        return "train"
    return "validation" if index < count * 0.85 else "test"


def _outcome(rng: np.random.Generator, logit: float, timeout_share: float) -> str:
    if rng.random() < timeout_share:
        return "time_expired"
    return "tp_first" if rng.random() < 1.0 / (1.0 + np.exp(-logit)) else "sl_first"


def _result(rng: np.random.Generator, outcome: str, risk_reward: float) -> dict[str, float | int]:
    gross = {"tp_first": risk_reward, "sl_first": -1.0}.get(outcome, float(rng.normal(0.0, 0.3)))
    return {
        "realized_r_net": gross - COST_R,
        "mfe_r": max(gross, 0.0) + float(rng.random()) * 0.5,
        "mae_r": max(-gross, 0.0) + float(rng.random()) * 0.3,
        "bars_held": int(rng.integers(1, 40)),
    }


def make_samples(
    count: int = 600,
    *,
    seed: int = 0,
    signal: float = 1.5,
    timeout_share: float = 0.05,
    missing_share: float = 0.1,
    train_bias: float = 0.0,
    train_timeout_share: float | None = None,
) -> list[TrainingSample]:
    """`count` 筆有成交的樣本，依時間排序；`signal = 0` 時特徵與結果完全無關。

    `train_bias` 只加在訓練集的停利傾向上、`train_timeout_share` 只改訓練集持有到期的比例：
    用來模擬「類別比例在訓練集之後改變」，這種改變與特徵無關。
    """
    rng = np.random.default_rng(seed)
    samples: list[TrainingSample] = []
    for index in range(count):
        values = rng.normal(size=4)
        definition = DEFINITIONS[index % len(DEFINITIONS)]
        risk_reward = float(rng.choice([1.5, 2.0, 3.0]))
        features: dict[str, float | None] = {
            "signal_0": float(values[0]),
            "signal_1": float(values[1]),
            "noise_0": float(values[2]) if rng.random() >= missing_share else None,
            "noise_1": float(values[3]),
            "risk_reward": risk_reward,
            "cond_a_only": float(rng.random() < 0.5) if definition == "alpha" else None,
        }
        split = _split(index, count)
        is_train = split == "train"
        logit = signal * (values[0] - values[1]) - 0.5 + (train_bias if is_train else 0.0)
        timeouts = train_timeout_share if is_train and train_timeout_share is not None else None
        outcome = _outcome(rng, logit, timeout_share if timeouts is None else timeouts)
        detected_at = T0 + timedelta(hours=index)
        samples.append(
            TrainingSample(
                setup_id=f"s{index:05d}",
                definition=definition,
                symbol="BTC-USDT-SWAP" if index % 3 else "ETH-USDT-SWAP",
                direction="long" if index % 2 else "short",
                detected_at=detected_at,
                split=split,
                sample_weight=float(rng.uniform(0.5, 1.0)),
                features=features,
                outcome=outcome,
                label_end_time=detected_at + LABEL_DELAY,
                **_result(rng, outcome, risk_reward),
            )
        )
    return samples


def untraded(sample: TrainingSample) -> TrainingSample:
    """同一筆樣本但沒有成交：沒有結果，也沒有權重。"""
    return replace(
        sample,
        outcome="cancelled",
        sample_weight=None,
        realized_r_net=None,
        mfe_r=None,
        mae_r=None,
        bars_held=None,
    )


def require_algorithm(algorithm: Algorithm) -> None:
    """這個環境不能使用 `algorithm` 時跳過測試，並說明原因。"""
    reason = unavailable_reason(algorithm)
    if reason:
        pytest.skip(reason)
