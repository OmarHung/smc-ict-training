"""時間序列資料集的切分：訓練 / 驗證 / 測試依時間先後切開，絕不隨機洗牌。

每個樣本佔據一段時間 `[start, end]`：`start` 是樣本成立（特徵截止）的時刻，`end` 是它的標籤結果
變成已知的時刻（`LabelResult.label_end_time`）。只依 `start` 排序切開還不夠——較早那一段的樣本，
標籤可能要到下一段開始之後才有結果，等於用了下一段時間範圍內的價格。所以：

- **Purge**：較早那一段的樣本，`end` 晚於下一段第一個樣本的 `start` 就剔除（標成 `PURGED`）。
- **Embargo**：加大 purge 的範圍。`end + embargo` 晚於下一段第一個樣本的 `start` 就剔除，也就是
  兩段之間至少隔開 `embargo` 這麼久。只對「較早那一段」加嚴，下一段開頭的樣本不會被剔除。

「下一段第一個樣本」以切分的位置為準，即使它自己因為伸進再下一段而被剔除，邊界也不會往後移。
被剔除的樣本仍然會回傳（附原因），讓資料集可以記錄每個樣本的去向。
"""

import bisect
import math
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from enum import StrEnum
from typing import Literal, get_args

from app.core.timeframes import ensure_utc

WalkForwardMode = Literal["expanding", "rolling"]

# 比例乘上筆數時容許的浮點誤差（例如 0.29 × 100 = 28.999999999999996）
_EPSILON = 1e-9
# 比這個還小的比例沒有意義（要一百萬筆才分得到一筆），視為不合理
_MIN_SHARE = 1e-6
_NO_EMBARGO = timedelta(0)


@dataclass(frozen=True, slots=True)
class SampleSpan:
    sample_id: str
    start: datetime
    """樣本成立的時刻（特徵截止的時刻）。"""
    end: datetime
    """標籤結果變成已知的時刻，不早於 `start`。"""

    def __post_init__(self) -> None:
        ensure_utc(self.start)
        ensure_utc(self.end)
        if self.end < self.start:
            raise ValueError(
                f"樣本 {self.sample_id!r} 的 end（{self.end.isoformat()}）"
                f"早於 start（{self.start.isoformat()}）"
            )


class SplitRole(StrEnum):
    TRAIN = "train"
    VALIDATION = "validation"
    TEST = "test"
    PURGED = "purged"
    """標籤區間跨越（或太靠近）下一段的起點而被剔除，不屬於任何一段。"""


@dataclass(frozen=True, slots=True)
class SplitAssignment:
    sample_id: str
    role: SplitRole
    fold: int | None = None
    """walk-forward 的第幾折（從 0 起算，0 是最早的測試區塊）；單次切分為 None。"""
    reason: str | None = None
    """被剔除（`PURGED`）的原因。"""


_ROLE_NAMES = {SplitRole.TRAIN: "訓練集", SplitRole.VALIDATION: "驗證集", SplitRole.TEST: "測試集"}


def _require_unique_ids(samples: Sequence[SampleSpan]) -> None:
    seen: set[str] = set()
    for sample in samples:
        if sample.sample_id in seen:
            raise ValueError(f"sample_id 重複：{sample.sample_id!r}")
        seen.add(sample.sample_id)


def _in_time_order(samples: Iterable[SampleSpan]) -> list[SampleSpan]:
    """依 `start` 排序；同時成立的樣本依 `sample_id` 排序，結果與輸入的順序無關。"""
    ordered = sorted(samples, key=lambda sample: (sample.start, sample.sample_id))
    _require_unique_ids(ordered)
    return ordered


def _require_embargo(embargo: timedelta) -> None:
    if embargo < _NO_EMBARGO:
        raise ValueError(f"embargo 不可以是負的（收到 {embargo}）")


def _where(fold: int | None) -> str:
    return "單次切分" if fold is None else f"第 {fold} 折"


def _purge_reason(
    sample: SampleSpan, boundary: datetime, next_role: SplitRole, embargo: timedelta
) -> str | None:
    """`sample` 相對於下一段的起點 `boundary` 要不要剔除；要剔除時回傳原因。"""
    gap = boundary - sample.end
    if gap >= embargo:
        return None
    ended, start = sample.end.isoformat(), f"{_ROLE_NAMES[next_role]}的起點 {boundary.isoformat()}"
    if gap < _NO_EMBARGO:
        return f"標籤區間（到 {ended}）跨越{start}"
    return f"標籤區間的結尾（{ended}）與{start}相距不到 embargo（{embargo}）"


