"""型態原理檢驗的命令列工具。K 線存成本機檔案，不讀寫資料庫。

python -m scripts.validate_patterns fetch BTC-USDT-SWAP
python -m scripts.validate_patterns run
"""

import argparse
from contextlib import closing
from datetime import UTC, datetime
from itertools import product
from pathlib import Path

import numpy as np
import polars as pl

from app.adapters.exchanges.okx import OkxProvider
from app.core.timeframes import Timeframe
from app.modules.pattern_study.hypotheses import HYPOTHESES, PatternEvent, find_events, trend_reader
from app.modules.pattern_study.path import PricePath, resample
from app.modules.pattern_study.scoring import Market, Score, StudySettings, holm, summarize
from app.modules.smc.types import Bar

FOLDER = Path(__file__).resolve().parents[2] / "data" / "raw" / "pattern_study"
SYMBOLS = ("BTC-USDT-SWAP", "ETH-USDT-SWAP")
PATH_TIMEFRAME = Timeframe.M15
FIRST = datetime(2020, 1, 1, tzinfo=UTC)
LAST = datetime(2026, 12, 26, tzinfo=UTC)
# 主要期間從來沒有用來看過型態的結果；第二段只用來看方向是否一致
PERIODS = {
    "主要 2020-03～2025-01": (datetime(2020, 3, 1, tzinfo=UTC), datetime(2025, 2, 1, tzinfo=UTC)),
    "對照 2025-02～2026-12": (datetime(2025, 2, 1, tzinfo=UTC), LAST),
}
# 時間框架：（判斷趨勢用的大週期、對照的時間範圍、重抽的區塊），單位是天
TIMEFRAMES = {
    Timeframe.H1: (Timeframe.H4, 30.0, 7.0),
    Timeframe.H4: (Timeframe.D1, 90.0, 28.0),
    Timeframe.D1: (Timeframe.D1, 180.0, 56.0),
}
NULL_SETS, NULL_SIZE = 100, 200
SIGNIFICANCE = 0.05


def fetch(symbol: str) -> None:
    rows: list[tuple] = []
    end = LAST
    with closing(OkxProvider()) as provider:
        while end > FIRST:
            page = provider.fetch_candles(symbol, PATH_TIMEFRAME, end=end, limit=300)
            if not page:
                break
            rows.extend(
                (item.open_time, item.open, item.high, item.low, item.close, item.volume)
                for item in page
            )
            end = page[0].open_time
    names = ["open_time", "open", "high", "low", "close", "volume"]
    frame = pl.DataFrame(rows, schema=names, orient="row").unique("open_time").sort("open_time")
    FOLDER.mkdir(parents=True, exist_ok=True)
    frame.write_parquet(FOLDER / f"{symbol}.parquet")
    expected = PATH_TIMEFRAME.count_between(frame["open_time"][0], LAST)
    print(symbol, frame["open_time"][0], len(frame), "缺", expected - len(frame))


def load(symbol: str) -> list[Bar]:
    frame = pl.read_parquet(FOLDER / f"{symbol}.parquet")
    return [Bar(row[0], row[0] + PATH_TIMEFRAME.delta, *row[1:]) for row in frame.iter_rows()]


def null_events(allowed: np.ndarray, rng: np.random.Generator) -> list[PatternEvent]:
    """隨機事件：用來確認「沒有效果時」誤判的比例接近 5%。"""
    return [
        PatternEvent(f"null-{number}", int(index), int(rng.choice([-1, 1])))
        for number in range(NULL_SETS)
        for index in rng.choice(allowed, NULL_SIZE // len(SYMBOLS))
    ]


def collect(distance: float) -> dict[tuple[str, str], list[Score]]:
    scores: dict[tuple[str, str], list[Score]] = {}
    rng = np.random.default_rng(11)
    for symbol in SYMBOLS:
        base = load(symbol)
        path = PricePath.from_bars(base)
        for timeframe, (higher, window, block) in TIMEFRAMES.items():
            bars = resample(base, timeframe)
            events = find_events(bars, trend_reader(resample(base, higher)))
            settings = StudySettings(
                distance_atr=distance, control_window_days=window, block_days=block
            )
            market = Market(bars, path, settings)
            for period, (start, end) in PERIODS.items():
                allowed = market.candidates(start.timestamp(), end.timestamp())
                extra = null_events(allowed, rng) if distance == 1.0 else []
                key = (timeframe.value, period)
                scores.setdefault(key, []).extend(market.score([*events, *extra], allowed))
    return scores


def report(scores: dict[tuple[str, str], list[Score]]) -> None:
    effects = {}
    for (timeframe, period), items in scores.items():
        groups: dict[str, list[Score]] = {}
        for item in items:
            groups.setdefault(item.hypothesis, []).append(item)
        for name, group in groups.items():
            effects[timeframe, period, name] = summarize(group)
    main = next(iter(PERIODS))
    tested = {
        (timeframe, name): effects[timeframe, main, name].p_value
        for timeframe, name in product((item.value for item in TIMEFRAMES), HYPOTHESES)
        if (timeframe, main, name) in effects and effects[timeframe, main, name].p_value is not None
    }
    adjusted = holm(tested)
    for timeframe in (item.value for item in TIMEFRAMES):
        nulls = [
            effect.p_value
            for (frame, period, name), effect in effects.items()
            if frame == timeframe and name.startswith("null-") and effect.p_value is not None
        ]
        if nulls:
            rate = np.mean([value < SIGNIFICANCE for value in nulls])
            print(f"\n## {timeframe}（隨機事件誤判比例 {rate:.1%}，理想 5%）")
        for name, period in product(HYPOTHESES, PERIODS):
            effect = effects.get((timeframe, period, name))
            if effect is None:
                continue
            bounds = (
                f"[{effect.low * 100:+.1f}, {effect.high * 100:+.1f}]"
                if effect.low is not None and effect.high is not None
                else "[樣本不足]"
            )
            tail = ""
            if period == main and (timeframe, name) in adjusted:
                tail = f"p={tested[timeframe, name]:.3f} 修正後={adjusted[timeframe, name]:.3f}"
            print(
                f"{name} | {period[:2]} | n={effect.count} | {effect.hit_rate:.1%} 對 "
                f"{effect.expected_rate:.1%} | {effect.difference * 100:+.1f} {bounds} {tail}"
            )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("fetch").add_argument("symbol", choices=SYMBOLS)
    commands.add_parser("run").add_argument("--distance", type=float, default=1.0)
    arguments = parser.parse_args()
    if arguments.command == "fetch":
        fetch(arguments.symbol)
    else:
        report(collect(arguments.distance))


if __name__ == "__main__":
    main()
