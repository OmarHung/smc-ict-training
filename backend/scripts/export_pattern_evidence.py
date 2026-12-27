"""把 3.0.0 測試期每一種型態的歷史成立率，匯出成前端顯示用的 JSON。

python -m scripts.export_pattern_evidence

只整理已經存下的結果，不訓練、不讀行情。標示的規則見 docs/concepts/PATTERN_EVIDENCE.md。
"""

import json
import sys
from pathlib import Path
from typing import Any

import numpy as np
from numpy.typing import NDArray

ROOT = Path(__file__).resolve().parents[2]
VERSION = "3.0.0"
SOURCE = ROOT / "ml" / "experiments" / "pattern_net_flow"
TARGET = ROOT / "frontend" / "src" / "features" / "chart" / "overlay" / "patternEvidence.json"
PERIOD = {"from": "2023-01", "to": "2026-12"}
SYMBOLS = ("BTC-USDT-SWAP", "ETH-USDT-SWAP")
BREAK_EVEN = {"1H": 0.55, "4H": 0.53}
PASSED_EARLIER = frozenset(
    {
        ("1H", "displacement"),
        ("1H", "bos_displacement"),
        ("1H", "sweep_mss"),
        ("4H", "displacement"),
        ("4H", "bos_displacement"),
    }
)
"""PATTERN_VALIDATION.md 第二輪通過的五項。"""
ROUNDS = 2000
SEED = 7
DIGITS = 6
"""多留幾位，畫面再取一次小數時才不會差 0.1。"""


def level(timeframe: str, pattern: str, low: float) -> str:
    """`low`：2023 年以後比隨機多的幅度，95% 區間的下限。"""
    if (timeframe, pattern) not in PASSED_EARLIER:
        return "unproven"
    return "supported" if low > 0 else "faded"


def net_r_range(
    values: NDArray[np.float64], blocks: NDArray[np.int64]
) -> tuple[float, float, float]:
    """平均 R 與 95% 區間；以時間區塊重抽，和其他檢驗相同。"""
    _, place = np.unique(blocks, return_inverse=True)
    totals, counts = np.bincount(place, values), np.bincount(place)
    picks = np.random.default_rng(SEED).integers(0, len(counts), (ROUNDS, len(counts)))
    means = totals[picks].sum(axis=1) / counts[picks].sum(axis=1)
    low, high = np.percentile(means, [2.5, 97.5])
    return float(values.mean()), float(low), float(high)


def make_row(name: str, result: dict[str, Any], arrays: Any) -> dict[str, Any]:
    timeframe, pattern = name.split(" ")
    effect = result["kind"]["report"]["all_effect"]
    mean, low, high = net_r_range(arrays[f"{pattern}.net_r"], arrays[f"{pattern}.simple.block"])
    numbers = {
        "hitRate": effect["hit_rate"],
        "randomRate": effect["expected_rate"],
        "difference": effect["difference"],
        "low": effect["low"],
        "high": effect["high"],
        "netR": mean,
        "netRLow": low,
        "netRHigh": high,
    }
    return {
        "timeframe": timeframe,
        "pattern": pattern,
        "level": level(timeframe, pattern, effect["low"]),
        "count": effect["count"],
        **{key: round(value, DIGITS) for key, value in numbers.items()},
    }


def export(source: Path) -> dict[str, Any]:
    saved = json.loads((source / f"{VERSION}.json").read_text(encoding="utf-8"))
    arrays = {name: np.load(source / VERSION / f"{name}-test.npz") for name in BREAK_EVEN}
    rows = [
        make_row(name, result, arrays[name.split(" ")[0]])
        for name, result in saved["results"].items()
    ]
    return {
        "version": VERSION,
        "fingerprint": saved["fingerprint"],
        "period": PERIOD,
        "symbols": SYMBOLS,
        "breakEven": BREAK_EVEN,
        "rows": rows,
    }


def main() -> None:
    if not (SOURCE / f"{VERSION}.json").exists():
        sys.exit("找不到 3.0.0 的結果檔；它只存在執行訓練的那台電腦")
    text = json.dumps(export(SOURCE), ensure_ascii=False, indent=2)
    TARGET.write_text(text + "\n", encoding="utf-8", newline="\n")
    print("已寫入", TARGET.relative_to(ROOT))


if __name__ == "__main__":
    main()
