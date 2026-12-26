"""歷史 Setup 的統計：只用在 `as_of` 之前已經有結果的樣本。

「已經有結果」看的是標籤的 `label_end_time`（出場、取消或到期的那一刻），不是 Setup 成立的時刻：
在 `as_of` 之前成立、但當時還沒分出勝負的 Setup，結果屬於未來，不能算進來。
這些是假設性的結果（每個 Setup 都當作照計畫下單），不是任何帳戶的真實成交。
"""

from collections import Counter
from collections.abc import Iterable
from datetime import datetime
from typing import Any

import numpy as np

from app.core.bootstrap import bootstrap_mean
from app.core.trading import TradeDirection
from app.modules.datasets.builder import Sample
from app.modules.labels.types import LabelResult
from app.modules.tool_gateway.economics import CostRates, net_r

MIN_FOR_INTERVAL = 10
MIN_RELIABLE_SAMPLES = 30


def _is_mature(label: LabelResult | None, as_of: datetime) -> bool:
    return label is not None and label.label_end_time is not None and label.label_end_time <= as_of


def matured_samples(
    samples: Iterable[Sample],
    as_of: datetime,
    *,
    definition: str,
    direction: TradeDirection | None = None,
    trend: str | None = None,
) -> list[Sample]:
    def matches(sample: Sample) -> bool:
        regime = sample.regime.trend.value if sample.regime.trend else None
        return (
            sample.setup.definition == definition
            and (direction is None or sample.setup.direction is direction)
            and (trend is None or regime == trend)
            and _is_mature(sample.label, as_of)
        )

    return [sample for sample in samples if matches(sample)]


def setup_statistics(samples: Iterable[Sample], rates: CostRates) -> dict[str, Any]:
    """樣本數、成交比率、各種結果的次數、扣除成本後的平均 R 與它的信賴區間。

    算不出來的值是 None，不是 0。
    """
    known = [(sample.setup, sample.label) for sample in samples if sample.label is not None]
    labels = [label for _, label in known]
    filled = [label for label in labels if label.realized_r is not None]
    results = [net_r(setup, label, rates) for setup, label in known]
    net = np.array([value for value in results if value is not None], dtype=np.float64)
    wins = sum(1 for label in filled if label.is_win)
    return {
        "sample_count": len(labels),
        "filled_count": len(filled),
        "fill_probability": len(filled) / len(labels) if labels else None,
        "outcomes": dict(sorted(Counter(label.outcome.value for label in labels).items())),
        "tp_probability_given_fill": wins / len(filled) if filled else None,
        "expected_net_r": float(net.mean()) if filled else None,
        "expected_net_r_interval": (
            bootstrap_mean(net) if len(filled) >= MIN_FOR_INTERVAL else None
        ),
        "is_small_sample": len(filled) < MIN_RELIABLE_SAMPLES,
        "min_reliable_samples": MIN_RELIABLE_SAMPLES,
        "is_hypothetical": True,
        "costs_included": True,
    }
