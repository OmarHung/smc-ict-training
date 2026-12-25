"""規則設定的還原：把儲存的 JSON（或呼叫端傳入的部分設定）轉回 `SmcConfig`。

用途有兩個：
1. 重現：分析結果會連同當時的完整設定一起儲存，之後可以還原成同一份設定再跑一次。
2. 覆寫：只給想改的參數，其餘使用預設值。

輸入來自系統外部，所以一律嚴格檢查：不認得的參數名稱、型別不對、數值不合規則都直接拒絕，
不會默默忽略或改用預設值。型別也不做轉換：`true`、`"3"`、`2.0` 都不是整數 3。

檢查的順序由便宜到昂貴：先看形狀（清單與字串的長度、巢狀的層數、不能儲存的字元），
再看參數名稱，最後才逐一驗證內容，所以過大或過深的輸入在一開始就被拒絕。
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
MAX_DEPTH = 16
"""物件與清單最多可以套幾層。完整的資料集配方用到 7 層；上限同時保證檢查本身不會耗盡呼叫堆疊。"""
MAX_ERROR_LENGTH = 1000
NUL = "\x00"


def _reject_bad_text(value: str, location: str) -> None:
    where = shorten(location) or "設定"
    if len(value) > MAX_STRING_LENGTH:
        raise ValueError(f"{where} 的內容過長（{len(value)} 個字元）")
    try:
        value.encode("utf-8")
    except UnicodeEncodeError as exc:
        raise ValueError(f"{where} 含有無法儲存的字元（不成對的 Unicode 代理字元）") from exc
    if NUL in value:
        raise ValueError(f"{where} 含有無法儲存的字元（NUL，\\u0000）")


def reject_malformed(value: Any, location: str, depth: int = 0) -> None:
    """設定裡不會有很長的清單或字串、很多的參數、很深的巢狀，也不會有資料庫存不了的字元；

    有的話不必再往下驗證。資料庫的文字與 JSONB 欄位不接受 NUL 與不成對的代理字元，
    設定會連同結果一起儲存，所以在這裡就拒絕，不可以等到寫入時才出錯。
    """
    if isinstance(value, str):
        _reject_bad_text(value, location)
        return
    if not isinstance(value, Mapping | list | tuple):
        return
    where = shorten(location) or "設定"
    if depth >= MAX_DEPTH:
        raise ValueError(f"{where} 的巢狀層數過多（最多 {MAX_DEPTH} 層）")
    if isinstance(value, Mapping):
        if len(value) > MAX_KEYS:
            raise ValueError(f"{where} 的參數過多（{len(value)} 個）")
        for key, item in value.items():
            reject_malformed(key, location, depth + 1)
            reject_malformed(item, f"{location}.{key}" if location else str(key), depth + 1)
        return
    if len(value) > MAX_LIST_LENGTH:
        raise ValueError(f"{where} 最多 {MAX_LIST_LENGTH} 個項目（收到 {len(value)} 個）")
    for index, item in enumerate(value):
        reject_malformed(item, f"{location}[{index}]", depth + 1)


def _reject_too_many_definitions(data: Mapping[str, Any]) -> None:
    """時段與開盤價各有數量上限；超過時不必逐一驗證每一筆的內容。"""
    session = data.get("session")
    if not isinstance(session, Mapping):
        return
    for key, limit in (("sessions", MAX_SESSIONS), ("opens", MAX_OPENS)):
        items = session.get(key)
        if isinstance(items, list | tuple) and len(items) > limit:
            raise ValueError(f"session.{key} 最多 {limit} 個（收到 {len(items)} 個）")


def reject_unknown_keys(schema: type, data: Mapping[str, Any], path: str) -> None:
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
            reject_unknown_keys(annotation, value, location)
        return
    if get_origin(annotation) is not tuple or not isinstance(value, list | tuple):
        return
    item_type = get_args(annotation)[0]
    if not (is_dataclass(item_type) and isinstance(item_type, type)):
        return
    for index, item in enumerate(value):
        if isinstance(item, Mapping):
            reject_unknown_keys(item_type, item, f"{location}[{index}]")


def describe_validation_error(error: ValidationError) -> str:
    problems = [
        f"{'.'.join(str(part) for part in item['loc']) or '(整體)'}：{item['msg']}"
        for item in error.errors(include_url=False, include_input=False)
    ]
    return ("設定不正確：" + "；".join(problems))[:MAX_ERROR_LENGTH]


def config_from_dict(data: Mapping[str, Any]) -> SmcConfig:
    """由 `SmcConfig.to_dict()` 的輸出（或其中一部分）建立設定。任何問題都以 `ValueError` 回報。"""
    if not isinstance(data, Mapping):
        raise ValueError("設定必須是物件（參數名稱對應到值）")
    reject_malformed(data, "")
    _reject_too_many_definitions(data)
    payload = dict(data)
    version = payload.pop("rule_version", RULE_VERSION)
    if version != RULE_VERSION:
        raise ValueError(
            f"規則版本不符：這份設定是規則 {version} 的，目前的規則引擎是 {RULE_VERSION}。"
            "不同版本的規則可能產生不同的結果，不能直接沿用"
        )
    reject_unknown_keys(SmcConfig, payload, "")
    try:
        # 以 JSON 的嚴格模式驗證：字串可以是時間、陣列可以是清單，但型別之間不互相轉換
        serialised = json.dumps(payload)
    except (TypeError, ValueError) as exc:
        raise ValueError("設定不正確：內容必須可以表示成 JSON") from exc
    try:
        return _ADAPTER.validate_json(serialised, strict=True)
    except ValidationError as exc:
        raise ValueError(describe_validation_error(exc)) from exc
