"""把 pydantic 模型轉成 LLM 接受的嚴格 JSON Schema。

各家的嚴格模式只支援 JSON Schema 的一部分：每個物件都要列出全部必填欄位並禁止多餘的欄位，
不支援長度與範圍的限制。這裡把不支援的關鍵字拿掉——**限制並沒有消失**：
模型的輸出一律再用原本的 pydantic 模型驗證一次，而且限制會寫進欄位的說明，
讓模型事先知道（否則它只能靠被退回才發現，浪費呼叫次數）。
"""

from collections.abc import Mapping
from typing import Any

from pydantic import BaseModel

_KEPT = frozenset({"type", "enum", "const", "description", "$ref", "required"})
_LIMIT_WORDS = {
    "minimum": "minimum",
    "maximum": "maximum",
    "exclusiveMinimum": "greater than",
    "exclusiveMaximum": "less than",
    "minLength": "min length",
    "maxLength": "max length",
    "minItems": "min items",
    "maxItems": "max items",
}
_SCHEMA_LISTS = ("anyOf", "allOf")
_SCHEMA_MAPS = ("properties", "$defs")


def _described(node: Mapping[str, Any]) -> dict[str, str]:
    limits = ", ".join(f"{word} {node[key]}" for key, word in _LIMIT_WORDS.items() if key in node)
    text = ". ".join(part for part in (node.get("description"), limits) if part)
    return {"description": text} if text else {}


def _strict(node: Mapping[str, Any]) -> dict[str, Any]:
    result: dict[str, Any] = {key: value for key, value in node.items() if key in _KEPT}
    result.update(_described(node))
    for key in _SCHEMA_LISTS:
        if key in node:
            result[key] = [_strict(item) for item in node[key]]
    for key in _SCHEMA_MAPS:
        if key in node:
            result[key] = {name: _strict(item) for name, item in node[key].items()}
    if "items" in node:
        result["items"] = _strict(node["items"])
    if node.get("type") == "object":
        if "properties" not in node and node.get("additionalProperties") is not False:
            raise ValueError("嚴格的 schema 不支援自由欄位的物件（dict）；請列出欄位或改用清單")
        properties = result.setdefault("properties", {})
        result["required"] = list(properties)
        result["additionalProperties"] = False
    return result


def strict_schema(model: type[BaseModel]) -> dict[str, Any]:
    """`model` 的嚴格 JSON Schema。欄位全部必填；可以沒有值的欄位要宣告成可以是 null。"""
    return _strict(model.model_json_schema())