def _assign(
    members: Sequence[SampleSpan],
    role: SplitRole,
    fold: int | None,
    following: tuple[SplitRole, Sequence[SampleSpan]] | None,
    embargo: timedelta,
) -> list[SplitAssignment]:
    """把一段樣本標成 `role`；標籤區間跨越（或太靠近）下一段 `following` 起點的標成 `PURGED`。"""
    if following is None:
        return [SplitAssignment(sample.sample_id, role, fold) for sample in members]
    next_role, next_members = following
    boundary = next_members[0].start
    assignments: list[SplitAssignment] = []
    for sample in members:
        reason = _purge_reason(sample, boundary, next_role, embargo)
        kept_role = role if reason is None else SplitRole.PURGED
        assignments.append(SplitAssignment(sample.sample_id, kept_role, fold, reason))
    if assignments and all(item.role is SplitRole.PURGED for item in assignments):
        raise ValueError(
            f"{_where(fold)}：剔除標籤區間跨越邊界的樣本之後，{_ROLE_NAMES[role]}沒有剩下任何樣本"
            "（embargo 太長，或標籤區間比這一段還長）"
        )
    return assignments


def _require_shares(train: float, validation: float, test: float) -> None:
    is_validation_usable = validation == 0 or validation >= _MIN_SHARE
    if not (train >= _MIN_SHARE and test >= _MIN_SHARE and is_validation_usable):
        raise ValueError(
            "比例不正確：train 與 test 必須 > 0，validation 必須 >= 0"
            f"（收到 {train}、{validation}、{test}；小於 {_MIN_SHARE} 的比例視為不合理）"
        )
    total = train + validation + test
    if not math.isclose(total, 1.0, abs_tol=_EPSILON):
        raise ValueError(f"比例不正確：三段的比例總和必須是 1（收到 {total}）")


def _segment_sizes(count: int, validation: float, test: float) -> tuple[int, int, int]:
    """（訓練, 驗證, 測試）的筆數：驗證與測試是筆數 × 比例無條件捨去，其餘全部歸訓練。"""
    validation_size = math.floor(count * validation + _EPSILON)
    test_size = math.floor(count * test + _EPSILON)
    return count - validation_size - test_size, validation_size, test_size


def _minimum_count(validation: float, test: float) -> int:
    """每一段都至少有一筆所需要的最少樣本數。

    驗證與測試要「筆數 × 比例 >= 1」；訓練拿的是捨去之後剩下的，只要有樣本就不會是空的。
    """
    smallest_share = min(share for share in (validation, test) if share > 0)
    return math.ceil((1 - _EPSILON) / smallest_share)


def chronological_split(
    samples: Iterable[SampleSpan],
    *,
    train: float = 0.7,
    validation: float = 0.15,
    test: float = 0.15,
    embargo: timedelta = _NO_EMBARGO,
) -> list[SplitAssignment]:
    """依時間先後把樣本切成訓練 / 驗證 / 測試三段，回傳每個樣本的去向（依時間排序）。

    - 樣本依 `start` 排序（相同時依 `sample_id`），按筆數切開：驗證與測試各是「筆數 × 比例」
      無條件捨去，其餘歸訓練。`validation` 可以是 0（不要驗證集）；三個比例的總和必須是 1。
    - Purge 與 embargo 見模組說明：較早那一段的樣本，`end + embargo` 晚於下一段第一個樣本的
      `start` 就標成 `PURGED`。測試集後面沒有別的段，不會被剔除。
    - 樣本太少、有一段會是空的 → `ValueError`（訊息說明最少需要幾筆）；剔除之後訓練集或驗證集
      一筆不剩也是 `ValueError`。
    """
    _require_shares(train, validation, test)
    _require_embargo(embargo)
    ordered = _in_time_order(samples)
    train_size, validation_size, test_size = _segment_sizes(len(ordered), validation, test)
    if train_size < 1 or test_size < 1 or (validation > 0 and validation_size < 1):
        minimum = _minimum_count(validation, test)
        raise ValueError(
            f"樣本太少（{len(ordered)} 筆）：依目前的比例至少需要 {minimum} 筆，每一段才不會是空的"
        )
    test_start = train_size + validation_size
    segments = [
        (SplitRole.TRAIN, ordered[:train_size]),
        (SplitRole.VALIDATION, ordered[train_size:test_start]),
        (SplitRole.TEST, ordered[test_start:]),
    ]
    present = [segment for segment in segments if segment[1]]
    assignments: list[SplitAssignment] = []
    for position, (role, members) in enumerate(present):
        following = present[position + 1] if position + 1 < len(present) else None
        assignments.extend(_assign(members, role, None, following, embargo))
    return assignments


