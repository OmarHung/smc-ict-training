"""型態的效果為什麼變小：只讀開發資料，不讀寫資料庫，也不讀封存資料。

python -m scripts.explain_research_decay distribution   # 只看特徵的分布，不看結果
python -m scripts.explain_research_decay explain
"""

import argparse
from concurrent.futures import ProcessPoolExecutor
from datetime import datetime
from pathlib import Path

import numpy as np

from app.core.timeframes import Timeframe
from app.modules.pattern_study.scoring import STUDY_FRAMES, holm
from app.modules.research.catalog import DEVELOPMENT, PATTERNS
from app.modules.research.decay import Slope, complete, time_slope, within_year_slope
from app.modules.research.observations import Observation, observe
from app.services.research_data import load_development

DATA_DIR = Path(__file__).resolve().parents[2] / "data"
# 事先決定：第一批實驗裡通過的三種型態，以及四個可能的解釋
TARGETS = (
    ("displacement", Timeframe.H1),
    ("displacement", Timeframe.H4),
    ("bos_displacement", Timeframe.H4),
)
EXPLANATIONS = ("atr_percent", "volatility_rank", "volume_ratio", "body_atr")


def load_groups(
    pattern: str, timeframe: Timeframe, end: datetime = DEVELOPMENT.end
) -> list[list[Observation]]:
    return [
        observe(
            load_development(DATA_DIR, symbol, digest),
            timeframe,
            PATTERNS[pattern],
            DEVELOPMENT.start,
            end,
        )
        for symbol, digest in DEVELOPMENT.digests
    ]


def distribution(name: str, groups: list[list[Observation]]) -> None:
    items = [item for group in groups for item in group]
    for year in [None, *sorted({item.year for item in items})]:
        values = [item.values["atr_percent"] for item in items if year is None or item.year == year]
        known = [float(value) for value in values if isinstance(value, float)]
        quartiles = " ".join(f"{value:.2f}" for value in np.percentile(known, [25, 50, 75]))
        print(name, year or "全部", len(known), "ATR% 四分位", quartiles)


def _text(slope: Slope | None) -> str:
    if slope is None:
        return "不能計算"
    value, low, high = (100 * item for item in (slope.value, slope.low, slope.high))
    return f"{value:+.2f}（{low:+.2f}～{high:+.2f}）p={slope.p_value:.3f}"


def explain(name: str, groups: list[list[Observation]], block_days: float) -> dict[str, float]:
    items = complete([item for group in groups for item in group], EXPLANATIONS)
    p_values: dict[str, float] = {}
    base = time_slope(items, block_days)
    print(f"\n{name}：{len(items)} 次；每年改變 {_text(base)}")
    if base is not None:
        p_values[f"{name} 每年"] = base.p_value
    for feature in EXPLANATIONS:
        inside = within_year_slope(groups, feature)
        adjusted = time_slope(items, block_days, [feature])
        print(f"  {feature}：同年內 {_text(inside)}；考慮它之後每年 {_text(adjusted)}")
        if inside is not None:
            p_values[f"{name} {feature}"] = inside.p_value
    return p_values


def analyse(target: tuple[str, Timeframe], action: str) -> dict[str, float]:
    pattern, timeframe = target
    name = f"{timeframe.value} {pattern}"
    groups = load_groups(pattern, timeframe)
    if action == "distribution":
        distribution(name, groups)
        return {}
    return explain(name, groups, STUDY_FRAMES[timeframe][2])


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("distribution", "explain"))
    action = parser.parse_args().action
    p_values: dict[str, float] = {}
    with ProcessPoolExecutor(len(TARGETS)) as pool:
        for found in pool.map(analyse, TARGETS, [action] * len(TARGETS)):
            p_values |= found
    for key, value in sorted(holm(p_values).items(), key=lambda item: item[1]):
        print(f"修正後 p={value:.3f} {key}")


if __name__ == "__main__":
    main()
