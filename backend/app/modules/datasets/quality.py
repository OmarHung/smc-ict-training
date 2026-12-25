"""資料集的品質檢查：資料集建好之後，自動檢查它能不能拿來訓練。

每一項檢查的結果是 `pass`、`warn` 或 `fail`：

- `fail`：資料集有結構性的問題（切不出訓練 / 驗證 / 測試、切分有時間洩漏、特徵欄位不一致、
  時間順序不對），不應該拿來訓練。
- `warn`：可以用，但使用前應該知道（樣本太少、類別偏一邊、太多結果是保守假設……）。

門檻是經驗上的起點，不是保證：通過檢查只代表沒有發現這些已知的問題。
"""

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any, Literal

from app.modules.datasets.assembly import AssembledDataset
from app.modules.datasets.records import DatasetSample
from app.modules.datasets.splits import SplitRole
from app.modules.datasets.statistics import class_balance, feature_summary
from app.modules.labels.types import LabelOutcome, LabelResolution

Status = Literal["pass", "warn", "fail"]

MIN_TRAIN_TRADES = 200
"""訓練集裡有成交的樣本少於這個數量就提醒：樣本少，模型很容易只是記住雜訊。"""
MIN_CLASS_SHARE = 0.2
"""訓練集裡停利（或非停利）的比例低於這個值就提醒類別不平衡。"""
MAX_FEATURE_MISSING = 0.5
MAX_UNKNOWN_SHARE = 0.05
MAX_CONSERVATIVE_SHARE = 0.1
MAX_LISTED = 10
MAX_DETAIL_LENGTH = 500
# 由輕到重
_STATUS_ORDER: tuple[Status, ...] = ("pass", "warn", "fail")


@dataclass(frozen=True, slots=True)
class QualityCheck:
    name: str
    status: Status
    detail: str

    def to_dict(self) -> dict[str, Any]:
        return {"name": self.name, "status": self.status, "detail": self.detail}


def overall_status(checks: Sequence[QualityCheck]) -> Status:
    """整體結果是最嚴重的那一項。"""
    return max((item.status for item in checks), key=_STATUS_ORDER.index, default=_STATUS_ORDER[0])


def _check(name: str, status: Status, detail: str) -> QualityCheck:
    return QualityCheck(name, status, detail[:MAX_DETAIL_LENGTH])


def _listed(names: Sequence[str]) -> str:
    shown = "、".join(names[:MAX_LISTED])
    return f"{shown} 等 {len(names)} 個" if len(names) > MAX_LISTED else shown


def _time_problem(item: DatasetSample) -> str | None:
    label, detected = item.label, item.setup.detected_at
    if label is None:
        return None
    if label.entry_time is not None and label.entry_time < detected:
        return "成交時間早於 Setup 成立的時間"
    if label.label_end_time is not None and label.label_end_time < detected:
        return "標籤結束時間早於 Setup 成立的時間"
    if (
        label.entry_time is not None
        and label.exit_time is not None
        and label.exit_time < label.entry_time
    ):
        return "出場時間早於成交時間"
    return None


def _time_order(samples: Sequence[DatasetSample]) -> QualityCheck:
    moments = [item.setup.detected_at for item in samples]
    if moments != sorted(moments):
        return _check("time_order", "fail", "樣本沒有依成立時間排序")
    problems = [
        f"{item.setup.setup_id}：{problem}" for item in samples if (problem := _time_problem(item))
    ]
    if problems:
        return _check(
            "time_order", "fail", f"{len(problems)} 筆樣本的時間順序不對，例如 {problems[0]}"
        )
    return _check("time_order", "pass", "標籤使用的資料都在 Setup 成立之後")


def _feature_schema(valid: Sequence[DatasetSample]) -> QualityCheck:
    without = sum(item.sample.features is None for item in valid)
    if without:
        return _check("feature_schema", "fail", f"{without} 筆有效的樣本沒有特徵")
    schemas: dict[str, set[frozenset[str]]] = {}
    for item in valid:
        schemas.setdefault(item.setup.definition, set()).add(frozenset(item.sample.features or ()))
    inconsistent = sorted(name for name, found in schemas.items() if len(found) > 1)
    if inconsistent:
        return _check(
            "feature_schema",
            "fail",
            f"同一個 Setup 定義的樣本，特徵欄位不一致：{_listed(inconsistent)}",
        )
    summary = feature_summary(valid)
    specific = len(summary["definition_specific"])
    if specific == 0:
        return _check("feature_schema", "pass", f"每一筆樣本都有同樣的 {summary['count']} 個特徵")
    return _check(
        "feature_schema",
        "pass",
        f"共 {summary['count']} 個特徵，同一個 Setup 定義的樣本欄位一致；"
        f"其中 {specific} 個是只有部分定義才有的條件特徵（其他定義的樣本沒有這個欄位）",
    )


