"""回測設定的載入：把呼叫端傳入的 JSON（或先前儲存的設定）轉成 `BacktestSpec`。

輸入來自系統外部，所以一律嚴格檢查：不認得的欄位、型別不對、數值不合規則都直接拒絕，
不會默默忽略或改用預設值。商品、時間、Setup 定義與規則設定的解析沿用資料集配方的那一套。

`definitions` 的每一項可以是內建定義的名稱，也可以是完整的定義內容。
"""

from collections.abc import Mapping
from typing import Any

from app.modules.backtesting.config import (
    MAX_AI_FILTERS,
    MAX_LLM_REVIEWS,
    AccountConfig,
    AiFilter,
    BacktestSpec,
    ExecutionConfig,
    LlmReview,
    ManagementConfig,
    current_versions,
)
from app.modules.datasets.recipe import DEFAULT_WARMUP_DAYS, MAX_DEFINITIONS, MAX_SYMBOLS
from app.modules.datasets.recipe_io import (
    parse_definition,
    parse_moment,
    parse_rule_configs,
    parse_section,
)
from app.modules.datasets.regime import RegimeConfig
from app.modules.decision.engine import DecisionRules
from app.modules.decision.modes import DecisionMode
from app.modules.risk_management.limits import RiskLimits
from app.modules.smc.config_io import reject_malformed

_SECTIONS: dict[str, type] = {
    "regime": RegimeConfig,
    "execution": ExecutionConfig,
    "management": ManagementConfig,
    "account": AccountConfig,
    "risk": RiskLimits,
    "decision": DecisionRules,
}
_REQUIRED = ("exchange", "symbols", "start", "end", "definitions")
_KNOWN = {
    *_REQUIRED,
    "warmup_days",
    "smc_configs",
    "versions",
    "ai_filters",
    "llm_reviews",
    "decision_mode",
    *_SECTIONS,
}
_LIST_LIMITS = {"symbols": MAX_SYMBOLS, "definitions": MAX_DEFINITIONS}


def _check_shape(data: Mapping[str, Any]) -> None:
    unknown = sorted(str(key) for key in data if key not in _KNOWN)
    if unknown:
        raise ValueError(f"未知的欄位：{', '.join(unknown)[:200]}")
    missing = [key for key in _REQUIRED if key not in data]
    if missing:
        raise ValueError(f"缺少必要的欄位：{', '.join(missing)}")
    for key, limit in _LIST_LIMITS.items():
        value = data[key]
        if not isinstance(value, list | tuple) or not value:
            raise ValueError(f"{key} 必須是清單，而且至少有一項")
        if len(value) > limit:
            raise ValueError(f"{key} 最多 {limit} 個（收到 {len(value)} 個）")


def _check_versions(stored: Any) -> None:
    """先前儲存的設定帶著當時的版本；與目前的程式不同就不能直接沿用。"""
    if stored is None:
        return
    current = current_versions()
    if not isinstance(stored, Mapping) or set(stored) != set(current):
        raise ValueError(f"versions 必須列出這些版本：{', '.join(current)}")
    changed = [
        f"{name}（設定是 {stored[name]}，目前是 {current[name]}）"
        for name in current
        if stored[name] != current[name]
    ]
    if changed:
        raise ValueError(
            f"版本不符：{'、'.join(changed)[:300]}。不同版本可能產生不同的回測結果，不能直接沿用"
        )


def _items[ItemT](schema: type[ItemT], name: str, value: Any, limit: int) -> tuple[ItemT, ...]:
    if not isinstance(value, list | tuple):
        raise ValueError(f"{name} 必須是清單")
    if len(value) > limit:
        raise ValueError(f"{name} 最多 {limit} 個（收到 {len(value)} 個）")
    return tuple(
        parse_section(schema, f"{name}[{index}]", item) for index, item in enumerate(value)
    )


def _check_mode(stated: Any, spec: BacktestSpec) -> None:
    """`decision_mode` 是選填的宣告：模式由設定的內容決定，寫的與內容不符就拒絕。"""
    if stated is None:
        return
    modes = [mode.value for mode in DecisionMode]
    if stated not in modes:
        raise ValueError(f"decision_mode 必須是 {'、'.join(modes)} 其中之一")
    actual = spec.compared_modes or (DecisionMode.RULE_BASED,)
    if [stated] != [mode.value for mode in actual]:
        found = "、".join(mode.value for mode in actual)
        raise ValueError(
            f"decision_mode 是 {stated}，但設定的內容是 {found}："
            "ML_ASSISTED 只用 ai_filters，LLM_HYBRID 只用 llm_reviews，RULE_BASED 兩個都不用；"
            "要同時比較多種模式時請省略 decision_mode"
        )


def spec_from_dict(data: Mapping[str, Any]) -> BacktestSpec:
    """由 `BacktestSpec.to_dict()` 的輸出（或手寫的設定）建立回測設定。

    任何問題都以 `ValueError` 回報，訊息可以直接告訴使用者。
    """
    if not isinstance(data, Mapping):
        raise ValueError("回測設定必須是物件（欄位名稱對應到值）")
    _check_shape(data)
    reject_malformed(data, "")
    _check_versions(data.get("versions"))
    definitions = tuple(
        parse_definition(item, f"definitions[{index}]")
        for index, item in enumerate(data["definitions"])
    )
    sections = {
        name: parse_section(schema, name, data[name])
        for name, schema in _SECTIONS.items()
        if name in data
    }
    spec = BacktestSpec(
        exchange=data["exchange"],
        symbols=tuple(data["symbols"]),
        start=parse_moment(data, "start"),
        end=parse_moment(data, "end"),
        definitions=definitions,
        smc_configs=parse_rule_configs(data.get("smc_configs", {})),
        warmup_days=data.get("warmup_days", DEFAULT_WARMUP_DAYS),
        ai_filters=_items(AiFilter, "ai_filters", data.get("ai_filters", []), MAX_AI_FILTERS),
        llm_reviews=_items(LlmReview, "llm_reviews", data.get("llm_reviews", []), MAX_LLM_REVIEWS),
        **sections,
    )
    _check_mode(data.get("decision_mode"), spec)
    return spec
