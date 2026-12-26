"""把運算結果轉成可以存成 JSON 的內容。"""

import math
from collections.abc import Mapping
from datetime import date
from enum import Enum
from typing import Any

import numpy as np


def json_safe(value: Any) -> Any:
    """轉成可以存成 JSON 的內容。

    numpy 的數值變成一般的數值；不是有限的數值（NaN、無限大）變成空值；
    時間與日期變成 ISO 8601 字串；列舉變成它的值。
    """
    if isinstance(value, Mapping):
        return {str(key): json_safe(item) for key, item in value.items()}
    if isinstance(value, list | tuple):
        return [json_safe(item) for item in value]
    if isinstance(value, np.ndarray):
        return json_safe(value.tolist())
    if isinstance(value, np.generic):
        return json_safe(value.item())
    if isinstance(value, Enum):
        return json_safe(value.value)
    if isinstance(value, date):  # datetime 也是 date
        return value.isoformat()
    if isinstance(value, float) and not math.isfinite(value):
        return None
    return value


def storable(value: Any) -> Any:
    """LLM 寫的文字可能帶有 PostgreSQL 不接受的字元（NUL、不成對的代理字元）。"""
    if isinstance(value, str):
        return value.replace("\x00", "").encode("utf-8", "replace").decode("utf-8")
    if isinstance(value, Mapping):
        return {storable(str(key)): storable(item) for key, item in value.items()}
    if isinstance(value, list | tuple):
        return [storable(item) for item in value]
    return value
