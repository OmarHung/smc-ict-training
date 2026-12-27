"""比較 `displacement_bos_4h` 把停損與停利一起放大之後，扣成本的表現。不讀寫資料庫。

python -m scripts.compare_exit_scale

設定與判斷標準寫在 PATTERN_VALIDATION.md「停損停利放大」，在跑之前就寫定。
"""

from collections import Counter
from collections.abc import Sequence
from dataclasses import replace
from datetime import datetime

import numpy as np

from app.core.bootstrap import resampled_means
from app.modules.backtesting.metrics import compute_metrics
from app.modules.backtesting.simulator import SimulationResult, SymbolMarket, simulate
from app.modules.backtesting.types import Trade
from app.modules.setups.definition import SetupDefinition
from app.modules.setups.definition_io import builtin_definitions
from app.modules.smc.types import Bar
from scripts.backtest_pattern_data import (
    CONTRACTS,
    DEFINITION,
    build_spec,
    describe,
    find_signals,
    period_of,
)
from scripts.validate_patterns import SYMBOLS, load

BASELINE = 1.0
SCALES = (1.5, 2.0)
STOP_MARGIN_ATR = 0.5
"""現行設定是停損 1 ATR、上限 1.5 ATR；放大時保留相同的餘裕。"""
TAIL_PCT = 100 * 0.05 / len(SCALES) / 2


def scaled(scale: float) -> SetupDefinition:
    base = builtin_definitions()[DEFINITION]
    return replace(
        base,
        stop_loss=replace(base.stop_loss, buffer_atr=scale),
        max_risk_atr=scale + STOP_MARGIN_ATR,
    )


def run(scale: float, bases: dict[str, list[Bar]]) -> SimulationResult:
    spec = build_spec(scaled(scale))
    signals, invalidations = find_signals(spec, bases)
    markets = {symbol: SymbolMarket(CONTRACTS[symbol], base) for symbol, base in bases.items()}
    result = simulate(spec, markets, signals, invalidations)
    metrics = compute_metrics(
        result, initial_equity=spec.account.initial_equity, start=spec.start, end=spec.end
    )
    hours = metrics["average_holding_seconds"] / 3600
    print(
        f"\n停損 {scale:g} ATR：平均持有 {hours:.1f} 小時，"
        f"總報酬 {metrics['total_return_pct']:.1f}%"
    )
    print("  回撤", {key: value for key, value in metrics.items() if "drawdown_pct" in key})
    print("  出場", dict(Counter(trade.exit_reason.value for trade in result.trades)))
    print("  沒有交易", {k: v for k, v in result.decisions.items() if ":" in k})
    keys = [period_of(trade) for trade in result.trades]
    years = [str(trade.entry_time.year) for trade in result.trades]
    for labels in (["全部"] * len(keys), keys, years):
        for label in sorted(set(labels)):
            chosen = [t for t, item in zip(result.trades, labels, strict=True) if item == label]
            print(" ", describe(label, chosen))
    return result


def compare(baseline: Sequence[Trade], changed: Sequence[Trade], period: str) -> str:
    """同一個訊號的淨 R 差，依成立時間排序後以區塊重抽。"""

    def index(trades: Sequence[Trade]) -> dict[tuple[datetime, str], float]:
        return {
            (trade.detected_at, trade.symbol): trade.r_net
            for trade in trades
            if period_of(trade) == period
        }

    first, second = index(baseline), index(changed)
    shared = sorted(first.keys() & second.keys())
    gaps = np.array([second[key] - first[key] for key in shared])
    draws = resampled_means(gaps[:, None])[:, 0]
    low, high = np.percentile(draws, [TAIL_PCT, 100 - TAIL_PCT])
    return (
        f"{period} | 配對 {len(shared)} 筆（只有現行 {len(first) - len(shared)}、"
        f"只有新設定 {len(second) - len(shared)}）"
        f"| 差 {gaps.mean():+.3f}（{low:+.3f}～{high:+.3f}）"
    )


def main() -> None:
    bases = {symbol: load(symbol) for symbol in SYMBOLS}
    results = {scale: run(scale, bases) for scale in (BASELINE, *SCALES)}
    for scale in SCALES:
        print(f"\n{scale:g} ATR 減去現行（97.5% 區間）")
        for period in ("2020～2022", "2023 年以後"):
            print(" ", compare(results[BASELINE].trades, results[scale].trades, period))


if __name__ == "__main__":
    main()