def _require_walk_forward_options(
    folds: int, test_size: int, min_train_size: int, mode: str
) -> None:
    counts = {"folds": folds, "test_size": test_size, "min_train_size": min_train_size}
    for name, value in counts.items():
        if value < 1:
            raise ValueError(f"{name} 必須 >= 1（收到 {value}）")
    if mode not in get_args(WalkForwardMode):
        raise ValueError(f"mode 必須是 expanding 或 rolling（收到 {mode!r}）")


def walk_forward_splits(
    samples: Iterable[SampleSpan],
    *,
    folds: int,
    test_size: int,
    min_train_size: int,
    mode: WalkForwardMode = "expanding",
    embargo: timedelta = _NO_EMBARGO,
) -> list[SplitAssignment]:
    """Walk-forward 切分：最後面的樣本排成 `folds` 個不重疊的測試區塊，每一折用它之前的樣本訓練。

    - 樣本依時間排序後，從最後面往前排 `folds` 個測試區塊，每塊 `test_size` 筆。第 0 折是最早的
      測試區塊。
    - 每一折的訓練集是測試區塊之前的樣本：`expanding` 用全部，`rolling` 只用最近
      `min_train_size` 筆。訓練集同樣套用 purge 與 embargo（見模組說明），所以實際可用的筆數
      可能比 `min_train_size` 少。
    - 回傳「每一折、每個樣本」一筆（同一個樣本在不同折可以是不同角色）；不屬於該折任何角色的
      樣本不回傳。
    - 第 0 折測試區塊之前的樣本不足 `min_train_size` 筆（剔除之前的筆數）→ `ValueError`；
      某一折的訓練集被剔除到一筆不剩也是 `ValueError`。
    """
    _require_walk_forward_options(folds, test_size, min_train_size, mode)
    _require_embargo(embargo)
    ordered = _in_time_order(samples)
    first_test = len(ordered) - folds * test_size
    if first_test < min_train_size:
        needed = folds * test_size + min_train_size
        raise ValueError(
            f"樣本太少（{len(ordered)} 筆）：{folds} 折 × 每折 {test_size} 筆測試，"
            f"加上第 0 折的 {min_train_size} 筆訓練，至少需要 {needed} 筆"
        )
    assignments: list[SplitAssignment] = []
    for fold in range(folds):
        test_start = first_test + fold * test_size
        train_start = 0 if mode == "expanding" else test_start - min_train_size
        tested = (SplitRole.TEST, ordered[test_start : test_start + test_size])
        trained = ordered[train_start:test_start]
        assignments.extend(_assign(trained, SplitRole.TRAIN, fold, tested, embargo))
        assignments.extend(_assign(tested[1], SplitRole.TEST, fold, None, embargo))
    return assignments


# ---- 檢查 ----
# （較早的一段, 較晚的一段）：較早那一段的標籤與成立時間都不可以晚於較晚那一段的起點
_ORDERED_PAIRS = (
    (SplitRole.TRAIN, SplitRole.VALIDATION),
    (SplitRole.TRAIN, SplitRole.TEST),
    (SplitRole.VALIDATION, SplitRole.TEST),
)


def _pair_problems(
    where: str, earlier: SplitRole, later: SplitRole, members: dict[SplitRole, list[SampleSpan]]
) -> list[str]:
    if not members[earlier] or not members[later]:
        return []
    earlier_name, later_name = _ROLE_NAMES[earlier], _ROLE_NAMES[later]
    first = min(members[later], key=lambda sample: sample.start)
    problems: list[str] = []
    crossing = [sample for sample in members[earlier] if sample.end > first.start]
    if crossing:
        worst = max(crossing, key=lambda sample: sample.end)
        problems.append(
            f"{where}：{len(crossing)} 個{earlier_name}樣本的標籤區間晚於{later_name}的起點"
            f"（例如 {worst.sample_id} 的標籤到 {worst.end.isoformat()} 才有結果，"
            f"而{later_name}的 {first.sample_id} 在 {first.start.isoformat()} 就成立了）"
        )
    misplaced = [sample for sample in members[earlier] if sample.start > first.start]
    if misplaced:
        latest = max(misplaced, key=lambda sample: sample.start)
        problems.append(
            f"{where}：{len(misplaced)} 個{earlier_name}樣本成立的時刻晚於{later_name}的起點，"
            f"時間順序重疊（例如 {latest.sample_id} 成立於 {latest.start.isoformat()}，"
            f"而{later_name}的 {first.sample_id} 成立於 {first.start.isoformat()}）"
        )
    return problems


