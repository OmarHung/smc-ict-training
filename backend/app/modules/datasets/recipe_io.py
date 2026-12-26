"""建置配方的載入：把呼叫端傳入的 JSON（或先前儲存的配方）轉成 `DatasetRecipe`。

輸入來自系統外部，所以一律嚴格檢查：不認得的欄位、型別不對、數值不合規則都直接拒絕，
不會默默忽略或改用預設值。檢查由便宜到昂貴：先看欄位名稱與數量，再逐一驗證內容。

`definitions` 的每一項可以是內建定義的名稱，也可以是完整的定義內容。
`label.lower_timeframes` 沒有給的時候，每個偵測用的時間框架使用下一個較小的時間框架
（例如 15m 的 Setup 用 5m 判斷同一根 K 線內的先後）；給空的物件代表不使用。
"""

import json
from collections.abc import Mapping
from dataclasses import replace
from datetime import datetime
from functools import cache
from typing import Any

from pydantic import TypeAdapter, ValidationError

from app.core.timeframes import Timeframe
from app.modules.datasets.builder import LabelSettings
from app.modules.datasets.recipe import (
    DEFAULT_WARMUP_DAYS,
    MAX_DEFINITIONS,
    MAX_SYMBOLS,
    DatasetRecipe,
    SampleFilters,
    SplitSettings,
    current_versions,
)
from app.modules.datasets.regime import RegimeConfig
from app.modules.setups.definition import SetupDefinition
from app.modules.setups.definition_io import builtin_definitions, definition_from_dict
from app.modules.smc.config import SmcConfig
from app.modules.smc.config_io import (
    config_from_dict,
    describe_validation_error,
    reject_malformed,
    reject_unknown_keys,
)

_SECTIONS: dict[str, type] = {
    "label": LabelSettings,
    "split": SplitSettings,
    "regime": RegimeConfig,
    "filters": SampleFilters,
}
_REQUIRED = ("exchange", "symbols", "start", "end", "definitions")
_KNOWN = {*_REQUIRED, "warmup_days", "smc_configs", "versions", *_SECTIONS}
_LIST_LIMITS = {"symbols": MAX_SYMBOLS, "definitions": MAX_DEFINITIONS}
_NEXT_LOWER = {
    Timeframe.D1: Timeframe.H4,
    Timeframe.H4: Timeframe.H1,
    Timeframe.H1: Timeframe.M15,
    Timeframe.M15: Timeframe.M5,
    Timeframe.M5: Timeframe.M1,
}
_TIME_EXAMPLE = "2026-03-01T00:00:00Z"


def default_lower_timeframes(
    definitions: tuple[SetupDefinition, ...],
) -> dict[Timeframe, Timeframe]:
    """每個偵測用的時間框架，預設用下一個較小的時間框架判斷同一根 K 線內的先後。"""
    triggers = {definition.timeframe for definition in definitions}
    return {timeframe: _NEXT_LOWER[timeframe] for timeframe in triggers if timeframe in _NEXT_LOWER}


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
    """先前儲存的配方帶著當時的版本；與目前的程式不同就不能直接沿用。"""
    if stored is None:
        return
    current = current_versions()
    if not isinstance(stored, Mapping) or set(stored) != set(current):
        raise ValueError(f"versions 必須列出這些版本：{', '.join(current)}")
    changed = [
        f"{name}（配方是 {stored[name]}，目前是 {current[name]}）"
        for name in current
        if stored[name] != current[name]
    ]
    if changed:
        raise ValueError(
            f"版本不符：{'、'.join(changed)[:300]}。不同版本可能產生不同的資料集，不能直接沿用"
        )


def parse_moment(data: Mapping[str, Any], key: str) -> datetime:
    value = data[key]
    problem = f"{key} 必須是帶時區的 ISO 8601 時間，例如 {_TIME_EXAMPLE}"
    if not isinstance(value, str):
        raise ValueError(problem)
    try:
        moment = datetime.fromisoformat(value)
    except ValueError as exc:
        raise ValueError(problem) from exc
    if moment.tzinfo is None:
        raise ValueError(problem)
    return moment


def parse_definition(item: Any, location: str) -> SetupDefinition:
    if isinstance(item, str):
        builtin = builtin_definitions()
        if item not in builtin:
            raise ValueError(
                f"{location}：沒有名為 {item[:64]} 的內建 Setup 定義；"
                f"可用的有：{', '.join(sorted(builtin))}"
            )
        return builtin[item]
    if not isinstance(item, Mapping):
        raise ValueError(f"{location}：必須是內建定義的名稱，或完整的定義內容（物件）")
    try:
        return definition_from_dict(item)
    except ValueError as exc:
        raise ValueError(f"{location}：{exc}") from exc


def parse_rule_configs(value: Any) -> dict[Timeframe, SmcConfig]:
    if not isinstance(value, Mapping):
        raise ValueError("smc_configs 必須是物件（時間框架對應到規則設定）")
    supported = {timeframe.value: timeframe for timeframe in Timeframe}
    configs: dict[Timeframe, SmcConfig] = {}
    for key, config in value.items():
        if key not in supported:
            raise ValueError(
                f"smc_configs：不支援的時間框架 {str(key)[:16]}（可用的有 {', '.join(supported)}）"
            )
        try:
            configs[supported[key]] = config_from_dict(config)
        except ValueError as exc:
            raise ValueError(f"smc_configs.{key}：{exc}") from exc
    return configs


@cache
def _adapter(schema: type) -> TypeAdapter[Any]:
    return TypeAdapter(schema)


def parse_section(schema: type, name: str, value: Any) -> Any:
    """把一段設定（JSON 物件）轉成 `schema` 這個 dataclass；任何問題都以 `ValueError` 回報。"""
    if not isinstance(value, Mapping):
        raise ValueError(f"{name} 必須是物件（參數名稱對應到值）")
    reject_unknown_keys(schema, value, name)
    try:
        # 以 JSON 的嚴格模式驗證：型別之間不互相轉換（"3"、true 都不是數字）
        return _adapter(schema).validate_json(json.dumps(dict(value)), strict=True)
    except ValidationError as exc:
        raise ValueError(f"{name}：{describe_validation_error(exc)}") from exc
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{name}：內容必須可以表示成 JSON") from exc


def recipe_from_dict(data: Mapping[str, Any]) -> DatasetRecipe:
    """由 `DatasetRecipe.to_dict()` 的輸出（或手寫的配方）建立配方。

    任何問題都以 `ValueError` 回報，訊息可以直接告訴使用者。
    """
    if not isinstance(data, Mapping):
        raise ValueError("配方必須是物件（欄位名稱對應到值）")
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
    label = sections.pop("label", LabelSettings())
    if "lower_timeframes" not in data.get("label", {}):
        label = replace(label, lower_timeframes=default_lower_timeframes(definitions))
    return DatasetRecipe(
        exchange=data["exchange"],
        symbols=tuple(data["symbols"]),
        start=parse_moment(data, "start"),
        end=parse_moment(data, "end"),
        definitions=definitions,
        smc_configs=parse_rule_configs(data.get("smc_configs", {})),
        warmup_days=data.get("warmup_days", DEFAULT_WARMUP_DAYS),
        label=label,
        **sections,
    )
