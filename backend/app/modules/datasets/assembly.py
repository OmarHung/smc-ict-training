"""資料集的組裝：把各個商品的建置結果合成一個資料集。純運算，不碰資料庫。

1. **篩選**：依配方的條件（方向、時段、市場狀態）決定哪些 Setup 收進資料集。條件全部是
   Setup 成立當下就知道的事。
2. **切分**：所有商品的樣本放在一起，依成立時間切成訓練 / 驗證 / 測試（絕不隨機洗牌）。
   不同商品的價格高度相關，所以時間的界線是全部商品共用的；標籤區間跨越（或太靠近）下一段
   起點的樣本會被剔除（purge / embargo，見 `splits.py`）。
   參加切分的是「有效、而且結果已經知道」的 Setup，包含沒有成交的；結果還不知道的不參加。
3. **權重**：成交過的樣本，依它的標籤區間與同一個商品其他樣本重疊的程度給權重（平均唯一性）。
   同一段行情被好幾個 Setup 重複使用時，每一筆的權重都會變小。
4. **Walk-forward**（選用）：記下每一折的筆數與時間範圍；每一折同樣套用 purge / embargo。
5. **內容雜湊**：見 `records.py`。

樣本太少、切不出三段時不會失敗：資料集照樣建立，只是沒有切分，原因記在 `split_problem`。
"""

from collections.abc import Sequence
from dataclasses import dataclass, replace
from datetime import datetime
from typing import Any

from app.modules.datasets.builder import SymbolBuild
from app.modules.datasets.recipe import DatasetRecipe, SplitSettings
from app.modules.datasets.records import DatasetSample, content_checksum, require_finite_features
from app.modules.datasets.splits import (
    SampleSpan,
    SplitAssignment,
    SplitRole,
    average_uniqueness,
    chronological_split,
    find_overlaps,
    walk_forward_splits,
)

_EPSILON = 1e-9


@dataclass(frozen=True, slots=True)
class FoldSummary:
    """Walk-forward 的一折。時間是樣本的成立時間。"""

    fold: int
    train: int
    test: int
    purged: int
    train_start: datetime
    train_end: datetime
    test_start: datetime
    test_end: datetime

    def to_dict(self) -> dict[str, Any]:
        return {
            "fold": self.fold,
            "train": self.train,
            "test": self.test,
            "purged": self.purged,
            "train_start": self.train_start.isoformat(),
            "train_end": self.train_end.isoformat(),
            "test_start": self.test_start.isoformat(),
            "test_end": self.test_end.isoformat(),
        }


@dataclass(frozen=True, slots=True)
class AssembledDataset:
    samples: tuple[DatasetSample, ...]
    """依（成立時間, 商品, Setup 識別碼）排序。"""
    split_problem: str | None
    """沒有切分的原因；有切分時為 None。"""
    walk_forward: tuple[FoldSummary, ...]
    walk_forward_problem: str | None
    leaks: tuple[str, ...]
    """切分結果的時間洩漏檢查（`find_overlaps`）；空的代表沒有問題。"""
    checksum: str


def _select(recipe: DatasetRecipe, builds: Sequence[SymbolBuild]) -> list[DatasetSample]:
    symbols = [build.symbol for build in builds]
    if len(symbols) != len(set(symbols)):
        raise ValueError("同一個商品的建置結果重複")
    unexpected = sorted(set(symbols) - set(recipe.symbols))
    if unexpected:
        raise ValueError(f"配方裡沒有這些商品：{', '.join(unexpected)}")
    selected = [
        DatasetSample(build.symbol, sample)
        for build in builds
        for sample in build.samples
        if recipe.filters.accepts(sample.setup.direction, sample.sessions, sample.regime)
    ]
    identifiers = [item.setup.setup_id for item in selected]
    if len(identifiers) != len(set(identifiers)):
        raise ValueError("Setup 識別碼重複：同一個 Setup 不可以出現兩次")
    selected.sort(key=lambda item: (item.setup.detected_at, item.symbol, item.setup.setup_id))
    return selected