def _fold_problems(
    fold: int | None, assignments: Sequence[SplitAssignment], spans: dict[str, SampleSpan]
) -> list[str]:
    where = _where(fold)
    problems: list[str] = []
    members: dict[SplitRole, list[SampleSpan]] = {role: [] for role in _ROLE_NAMES}
    seen: set[str] = set()
    for item in assignments:
        if item.sample_id in seen:
            problems.append(f"{where}：樣本 {item.sample_id} 被分配了不只一次")
            continue
        seen.add(item.sample_id)
        span = spans.get(item.sample_id)
        if span is None:
            problems.append(f"{where}：找不到樣本 {item.sample_id} 的時間區間")
        elif item.role in members:
            members[item.role].append(span)
    for earlier, later in _ORDERED_PAIRS:
        problems.extend(_pair_problems(where, earlier, later, members))
    return problems


def find_overlaps(
    samples: Iterable[SampleSpan], assignments: Iterable[SplitAssignment]
) -> list[str]:
    """檢查切分結果有沒有時間上的洩漏；回傳違規的描述，空清單代表沒有問題。

    每一折分開檢查（單次切分的 `fold` 是 None，視為同一折）：

    - 訓練樣本的 `end` 不可以晚於任何驗證 / 測試樣本的 `start`；驗證樣本的 `end` 不可以晚於任何
      測試樣本的 `start`。
    - 訓練、驗證、測試的 `start` 必須依序不重疊（前一段最晚的 `start` <= 後一段最早的 `start`）。
    - 同一折裡一個樣本只能被分配一次，而且必須是 `samples` 裡有的樣本。

    `PURGED` 的樣本不屬於任何一段，不檢查。這裡不檢查 embargo（只檢查真正的重疊）。
    """
    spans = {sample.sample_id: sample for sample in samples}
    by_fold: dict[int | None, list[SplitAssignment]] = {}
    for item in assignments:
        by_fold.setdefault(item.fold, []).append(item)
    problems: list[str] = []
    for fold in sorted(by_fold, key=lambda value: (value is not None, value or 0)):
        problems.extend(_fold_problems(fold, by_fold[fold], spans))
    return problems


# ---- 樣本權重 ----
def average_uniqueness(samples: Iterable[SampleSpan]) -> dict[str, float]:
    """每個樣本的平均唯一性（0 到 1，含 1）：標籤區間與別的樣本重疊得越多，數值越小。

    把所有樣本的 `[start, end]` 端點排序、切成小段；每一小段的並行數是涵蓋它的樣本數。樣本的
    平均唯一性是它涵蓋的各小段「1 / 並行數」以小段長度加權的平均。完全不與別人重疊的樣本是 1。

    `start == end`（零長度）的樣本不佔任何小段：它的唯一性是「1 / 在那個時刻涵蓋它的樣本數」
    （含它自己，端點剛好落在那個時刻的也算），而且不會拉低其他樣本的數值。

    之後當作樣本權重，處理標籤區間互相重疊的樣本。做法是排序加前綴和，樣本數多也不會變慢。
    """
    spans = list(samples)
    _require_unique_ids(spans)
    moments = sorted({moment for sample in spans for moment in (sample.start, sample.end)})
    position = {moment: index for index, moment in enumerate(moments)}
    shared = _shared_time(spans, moments, position)
    starts = sorted(sample.start for sample in spans)
    ends = sorted(sample.end for sample in spans)
    result: dict[str, float] = {}
    for sample in spans:
        if sample.end > sample.start:
            overlapped = shared[position[sample.end]] - shared[position[sample.start]]
            duration = (sample.end - sample.start).total_seconds()
            result[sample.sample_id] = 1.0 - overlapped / duration
        else:
            # 成立時刻不晚於它、而且結果還沒早於它的樣本
            covering = bisect.bisect_right(starts, sample.start) - bisect.bisect_left(
                ends, sample.start
            )
            result[sample.sample_id] = 1.0 / covering
    return result


def _shared_time(
    spans: Sequence[SampleSpan], moments: Sequence[datetime], position: dict[datetime, int]
) -> list[float]:
    """`shared[i]`：到第 i 個端點為止，累計「不屬於單一樣本」的時間（秒）。

    並行數是 c 的小段，每個樣本只分到 1 / c，其餘的 `長度 × (1 - 1/c)` 算作與別人共用。
    累計的是「共用」而不是「唯一」的部分：沒有重疊的小段加的是 0，所以完全不重疊的樣本
    算出來剛好是 1，不會因為浮點誤差變成 0.9999… 或超過 1。
    """
    change = [0] * len(moments)
    for sample in spans:
        if sample.end > sample.start:
            change[position[sample.start]] += 1
            change[position[sample.end]] -= 1
    shared = [0.0]
    concurrency = 0
    for index in range(len(moments) - 1):
        concurrency += change[index]
        length = (moments[index + 1] - moments[index]).total_seconds()
        overlapped = length * (1.0 - 1.0 / concurrency) if concurrency > 1 else 0.0
        shared.append(shared[-1] + overlapped)
    return shared