def _feature_missing(valid: Sequence[DatasetSample]) -> QualityCheck:
    ratios = feature_summary(valid)["missing_ratio"]
    mostly_missing = sorted(name for name, ratio in ratios.items() if ratio > MAX_FEATURE_MISSING)
    if mostly_missing:
        return _check(
            "feature_missing",
            "warn",
            f"有這些特徵的樣本裡，超過 {MAX_FEATURE_MISSING:.0%} 沒有值：{_listed(mostly_missing)}",
        )
    return _check("feature_missing", "pass", f"{len(ratios)} 個特徵有缺值，都沒有超過一半")


def _split(dataset: AssembledDataset, valid: Sequence[DatasetSample]) -> QualityCheck:
    if dataset.split_problem is not None:
        return _check("split", "fail", f"沒有切分：{dataset.split_problem}")
    counts = {role: sum(item.role is role for item in valid) for role in SplitRole}
    return _check(
        "split",
        "pass",
        f"訓練 {counts[SplitRole.TRAIN]} 筆、驗證 {counts[SplitRole.VALIDATION]} 筆、"
        f"測試 {counts[SplitRole.TEST]} 筆；因為標籤區間跨越邊界剔除 {counts[SplitRole.PURGED]} 筆",
    )


def _split_leakage(dataset: AssembledDataset) -> QualityCheck:
    if dataset.leaks:
        return _check(
            "split_leakage",
            "fail",
            f"切分有 {len(dataset.leaks)} 處時間上的洩漏，例如 {dataset.leaks[0]}",
        )
    return _check("split_leakage", "pass", "較早一段的標籤區間都沒有伸進下一段")


def _walk_forward(dataset: AssembledDataset) -> QualityCheck | None:
    if dataset.walk_forward_problem is not None:
        return _check("walk_forward", "warn", f"沒有 walk-forward：{dataset.walk_forward_problem}")
    if not dataset.walk_forward:
        return None
    return _check("walk_forward", "pass", f"{len(dataset.walk_forward)} 折")


def _label_coverage(valid: Sequence[DatasetSample]) -> QualityCheck:
    outcomes = [item.label.outcome for item in valid if item.label is not None]
    incomplete = outcomes.count(LabelOutcome.INCOMPLETE)
    invalid = outcomes.count(LabelOutcome.INVALID_SETUP)
    detail = (
        f"{incomplete} 筆樣本的結果還不知道（資料到此為止）、{invalid} 筆的交易計畫不合理；"
        "這些樣本沒有參加切分"
    )
    unknown = incomplete + invalid
    if invalid or (valid and unknown / len(valid) > MAX_UNKNOWN_SHARE):
        return _check("label_coverage", "warn", detail)
    return _check("label_coverage", "pass", detail)


def _train_size(valid: Sequence[DatasetSample]) -> QualityCheck:
    trades = sum(item.role is SplitRole.TRAIN and item.is_traded for item in valid)
    if trades < MIN_TRAIN_TRADES:
        return _check(
            "train_size",
            "warn",
            f"訓練集只有 {trades} 筆有成交的樣本（建議至少 {MIN_TRAIN_TRADES} 筆）："
            "樣本少，模型很容易只是記住雜訊",
        )
    return _check("train_size", "pass", f"訓練集有 {trades} 筆有成交的樣本")


def _class_balance(valid: Sequence[DatasetSample]) -> QualityCheck:
    balance = class_balance(valid)
    share = balance["win_share"]
    if share is None:
        return _check("class_balance", "warn", "訓練集沒有任何有成交的樣本")
    detail = f"訓練集：停利 {balance['wins']} 筆、其他 {balance['others']} 筆（停利占 {share:.1%}）"
    if min(share, 1 - share) < MIN_CLASS_SHARE:
        return _check("class_balance", "warn", f"{detail}，類別不平衡，訓練時應使用類別權重")
    return _check("class_balance", "pass", detail)


def _conservative_labels(valid: Sequence[DatasetSample]) -> QualityCheck:
    traded = [item.label for item in valid if item.label is not None and item.is_traded]
    conservative = sum(
        label.resolution is LabelResolution.CONSERVATIVE_SAME_BAR for label in traded
    )
    share = conservative / len(traded) if traded else 0.0
    detail = (
        f"{conservative} 筆（{share:.1%}）的結果是保守假設："
        "同一根 K 線同時碰到停損與停利、無法分辨先後，視為停損"
    )
    if share > MAX_CONSERVATIVE_SHARE:
        return _check("conservative_labels", "warn", f"{detail}。加入較小時間框架的資料可以減少")
    return _check("conservative_labels", "pass", detail)


def quality_checks(dataset: AssembledDataset) -> tuple[QualityCheck, ...]:
    """對組裝好的資料集做所有檢查。市場資料本身的檢查（缺漏、涵蓋範圍）由建置服務另外加入。"""
    valid = [item for item in dataset.samples if item.is_valid]
    checks = (
        _time_order(dataset.samples),
        _feature_schema(valid),
        _feature_missing(valid),
        _split(dataset, valid),
        _split_leakage(dataset),
        _walk_forward(dataset),
        _label_coverage(valid),
        _train_size(valid),
        _class_balance(valid),
        _conservative_labels(valid),
    )
    return tuple(item for item in checks if item is not None)
