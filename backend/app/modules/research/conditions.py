"""條件的語言：只有「哪個特徵、怎麼比、比多少」，全部要成立。沒有任何可以執行的內容。"""

import hashlib
import json
import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from enum import StrEnum

from app.modules.research.catalog import FEATURES, FeatureKind

type FeatureValue = float | str | bool | None


class Operator(StrEnum):
    AT_LEAST = "gte"
    AT_MOST = "lte"
    EQUALS = "eq"


class ConditionError(ValueError):
    """條件不合規則。訊息可以直接告訴使用者。"""


@dataclass(frozen=True, slots=True)
class Condition:
    feature: str
    op: Operator
    value: float | str | bool

    def __post_init__(self) -> None:
        feature = FEATURES.get(self.feature)
        if feature is None:
            raise ConditionError(f"沒有這個特徵：{self.feature[:40]!r}")
        if feature.kind is FeatureKind.NUMBER:
            self._require_number(feature.label, feature.low, feature.high)
            return
        if self.op is not Operator.EQUALS:
            raise ConditionError(f"「{feature.label}」只能用 eq")
        if feature.kind is FeatureKind.FLAG and not isinstance(self.value, bool):
            raise ConditionError(f"「{feature.label}」的值要是 true 或 false")
        if feature.kind is FeatureKind.CHOICE and self.value not in feature.choices:
            raise ConditionError(f"「{feature.label}」的值要是 {'、'.join(feature.choices)}")

    def _require_number(self, label: str, low: float | None, high: float | None) -> None:
        if self.op is Operator.EQUALS:
            raise ConditionError(f"「{label}」只能用 gte 或 lte")
        value = self.value
        if (
            isinstance(value, bool)
            or not isinstance(value, int | float)
            or not math.isfinite(value)
        ):
            raise ConditionError(f"「{label}」的值要是數字")
        if low is None or high is None or not low <= value <= high:
            raise ConditionError(f"「{label}」的值要在 {low:g} 到 {high:g} 之間")

    def matches(self, values: Mapping[str, FeatureValue]) -> bool | None:
        """成立與否；當時的資料不足以判斷時是 None。"""
        actual = values[self.feature]
        if actual is None:
            return None
        if self.op is Operator.EQUALS:
            return actual == self.value
        number, limit = float(actual), float(self.value)
        return number >= limit if self.op is Operator.AT_LEAST else number <= limit

    def as_dict(self) -> dict[str, float | str | bool]:
        value = self.value
        is_number = isinstance(value, int | float) and not isinstance(value, bool)
        return {
            "feature": self.feature,
            "op": self.op.value,
            "value": float(value) if is_number else value,
        }


type Variant = tuple[Condition, ...]
"""一組條件，全部成立才算；空的代表型態本身。"""


def build_variant(conditions: Sequence[Condition]) -> Variant:
    """排成固定的順序：順序不同但內容相同的，是同一組條件。"""
    pairs = [(item.feature, item.op) for item in conditions]
    if len(set(pairs)) != len(pairs):
        raise ConditionError("同一組條件裡，同一個特徵的同一種比較只能出現一次")
    return tuple(sorted(conditions, key=lambda item: (item.feature, item.op.value)))


def parse_variant(items: Sequence[Mapping[str, object]]) -> Variant:
    """由存下來的內容還原。"""
    return build_variant(
        [
            Condition(str(item["feature"]), Operator(str(item["op"])), item["value"])  # type: ignore[arg-type]
            for item in items
        ]
    )


def matches_all(variant: Variant, values: Mapping[str, FeatureValue]) -> bool | None:
    results = [condition.matches(values) for condition in variant]
    return None if None in results else all(results)


def digest(content: object) -> str:
    text = json.dumps(content, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(text.encode()).hexdigest()
