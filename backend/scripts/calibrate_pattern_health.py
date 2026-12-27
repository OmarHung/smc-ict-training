"""型態準度監控的校準：基準值、門檻，以及拿過去的行情重播。只讀開發資料，不讀寫資料庫。

python -m scripts.calibrate_pattern_health
"""

from concurrent.futures import ProcessPoolExecutor
from datetime import UTC, datetime, timedelta

import numpy as np

from app.core.timeframes import Timeframe
from app.modules.monitoring.pattern_health import (
    BASELINE_END,
    WINDOW,
    WORSE_LIMIT,
    standard_error,
)
from app.modules.pattern_study.scoring import STUDY_FRAMES, Effect
from app.modules.research.catalog import DEVELOPMENT
from app.modules.research.evaluation import effect_of
from app.modules.research.observations import Observation
from scripts.explain_research_decay import TARGETS, load_groups

REPLAY_BASELINE_YEAR = 2022
"""重播時假裝只知道 2022 年以前，看監控多久會發現之後的變化。"""
REPLAY_START = datetime(2023, 1, 1, tzinfo=UTC)
REPLAY_END = datetime(2026, 12, 21, tzinfo=UTC)
REPLAY_STEP = timedelta(days=91)
SECONDS_PER_DAY = 86400
SIMULATIONS, WEEKS, WINDOW_WEEKS = 4000, 156, 104
FALSE_ALARM = 0.05
BASELINE_ERROR_RATIO = 0.6
"""基準的誤差約是兩年窗口誤差的幾倍。"""


def _between(
    items: list[Observation], start: datetime, end: datetime, block_days: float
) -> list[Observation]:
    unit = block_days * SECONDS_PER_DAY
    return [item for item in items if start.timestamp() <= item.block * unit < end.timestamp()]


def _text(effect: Effect | None) -> str:
    if effect is None:
        return "沒有資料"
    return f"{effect.count} 次 差 {effect.difference:+.4f} 標準誤 {standard_error(effect) or 0:.4f}"


def replay(target: tuple[str, Timeframe]) -> list[str]:
    pattern, timeframe = target
    block_days = STUDY_FRAMES[timeframe][2]
    validated, items = (
        [item for group in load_groups(pattern, timeframe, end) for item in group]
        for end in (BASELINE_END, DEVELOPMENT.end)
    )
    lines = [f"\n{timeframe.value} {pattern}"]
    lines.append(f"  正式基準 {_text(effect_of(validated))}")
    early = effect_of([item for item in items if item.year <= REPLAY_BASELINE_YEAR])
    lines.append(f"  重播基準 {_text(early)}")
    moment = REPLAY_START
    while early is not None and moment <= REPLAY_END:
        recent = effect_of(_between(items, moment - WINDOW, moment, block_days))
        errors = [standard_error(item) if item else None for item in (recent, early)]
        if recent is not None and None not in errors:
            score = (recent.difference - early.difference) / np.hypot(*errors)
            mark = "  ← 警示" if score <= WORSE_LIMIT else ""
            lines.append(f"  {moment:%Y-%m-%d} {_text(recent)} z={score:+.2f}{mark}")
        moment += REPLAY_STEP
    return lines


def threshold() -> float:
    """三種型態都沒有變、每週看一次，三年內任何一次誤報的機率是 `FALSE_ALARM` 的門檻。"""
    rng = np.random.default_rng(1)
    weekly = rng.normal(size=(SIMULATIONS, len(TARGETS), WINDOW_WEEKS + WEEKS))
    total = np.cumsum(np.pad(weekly, ((0, 0), (0, 0), (1, 0))), axis=2)
    recent = (total[:, :, WINDOW_WEEKS:] - total[:, :, :-WINDOW_WEEKS]) / np.sqrt(WINDOW_WEEKS)
    baseline = rng.normal(size=(SIMULATIONS, len(TARGETS), 1)) * BASELINE_ERROR_RATIO
    scores = (recent - baseline) / np.hypot(1.0, BASELINE_ERROR_RATIO)
    return float(np.quantile(scores.min(axis=(1, 2)), FALSE_ALARM))


def main() -> None:
    print(f"門檻 {threshold():.2f}（採用 {WORSE_LIMIT}）")
    with ProcessPoolExecutor(len(TARGETS)) as pool:
        for lines in pool.map(replay, TARGETS):
            print("\n".join(lines))


if __name__ == "__main__":
    main()
