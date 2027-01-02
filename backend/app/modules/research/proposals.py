"""LLM 提出的研究草案：格式、輸出的 JSON Schema，以及由程式判斷能不能送人審核。

草案只能從 `catalog` 的清單選型態與條件，沒有任何可以執行的內容。通過檢查只代表格式正確、
沒有重複；有沒有道理由人判斷。
"""

from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass
from typing import Annotated, Any

from pydantic import BaseModel, ConfigDict, Field, StrictBool, ValidationError

from app.modules.research.catalog import FEATURES, PATTERNS, TIMEFRAMES, Feature, FeatureKind
from app.modules.research.conditions import (
    Condition,
    ConditionError,
    Operator,
    Variant,
    build_variant,
    digest,
    parse_variant,
)
from app.modules.research.prior import CLOSED_FEATURES

MAX_VARIANTS = 3
MAX_CONDITIONS = 3
MAX_EVIDENCE = 4
TIMEFRAME_VALUES = tuple(item.value for item in TIMEFRAMES)
Sentence = Annotated[str, Field(min_length=10, max_length=300)]
Name = Annotated[str, Field(max_length=32)]
type Shape = tuple[str, str, tuple[tuple[str, str, str], ...]]
"""（型態、時間框架、條件的樣子）。數字條件不看門檻：只換門檻不算新的想法。"""


class DraftRejected(ValueError):
    """LLM 的輸出不是一份可以讀的草案。"""

    def __init__(self, problems: Sequence[str]) -> None:
        super().__init__("；".join(problems))
        self.problems = tuple(problems)


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class DraftCondition(_Strict):
    feature: Name
    op: Operator
    value: StrictBool | float | Name


class ProposalDraft(_Strict):
    """一份可以被否證的假設。"""

    title: Annotated[str, Field(min_length=4, max_length=60)]
    hypothesis: Sentence
    mechanism: Sentence
    rejection_criteria: Sentence
    pattern: Name
    timeframe: Name
    variants: Annotated[
        tuple[Annotated[tuple[DraftCondition, ...], Field(max_length=MAX_CONDITIONS)], ...],
        Field(min_length=1, max_length=MAX_VARIANTS),
    ]
    evidence_ids: Annotated[tuple[str, ...], Field(min_length=1, max_length=MAX_EVIDENCE)]

    def parsed_variants(self) -> tuple[Variant, ...]:
        return tuple(
            build_variant([Condition(item.feature, item.op, item.value) for item in items])
            for items in self.variants
        )


@dataclass(frozen=True, slots=True)
class Limits:
    """檢查時需要知道的現況。"""

    evidence_ids: Collection[str]
    known_shapes: Mapping[Shape, str]
    """做過或提過的內容 → 它的名稱。"""
    trials_left: int


# ---- 輸出格式 ----
def _condition_schema(feature: Feature) -> dict[str, Any]:
    """每個特徵能用的比較與值不同，直接寫進格式裡，模型就寫不出不合規則的條件。"""
    operators = [Operator.EQUALS.value]
    value: dict[str, Any] = {"type": "boolean"}
    if feature.kind is FeatureKind.NUMBER:
        operators = [Operator.AT_LEAST.value, Operator.AT_MOST.value]
        value = {"type": "number"}
    elif feature.kind is FeatureKind.CHOICE:
        value = {"type": "string", "enum": list(feature.choices)}
    return {
        "type": "object",
        "properties": {
            "feature": {"type": "string", "enum": [feature.key]},
            "op": {"type": "string", "enum": operators},
            "value": value,
        },
        "required": ["feature", "op", "value"],
        "additionalProperties": False,
    }


