"""用本機的型態檢驗 K 線（2020 年起）跑 `displacement_bos_4h` 的離線回測，不讀寫資料庫。

python -m scripts.backtest_pattern_data

撮合、成本、決策與風險限制就是正式的回測引擎，只有資料來源不同，而且沒有資金費率。
這段行情已經用來挑選規則，結果只供參考，不是驗收。
"""

from collections import defaultdict
from collections.abc import Sequence
from datetime import UTC, datetime

from app.core.timeframes import Timeframe
from app.modules.backtesting.config import BacktestSpec, EntryOrderType, ExecutionConfig
from app.modules.backtesting.metrics import average_r_interval, compute_metrics
from app.modules.backtesting.signals import generate_signals
from app.modules.backtesting.simulator import SymbolMarket, simulate
from app.modules.backtesting.types import Trade
from app.modules.pattern_study.path import resample
from app.modules.risk_management.contract import ContractSpec
from app.modules.setups.definition_io import builtin_definitions
from scripts.validate_patterns import PATH_TIMEFRAME, SYMBOLS, load

DEFINITION = "displacement_bos_4h"
START = datetime(2020, 3, 1, tzinfo=UTC)
END = datetime(2026, 12, 25, tzinfo=UTC)
MAX_HOLDING_BARS = 48
# OKX 永續合約目前的規格：面值、價格單位、張數單位、最少張數、最高槓桿
CONTRACTS = {
    "BTC-USDT-SWAP": ContractSpec("BTC-USDT-SWAP", 0.01, 0.1, 0.01, 0.01, 100.0),
    "ETH-USDT-SWAP": ContractSpec("ETH-USDT-SWAP", 0.1, 0.01, 0.01, 0.01, 100.0),
}


def build_spec() -> BacktestSpec:
    return BacktestSpec(
        exchange="okx",
        symbols=SYMBOLS,
        start=START,
        end=END,
        definitions=(builtin_definitions()[DEFINITION],),
        warmup_days=60,  # 本機資料從 2019-12-29 開始
        execution=ExecutionConfig(
            timeframe=PATH_TIMEFRAME,
            entry_order=EntryOrderType.MARKET,
            max_holding_bars=MAX_HOLDING_BARS,
        ),
    )


def describe(label: str, trades: Sequence[Trade]) -> str:
    mean = sum(trade.r_net for trade in trades) / len(trades)
    gross = sum(trade.r_gross for trade in trades) / len(trades)
    wins = sum(trade.is_win for trade in trades) / len(trades)
    return (
        f"{label} | {len(trades)} 筆 | 勝率 {wins:.1%} | 毛 {gross:+.3f}R | 淨 {mean:+.3f}R "
        f"| {average_r_interval(trades)}"
    )


def main() -> None:
    spec = build_spec()
    markets, signals, invalidations = {}, [], []
    for symbol in SYMBOLS:
        base = load(symbol)
        series = {
            timeframe: base if timeframe is PATH_TIMEFRAME else resample(base, timeframe)
            for timeframe in {*spec.engine_timeframes, spec.regime.timeframe, Timeframe.H4}
        }
        found = generate_signals(symbol, series, spec=spec)
        signals.extend(found.signals)
        invalidations.extend(found.invalidations)
        markets[symbol] = SymbolMarket(CONTRACTS[symbol], base)
    result = simulate(spec, markets, signals, invalidations)
    groups: dict[str, list[Trade]] = defaultdict(list)
    for trade in result.trades:
        for key in ("全部", str(trade.entry_time.year), trade.symbol, trade.direction.value):
            groups[key].append(trade)
    print(f"訊號 {len(signals)}")
    for key in sorted(groups):
        print(describe(key, groups[key]))
    metrics = compute_metrics(
        result, initial_equity=spec.account.initial_equity, start=spec.start, end=spec.end
    )
    print({key: value for key, value in metrics.items() if not isinstance(value, list)})


if __name__ == "__main__":
    main()
