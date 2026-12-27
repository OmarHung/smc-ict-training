"""用本機的型態檢驗 K 線（2020 年起）跑 `displacement_bos_4h` 的離線回測，不讀寫資料庫。

python -m scripts.backtest_pattern_data

撮合、成本、決策與風險限制就是正式的回測引擎，只有資料來源不同，資金費率用假設的固定值。
這段行情已經用來挑選規則，結果只供參考，不是驗收。
"""

from collections import defaultdict
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime, timedelta

from app.core.timeframes import Timeframe
from app.modules.backtesting.config import BacktestSpec, EntryOrderType, ExecutionConfig
from app.modules.backtesting.metrics import average_r_interval, compute_metrics
from app.modules.backtesting.signals import generate_signals
from app.modules.backtesting.simulator import SimulationResult, SymbolMarket, simulate
from app.modules.backtesting.types import Invalidation, Signal, Trade
from app.modules.features.extractor import FundingRates
from app.modules.pattern_study.path import resample
from app.modules.risk_management.contract import ContractSpec
from app.modules.setups.definition import SetupDefinition
from app.modules.setups.definition_io import builtin_definitions
from app.modules.smc.types import Bar
from scripts.validate_patterns import PATH_TIMEFRAME, SYMBOLS, load

DEFINITION = "displacement_bos_4h"
START = datetime(2020, 3, 1, tzinfo=UTC)
END = datetime(2026, 12, 25, tzinfo=UTC)
MAX_HOLDING_BARS = 48
RECENT = datetime(2023, 1, 1, tzinfo=UTC)
FUNDING_INTERVAL = timedelta(hours=8)
FUNDING_SCENARIOS = (0.0, 0.0001)
# OKX 永續合約目前的規格：面值、價格單位、張數單位、最少張數、最高槓桿
CONTRACTS = {
    "BTC-USDT-SWAP": ContractSpec("BTC-USDT-SWAP", 0.01, 0.1, 0.01, 0.01, 100.0),
    "ETH-USDT-SWAP": ContractSpec("ETH-USDT-SWAP", 0.1, 0.01, 0.01, 0.01, 100.0),
}


def build_spec(definition: SetupDefinition | None = None) -> BacktestSpec:
    return BacktestSpec(
        exchange="okx",
        symbols=SYMBOLS,
        start=START,
        end=END,
        definitions=(definition or builtin_definitions()[DEFINITION],),
        warmup_days=60,  # 本機資料從 2019-12-29 開始
        execution=ExecutionConfig(
            timeframe=PATH_TIMEFRAME,
            entry_order=EntryOrderType.MARKET,
            max_holding_bars=MAX_HOLDING_BARS,
        ),
    )


def period_of(trade: Trade) -> str:
    return "2023 年以後" if trade.entry_time >= RECENT else "2020～2022"


def describe(label: str, trades: Sequence[Trade]) -> str:
    """每筆平均，單位 R。毛利扣掉手續費、滑價與點差、資金費率就是淨利。"""
    count = len(trades)
    gross, net = (
        sum(getattr(trade, name) for trade in trades) / count for name in ("r_gross", "r_net")
    )
    fees, slippage, funding = (
        sum(getattr(trade, name) / trade.initial_risk for trade in trades) / count
        for name in ("fees", "slippage_cost", "funding")
    )
    wins = sum(trade.is_win for trade in trades) / count
    found = average_r_interval(trades)
    interval = "—" if found is None else f"{found['low']:+.2f}～{found['high']:+.2f}"
    return (
        f"{label} | {count} 筆 | 勝率 {wins:.1%} | 毛 {gross:+.3f} | 手續費 {fees:.3f} "
        f"| 滑價 {slippage:.3f} | 資金費率 {funding:+.3f} | 淨 {net:+.3f}（{interval}）"
    )


def constant_funding(rate: float) -> FundingRates:
    """每次結算都是同一個費率。本機沒有歷史費率，只能用假設值看影響有多大。"""
    count = int((END - START) / FUNDING_INTERVAL)
    return tuple((START + FUNDING_INTERVAL * index, rate) for index in range(count))


def report(result: SimulationResult, spec: BacktestSpec) -> None:
    groups: dict[str, list[Trade]] = defaultdict(list)
    for trade in result.trades:
        period = period_of(trade)
        for key in (
            "全部",
            str(trade.entry_time.year),
            period,
            f"{period} {trade.symbol}",
            f"{period} {trade.direction.value}",
        ):
            groups[key].append(trade)
    for key in sorted(groups):
        print(describe(key, groups[key]))
    metrics = compute_metrics(
        result, initial_equity=spec.account.initial_equity, start=spec.start, end=spec.end
    )
    print({key: value for key, value in metrics.items() if not isinstance(value, list)})


def find_signals(
    spec: BacktestSpec, bases: Mapping[str, Sequence[Bar]]
) -> tuple[list[Signal], list[Invalidation]]:
    signals: list[Signal] = []
    invalidations: list[Invalidation] = []
    for symbol, base in bases.items():
        series = {
            timeframe: base if timeframe is PATH_TIMEFRAME else resample(base, timeframe)
            for timeframe in {*spec.engine_timeframes, spec.regime.timeframe, Timeframe.H4}
        }
        found = generate_signals(symbol, series, spec=spec)
        signals.extend(found.signals)
        invalidations.extend(found.invalidations)
    return signals, invalidations


def main() -> None:
    spec = build_spec()
    bases = {symbol: load(symbol) for symbol in SYMBOLS}
    signals, invalidations = find_signals(spec, bases)
    print(f"訊號 {len(signals)}")
    for rate in FUNDING_SCENARIOS:
        funding = constant_funding(rate) if rate else ()
        markets = {
            symbol: SymbolMarket(CONTRACTS[symbol], base, funding) for symbol, base in bases.items()
        }
        print(f"\n資金費率每 8 小時 {rate:.2%}")
        report(simulate(spec, markets, signals, invalidations), spec)


if __name__ == "__main__":
    main()
