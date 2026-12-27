"""匯出給圖表的型態證據：標示規則與數字的來源。"""

import json
from pathlib import Path

import numpy as np
import pytest

from scripts import export_pattern_evidence as script


@pytest.mark.parametrize(
    ("timeframe", "pattern", "low", "expected"),
    [
        ("4H", "bos_displacement", 0.01, "supported"),
        ("1H", "bos_displacement", -0.01, "faded"),
        ("1H", "bos_displacement", 0.0, "faded"),
        ("1H", "fvg", 0.05, "unproven"),
        ("4H", "sweep_mss", 0.05, "unproven"),
    ],
)
def test_level_needs_the_earlier_test_and_a_recent_edge(
    timeframe: str, pattern: str, low: float, expected: str
) -> None:
    assert script.level(timeframe, pattern, low) == expected


def test_export_copies_the_saved_result(tmp_path: Path) -> None:
    effect = {
        "count": 40,
        "hit_rate": 0.55,
        "expected_rate": 0.45,
        "difference": 0.1,
        "low": 0.02,
        "high": 0.18,
        "p_value": 0.01,
    }
    result = {"kind": {"report": {"all_effect": effect}}}
    saved = {"fingerprint": "abc", "results": {"4H displacement": result}}
    (tmp_path / "3.0.0.json").write_text(json.dumps(saved), encoding="utf-8")
    (tmp_path / "3.0.0").mkdir()
    values = np.tile([1.0, -1.1], 20)
    arrays = {"displacement.net_r": values, "displacement.simple.block": np.arange(40) // 4}
    for name in ("1H", "4H"):
        np.savez(tmp_path / "3.0.0" / f"{name}-test.npz", **arrays)
    row = script.export(tmp_path)["rows"][0]
    assert row["level"] == "supported" and row["count"] == 40 and row["hitRate"] == 0.55
    assert row["netR"] == pytest.approx(-0.05) and row["netRLow"] <= row["netR"] <= row["netRHigh"]


def test_the_committed_file_follows_the_rule() -> None:
    content = json.loads(script.TARGET.read_text(encoding="utf-8"))
    assert content["version"] == script.VERSION and len(content["rows"]) == 15
    for row in content["rows"]:
        assert row["level"] == script.level(row["timeframe"], row["pattern"], row["low"])
        assert row["difference"] == pytest.approx(row["hitRate"] - row["randomRate"], abs=2e-4)