def _split(
    settings: SplitSettings, spans: Sequence[SampleSpan]
) -> tuple[list[SplitAssignment], str | None]:
    try:
        assignments = chronological_split(
            spans,
            train=settings.train,
            validation=settings.validation,
            test=settings.test,
            embargo=settings.embargo,
        )
    except ValueError as exc:
        return [], str(exc)
    return assignments, None


def _weights(samples: Sequence[DatasetSample]) -> dict[str, float]:
    """成交過的樣本的平均唯一性：每個商品、切分的每一段分開計算。

    權重描述的是「同一段裡一起使用的樣本」互相重疊多少。被排除（PURGED）的樣本不會拿來
    訓練或評估，所以沒有權重，也不稀釋別人；沒有切分成功時所有樣本算同一段。
    """
    groups: dict[tuple[str, SplitRole | None], list[SampleSpan]] = {}
    for item in samples:
        span = item.span
        if item.is_traded and span is not None and item.role is not SplitRole.PURGED:
            groups.setdefault((item.symbol, item.role), []).append(span)
    weights: dict[str, float] = {}
    for spans in groups.values():
        weights.update(average_uniqueness(spans))
    return weights


def _fold_summary(
    fold: int, members: Sequence[SplitAssignment], starts: dict[str, datetime]
) -> FoldSummary:
    trained = sorted(starts[item.sample_id] for item in members if item.role is SplitRole.TRAIN)
    tested = sorted(starts[item.sample_id] for item in members if item.role is SplitRole.TEST)
    return FoldSummary(
        fold=fold,
        train=len(trained),
        test=len(tested),
        purged=sum(item.role is SplitRole.PURGED for item in members),
        train_start=trained[0],
        train_end=trained[-1],
        test_start=tested[0],
        test_end=tested[-1],
    )


def _walk_forward(
    settings: SplitSettings, spans: Sequence[SampleSpan]
) -> tuple[tuple[FoldSummary, ...], list[SplitAssignment], str | None]:
    folds = settings.walk_forward_folds
    if folds == 0:
        return (), [], None
    test_size = int(len(spans) * (1 - settings.walk_forward_min_train) / folds + _EPSILON)
    if test_size < 1:
        problem = f"樣本太少（{len(spans)} 筆）：分成 {folds} 折之後，每一折的測試區塊不到 1 筆"
        return (), [], problem
    try:
        assignments = walk_forward_splits(
            spans,
            folds=folds,
            test_size=test_size,
            min_train_size=len(spans) - folds * test_size,
            mode=settings.walk_forward_mode,
            embargo=settings.embargo,
        )
    except ValueError as exc:
        return (), [], str(exc)
    starts = {span.sample_id: span.start for span in spans}
    summaries = tuple(
        _fold_summary(fold, [item for item in assignments if item.fold == fold], starts)
        for fold in range(folds)
    )
    return summaries, assignments, None


def assemble(recipe: DatasetRecipe, builds: Sequence[SymbolBuild]) -> AssembledDataset:
    """把各個商品的建置結果合成一個資料集。輸入的順序不影響結果。"""
    selected = _select(recipe, builds)
    require_finite_features(selected)
    spans = [span for span in (item.span for item in selected if item.is_valid) if span is not None]
    assignments, split_problem = _split(recipe.split, spans)
    placed = {item.sample_id: item for item in assignments}
    assigned = [
        replace(
            item,
            role=placed[item.setup.setup_id].role if item.setup.setup_id in placed else None,
            purge_reason=(
                placed[item.setup.setup_id].reason if item.setup.setup_id in placed else None
            ),
        )
        for item in selected
    ]
    weights = _weights(assigned)
    samples = tuple(replace(item, weight=weights.get(item.setup.setup_id)) for item in assigned)
    folds, fold_assignments, fold_problem = _walk_forward(recipe.split, spans)
    leaks = find_overlaps(spans, [*assignments, *fold_assignments])
    return AssembledDataset(
        samples=samples,
        split_problem=split_problem,
        walk_forward=folds,
        walk_forward_problem=fold_problem,
        leaks=tuple(leaks),
        checksum=content_checksum(samples),
    )
