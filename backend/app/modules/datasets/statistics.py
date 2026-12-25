"""資料集的統計：有多少 Setup、結果如何分布、每一段切分的大小與範圍。

這裡的數字是「規則找到的 Setup 在歷史資料上的標籤結果」，用來檢查資料集，不是策略績效：
沒有部位大小、沒有同時持倉的限制，同一段行情也可能被好幾個 Setup 重複計算。
勝率只算有成交的樣本（停利 / 有成交的筆數）；持有到期一律不算停利，即使到期時是賺的。
"""

from collections import Counter
from collections.abc import Callable, Iterable, Sequence
from typing import Any

from app.modules.datasets.assembly import AssembledDataset
from app.modules.datasets.recipe import DatasetRecipe
from app.modules.datasets.records import DatasetSample
from app.modules.datasets.splits import SplitRole
from app.modules.labels.types import LabelOutcome
from app.modules.setups.types import SetupStatus

UNKNOWN = "unknown"
NO_SESSION = "none"
_SEGMENTS = (SplitRole.TRAIN, SplitRole.VALIDATION, SplitRole.TEST)

Keys = Callable[[DatasetSample], Iterable[str]]


def _mean(values: Sequence[float]) -> float | None:
    return sum(values) / len(values) if values else None


def outcome_summary(samples: Sequence[DatasetSample]) -> dict[str, Any]:
    """一組有效樣本的結果分布。"""
    outcomes = Counter(item.label.outcome for item in samples if item.label is not None)
    traded = [item.label for item in samples if item.label is not None and item.is_traded]
    wins = outcomes[LabelOutcome.TP_FIRST]
    return {
        "samples": len(samples),
        "traded": len(traded),
        **{outcome.value: outcomes[outcome] for outcome in LabelOutcome},
        "win_rate": wins / len(traded) if traded else None,
        "avg_r": _mean([label.realized_r for label in traded if label.realized_r is not None]),
        "avg_r_net": _mean(
            [label.realized_r_net for label in traded if label.realized_r_net is not None]
        ),
    }


def _breakdown(samples: Sequence[DatasetSample], keys: Keys) -> dict[str, Any]:
    """依 `keys` 分組；一筆樣本可以屬於好幾組（例如同時在兩個時段內）。"""
    groups: dict[str, list[DatasetSample]] = {}
    for item in samples:
        for key in keys(item):
            groups.setdefault(key, []).append(item)
    return {key: outcome_summary(groups[key]) for key in sorted(groups)}


def _setup_counts(samples: Sequence[DatasetSample]) -> dict[str, Any]:
    by_definition: dict[str, Counter[SetupStatus]] = {}
    for item in samples:
        by_definition.setdefault(item.setup.definition, Counter())[item.setup.status] += 1
    statuses = Counter(item.setup.status for item in samples)
    symbols = Counter(item.symbol for item in samples)
    return {
        "total": len(samples),
        "by_status": {status.value: statuses[status] for status in SetupStatus},
        "by_symbol": {symbol: symbols[symbol] for symbol in sorted(symbols)},
        "by_definition": {
            name: {status.value: counts[status] for status in SetupStatus}
            for name, counts in sorted(by_definition.items())
        },
    }


def _sample_breakdown(valid: Sequence[DatasetSample]) -> dict[str, Any]:
    return {
        "overall": outcome_summary(valid),
        "by_symbol": _breakdown(valid, lambda item: (item.symbol,)),
        "by_definition": _breakdown(valid, lambda item: (item.setup.definition,)),
        "by_timeframe": _breakdown(valid, lambda item: (item.setup.timeframe.value,)),
        "by_direction": _breakdown(valid, lambda item: (item.setup.direction.value,)),
        "by_session": _breakdown(valid, lambda item: item.sample.sessions or (NO_SESSION,)),
        "by_trend": _breakdown(
            valid, lambda item: (trend.value if (trend := item.sample.regime.trend) else UNKNOWN,)
        ),
        "by_volatility": _breakdown(
            valid,
            lambda item: (
                volatility.value if (volatility := item.sample.regime.volatility) else UNKNOWN,
            ),
        ),
    }


def _segment(members: Sequence[DatasetSample]) -> dict[str, Any]:
    moments = [item.setup.detected_at for item in members]
    return {
        **outcome_summary(members),
        "start": min(moments).isoformat(),
        "end": max(moments).isoformat(),
    }