def draft_schema(evidence_ids: Sequence[str]) -> dict[str, Any]:
    """LLM 輸出的 JSON Schema。回來的內容仍然會再完整檢查一次。"""
    schema = ProposalDraft.model_json_schema()
    schema.pop("$defs", None)
    properties = schema["properties"]
    properties["pattern"] = {"type": "string", "enum": list(PATTERNS)}
    properties["timeframe"] = {"type": "string", "enum": list(TIMEFRAME_VALUES)}
    properties["evidence_ids"]["items"] = {"type": "string", "enum": list(evidence_ids)}
    properties["variants"]["items"] = {
        "type": "array",
        "minItems": 1,
        "maxItems": MAX_CONDITIONS,
        "items": {"anyOf": [_condition_schema(feature) for feature in FEATURES.values()]},
    }
    return schema


def parse_draft(text: str) -> ProposalDraft:
    """讀出草案，並確認型態、時間框架與每個條件都在清單裡。"""
    try:
        draft = ProposalDraft.model_validate_json(text)
    except ValidationError as exc:
        found = exc.errors(include_url=False, include_input=False)
        raise DraftRejected(
            [f"{'.'.join(map(str, item['loc'])) or 'root'}: {item['msg']}" for item in found[:10]]
        ) from exc
    problems = []
    if draft.pattern not in PATTERNS:
        problems.append("型態不在清單裡")
    if draft.timeframe not in TIMEFRAME_VALUES:
        problems.append("時間框架不在清單裡")
    try:
        draft.parsed_variants()
    except ConditionError as exc:
        problems.append(str(exc))
    if problems:
        raise DraftRejected(problems)
    return draft


# ---- 內容檢查 ----
def shape_of(pattern: str, timeframe: str, variant: Variant) -> Shape:
    return (
        pattern,
        timeframe,
        tuple(
            (
                item.feature,
                item.op.value,
                "" if FEATURES[item.feature].kind is FeatureKind.NUMBER else str(item.value),
            )
            for item in variant
        ),
    )


def stored_shapes(
    pattern: str, timeframe: str, variants: Sequence[Sequence[Mapping[str, object]]]
) -> list[Shape]:
    """由資料庫裡存的條件算出來。"""
    return [shape_of(pattern, timeframe, parse_variant(items)) for items in variants]


def _variant_problem(
    draft: ProposalDraft, variant: Variant, known: Mapping[Shape, str]
) -> str | None:
    if not variant:
        return "沒有任何條件；型態本身早就檢驗過"
    existing = known.get(shape_of(draft.pattern, draft.timeframe, variant))
    if existing is not None:
        return f"和「{existing}」相同；只換門檻不算新的想法"
    closed = CLOSED_FEATURES.get((draft.pattern, draft.timeframe), frozenset())
    if len(variant) == 1 and variant[0].feature in closed:
        return f"單獨加上「{FEATURES[variant[0].feature].label}」已經有結論"
    return None


def review_draft(draft: ProposalDraft, limits: Limits) -> tuple[str, ...]:
    """不能送審的原因；空的代表可以。"""
    problems = []
    variants = draft.parsed_variants()
    for index, variant in enumerate(variants, start=1):
        problem = _variant_problem(draft, variant, limits.known_shapes)
        if problem is not None:
            problems.append(f"第 {index} 組條件{problem}")
    shapes = {shape_of(draft.pattern, draft.timeframe, variant) for variant in variants}
    if len(shapes) != len(variants):
        problems.append("同一份草案裡有兩組條件只差在門檻")
    unknown = [item for item in draft.evidence_ids if item not in limits.evidence_ids]
    if unknown:
        problems.append("引用了沒有提供的依據")
    if len(variants) > limits.trials_left:
        problems.append(f"嘗試次數只剩 {max(limits.trials_left, 0)} 組")
    return tuple(problems)


def draft_digest(draft: ProposalDraft) -> str:
    """要檢驗的內容的雜湊：與文字說明、條件的順序無關。"""
    variants = [[item.as_dict() for item in variant] for variant in draft.parsed_variants()]
    return digest(
        {
            "pattern": draft.pattern,
            "timeframe": draft.timeframe,
            "variants": sorted(variants, key=digest),
        }
    )
