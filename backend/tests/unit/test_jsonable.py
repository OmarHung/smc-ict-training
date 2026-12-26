"""`json_safe`：把運算結果轉成可以存成 JSON 的內容。"""

import json
from datetime import UTC, date, datetime
from enum import StrEnum

import numpy as np
import pytest

from app.core.jsonable import json_safe

pytestmark = pytest.mark.unit


class Color(StrEnum):
    RED = "red"


def test_dates_and_times_become_iso_strings() -> None:
    value = {"day": date(2026, 3, 8), "at": datetime(2026, 3, 8, 12, 30, tzinfo=UTC)}

    assert json_safe(value) == {"day": "2026-03-08", "at": "2026-03-08T12:30:00+00:00"}


def test_numpy_values_become_plain_values() -> None:
    converted = json_safe({"scalar": np.float64(1.5), "array": np.array([1, 2]), "flag": np.True_})

    assert converted == {"scalar": 1.5, "array": [1, 2], "flag": True}
    assert type(converted["scalar"]) is float


def test_values_that_are_not_finite_become_null() -> None:
    values = [float("nan"), float("inf"), np.float64("-inf"), 1.0]

    assert json_safe(values) == [None, None, None, 1.0]


def test_enums_and_nested_containers_are_converted() -> None:
    converted = json_safe({1: (Color.RED, {"inner": [np.int64(3)]})})

    assert converted == {"1": ["red", {"inner": [3]}]}


def test_result_can_be_dumped_as_json() -> None:
    value = {"day": date(2026, 3, 8), "ratio": np.float32(0.25), "bad": float("nan")}

    assert json.loads(json.dumps(json_safe(value))) == {
        "day": "2026-03-08",
        "ratio": 0.25,
        "bad": None,
    }