def _split_summary(dataset: AssembledDataset, recipe: DatasetRecipe) -> dict[str, Any]:
    valid = [item for item in dataset.samples if item.is_valid]
    by_role = {
        role: [item for item in valid if item.role is role]
        for role in (*_SEGMENTS, SplitRole.PURGED)
    }
    return {
        "available": dataset.split_problem is None,
        "problem": dataset.split_problem,
        "embargo_hours": recipe.split.embargo_hours,
        **{role.value: _segment(by_role[role]) if by_role[role] else None for role in _SEGMENTS},
        "purged": len(by_role[SplitRole.PURGED]),
        "unassigned": sum(item.role is None for item in valid),
    }


def class_balance(samples: Sequence[DatasetSample]) -> dict[str, Any]:
    """訓練集裡「停利」與「其他」的比例，以及讓兩類總權重相等的類別權重。

    只看訓練集、只看有成交的樣本：類別權重如果用到驗證集或測試集的分布，就是洩漏。
    """
    traded = [item for item in samples if item.role is SplitRole.TRAIN and item.is_traded]
    wins = sum(item.label is not None and item.label.is_win is True for item in traded)
    others = len(traded) - wins
    weights = None
    if wins and others:
        weights = {"win": len(traded) / (2 * wins), "other": len(traded) / (2 * others)}
    return {
        "wins": wins,
        "others": others,
        "win_share": wins / len(traded) if traded else None,
        "class_weights": weights,
    }


def feature_summary(valid: Sequence[DatasetSample]) -> dict[str, Any]:
    """特徵的名稱、哪些特徵只有部分定義才有，以及每個特徵的缺值比例（只列出有缺的）。

    每個 Setup 定義有自己的條件特徵（`cond_*`），別的定義的樣本沒有這個欄位——那是「不適用」，
    不是缺值。缺值比例只在「有這個欄位的樣本」裡計算。
    """
    rows = [
        (item.setup.definition, item.sample.features)
        for item in valid
        if item.sample.features is not None
    ]
    definitions = {definition for definition, _ in rows}
    owners: dict[str, set[str]] = {}
    present: Counter[str] = Counter()
    empty: Counter[str] = Counter()
    for definition, row in rows:
        for name, value in row.items():
            owners.setdefault(name, set()).add(definition)
            present[name] += 1
            empty[name] += value is None
    names = sorted(owners)
    return {
        "count": len(names),
        "names": names,
        "definition_specific": {
            name: sorted(owners[name]) for name in names if owners[name] != definitions
        },
        "missing_ratio": {name: empty[name] / present[name] for name in names if empty[name]},
    }


def _label_summary(valid: Sequence[DatasetSample]) -> dict[str, Any]:
    labels = [item.label for item in valid if item.label is not None]
    resolutions = Counter(label.resolution.value for label in labels)
    return {
        "resolution": {name: resolutions[name] for name in sorted(resolutions)},
        "with_notes": sum(bool(label.notes) for label in labels),
    }


def _walk_forward(dataset: AssembledDataset, recipe: DatasetRecipe) -> dict[str, Any] | None:
    if recipe.split.walk_forward_folds == 0:
        return None
    return {
        "mode": recipe.split.walk_forward_mode,
        "problem": dataset.walk_forward_problem,
        "folds": [fold.to_dict() for fold in dataset.walk_forward],
    }


def dataset_statistics(dataset: AssembledDataset, recipe: DatasetRecipe) -> dict[str, Any]:
    """整個資料集的統計（可以直接序列化成 JSON）。"""
    samples = dataset.samples
    valid = [item for item in samples if item.is_valid]
    moments = [item.setup.detected_at for item in samples]
    return {
        "setups": _setup_counts(samples),
        "samples": _sample_breakdown(valid),
        "splits": _split_summary(dataset, recipe),
        "walk_forward": _walk_forward(dataset, recipe),
        "class_balance": class_balance(valid),
        "features": feature_summary(valid),
        "labels": _label_summary(valid),
        "period": {
            "first_detected_at": min(moments).isoformat() if moments else None,
            "last_detected_at": max(moments).isoformat() if moments else None,
        },
    }
