"""Setup 定義的載入：內建的設定檔，以及呼叫端傳入的 JSON。

輸入來自系統外部，所以一律嚴格檢查：不認得的欄位、型別不對、數值不合規則、
模型不支援的條件都直接拒絕，不會默默忽略或改用預設值。
"""

import json
from collections.abc import Mapping
from functools import lru_cache
from pathlib import Path
from types import MappingProxyType
from typing import Any

from pydantic import TypeAdapter, ValidationError

from app.modules.setups.definition import SETUP_VERSION, SetupDefinition
from app.modules.setups.registry import validate_for_model
from app.modules.smc.config_io import (
    describe_validation_error,
    reject_malformed,
    reject_unknown_keys,
)

_ADAPTER = TypeAdapter(SetupDefinition)
_DEFINITIONS_DIR = Path(__file__).parent / "definitions"


def definition_from_dict(data: Mapping[str, Any]) -> SetupDefinition:
    """由 `SetupDefinition.to_dict()` 的輸出（或手寫的設定）建立定義。

    任何問題都以 `ValueError` 回報。
    """
    if not isinstance(data, Mapping):
        raise ValueError("Setup 定義必須是物件（欄位名稱對應到值）")
    reject_malformed(data, "")
    payload = dict(data)
    version = payload.pop("setup_version", SETUP_VERSION)
    if version != SETUP_VERSION:
        raise ValueError(
            f"Setup 版本不符：這份定義是 Setup 模型 {version} 的，目前的程式是 {SETUP_VERSION}。"
            "不同版本的模型可能找出不同的 Setup，不能直接沿用"
        )
    reject_unknown_keys(SetupDefinition, payload, "")
    try:
        serialised = json.dumps(payload)
    except (TypeError, ValueError) as exc:
        raise ValueError("設定不正確：內容必須可以表示成 JSON") from exc
    try:
        definition = _ADAPTER.validate_json(serialised, strict=True)
    except ValidationError as exc:
        raise ValueError(describe_validation_error(exc)) from exc
    validate_for_model(definition)
    return definition


@lru_cache(maxsize=1)
def _load_builtin() -> Mapping[str, SetupDefinition]:
    definitions: dict[str, SetupDefinition] = {}
    for source in sorted(_DEFINITIONS_DIR.glob("*.json")):
        try:
            definition = definition_from_dict(json.loads(source.read_text(encoding="utf-8")))
        except ValueError as exc:
            raise ValueError(f"內建的 Setup 定義 {source.name} 不正確：{exc}") from exc
        if definition.name in definitions:
            raise ValueError(f"內建的 Setup 定義名稱重複：{definition.name}（{source.name}）")
        definitions[definition.name] = definition
    return MappingProxyType(definitions)


def builtin_definitions() -> Mapping[str, SetupDefinition]:
    """隨程式提供的 Setup 定義（`definitions/*.json`），以名稱為索引。"""
    return _load_builtin()
