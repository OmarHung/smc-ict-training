"""規則設定的還原：把儲存的 JSON（或呼叫端傳入的部分設定）轉回 `SmcConfig`。

用途有兩個：
1. 重現：分析結果會連同當時的完整設定一起儲存，之後可以還原成同一份設定再跑一次。
2. 覆寫：只給想改的參數，其餘使用預設值。

輸入來自系統外部，所以一律嚴格檢查：不認得的參數名稱、型別不對、數值不合規則都直接拒絕，
不會默默忽略或改用預設值。型別也不做轉換：`true`、`"3"`、`2.0` 都不是整數 3。

檢查的順序由便宜到昂貴：先看大小（清單與字串的長度），再看參數名稱，最後才逐一驗證內容，
所以過大的輸入在一開始就被拒絕。
"""

import json
from collections.abc import Mapping
from dataclasses import fields, is_dataclass
from typing import Any, get_args, get_origin, get_type_hints

from pydantic import TypeAdapter, ValidationError

from app.modules.smc.config import (
    MAX_OPENS,
    MAX_SESSIONS,
    RULE_VERSION,
    SmcConfig,
    shorten,
)

_ADAPTER = TypeAdapter(SmcConfig)
MAX_LIST_LENGTH = max(MAX_SESSIONS, MAX_OPENS)
MAX_STRING_LENGTH = 256
MAX_KEYS = 64
MAX_ERROR_LENGTH = 1000


def _reject_oversized(value: Any, location: str) -> None:
    """設定裡不會有很長的清單、字串或很多的參數；有的話不必再往下驗證。"""
    if isinstance(value, str):
        if len(value) > MAX_STRING_LENGTH:
            raise ValueError(f"{location} 的內容過長（{len(value)} 個字元）")
    elif isinstance(value, Mapping):
        if len(value) > MAX_KEYS:
            raise ValueError(f"{location or '設定'} 的參數過多（{len(value)} 個）")
        for key, item in value.items():
            _reject_oversized(key, location)
            _reject_oversized(item, f"{location}.{key}" if location else str(key))
    elif isinstance(value, list | tuple):
        if len(value) > MAX_LIST_LENGTH:
            raise ValueError(f"{location} 最多 {MAX_LIST_LENGTH} 個項目（收到 {len(value)} 個）")
        for index, item in enumerate(value):
            _reject_oversized(item, f"{location}[{index}]")


def _reject_too_many_definitions(data: Mapping[str, Any]) -> None:
    """時段與開盤價各有數量上限；超過時不必逐一驗證每一筆的內容。"""
    session = data.get("session")
    if not isinstance(session, Mapping):
        return
    for key, limit in (("sessions", MAX_SESSIONS), ("opens", MAX_OPENS)):
        items = session.get(key)
        if isinstance(items, list | tuple) and len(items) > limit:
            raise ValueError(f"session.{key} 最多 {limit} 個（收到 {len(items)} 個）")


def _reject_unknown_keys(schema: type, data: Mapping[str, Any], path: str) -> None:
    hints = get_type_hints(schema)
    known = {item.name for item in fields(schema)}
    for key, value in data.items():
        location = f"{path}.{key}" if path else str(key)
        if key not in known:
            raise ValueError(f"未知的設定：{shorten(location)}")
        _descend(hints[key], value, location)


def _descend(annotation: Any, value: Any, location: str) -> None:
    """往下檢查巢狀的設定（子設定，或由子設定組成的清單）。型別不對的值留給後面的驗證回報。"""
    if is_dataclass(annotation) and isinstance(annotation, type):
        if isinstance(value, Mapping):
            _reject_unknown_keys(annotation, value, location)
        return
    if get_origin(annotation) is not tuple or not isinstance(value, list | tuple):
        return
    item_type = get_args(annotation)[0]
    if not (is_dataclass(item_type) and isinstance(item_type, type)):
        return
    for index, item in enumerate(value):
        if isinstance(item, Mapping):
            _reject_unknown_keys(item_type, item, f"{location}[{index}]")


def _describe(error: ValidationError) -> str:
    problems = [
        f"{'.'.join(str(part) for part in item['loc']) or '(整體)'}：{item['msg']}"
        for item in error.errors(include_url=False, include_input=False)
    ]
    return ("設定不正確：" + "；".join(problems))[:MAX_ERROR_LENGTH]


def config_from_dict(data: Mapping[str, Any]) -> SmcConfig:
    """由 `SmcConfig.to_dict()` 的輸出（或其中一部分）建立設定。任何問題都以 `ValueError` 回報。"""
    if not isinstance(data, Mapping):
        raise ValueError("設定必須是物件（參數名稱對應到值）")
    _reject_oversized(data, "")
    _reject_too_many_definitions(data)
    payload = dict(data)
    version = payload.pop("rule_version", RULE_VERSION)
    if version != RULE_VERSION:
        raise ValueError(
            f"規則版本不符：這份設定是規則 {version} 的，目前的規則引擎是 {RULE_VERSION}。"
            "不同版本的規則可能產生不同的結果，不能直接沿用"
        )
    _reject_unknown_keys(SmcConfig, payload, "")
    try:
        # 以 JSON 的嚴格模式驗證：字串可以是時間、陣列可以是清單，但型別之間不互相轉換
        serialised = json.dumps(payload)
    except (TypeError, ValueError) as exc:
        raise ValueError("設定不正確：內容必須可以表示成 JSON") from exc
    try:
        return _ADAPTER.validate_json(serialised, strict=True)
    except ValidationError as exc:
        raise ValueError(_describe(exc)) from exc
