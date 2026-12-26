"""回測（服務 + 資料庫 + API）測試共用的建構工具。

市場資料沿用資料集測試的那一份（固定種子的隨機走勢：5m / 15m / 1H），所以同一批 K 線上
可以先建資料集、訓練模型，再拿那個模型來回測——定義與規則設定完全相同。
"""

from collections.abc import Sequence
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy.orm import Session

from app.models import BacktestJob, BacktestResult, FundingRateRecord, TradingSymbol
from app.modules.backtesting.config import AiFilter, BacktestSpec, ExecutionConfig
from app.modules.backtesting.signals import generate_signals
from app.modules.backtesting.simulator import SimulationResult, simulate
from app.modules.datasets.regime import RegimeConfig
from app.repositories.backtests import results_stmt
from app.services.backtest_jobs import create_backtest_job
from app.services.backtest_run import run_backtest
from app.services.backtest_source import load_market_source
from tests.fixtures.bars import BAR_START
from tests.fixtures.dataset_db import (
    BTC,
    H1,
    M5,
    RANGE_END,
    RANGE_START,
    WARMUP_DAYS,
    make_recipe,
)

MAX_BARS = 100_000
FUNDING_INTERVAL = timedelta(hours=8)
FUNDING_RATE = 0.0001
# 與真實的 OKX USDT 本位合約相同的形狀；價格在 100 附近，所以 tick 用 0.01
CONTRACT: dict[str, Any] = {
    "quote_asset": "USDT",
    "settle_asset": "USDT",
    "contract_value": 0.01,
    "contract_multiplier": 1.0,
    "tick_size": 0.01,
    "lot_size": 0.01,
    "min_order_size": 0.01,
    "max_leverage": 100.0,
}


def give_contract(session: Session, symbol: TradingSymbol, **changes: Any) -> TradingSymbol:
    """替標的填上合約規格（正式環境是由交易所同步的）。"""
    base = symbol.symbol.split("-")[0]
    fields = {**CONTRACT, "base_asset": base, "contract_value_currency": base, **changes}
    for name, value in fields.items():
        setattr(symbol, name, value)
    session.flush()
    return symbol


def store_funding(
    session: Session,
    symbol_id: int,
    *,
    start: datetime = BAR_START,
    count: int = 40,
    rate: float = FUNDING_RATE,
    skip: Sequence[int] = (),
) -> list[datetime]:
    """每 8 小時一筆資金費率；`skip` 列出的那幾筆不寫（模擬資料缺漏）。回傳寫入的結算時間。"""
    moments = [start + FUNDING_INTERVAL * index for index in range(count) if index not in skip]
    session.add_all(
        FundingRateRecord(
            symbol_id=symbol_id, funding_time=moment, funding_rate=rate, source="test"
        )
        for moment in moments
    )
    session.flush()
    return moments


def make_backtest_spec(symbols: tuple[str, ...] = (BTC,), **changes: Any) -> BacktestSpec:
    """與 `make_recipe` 相同的定義與規則設定，5 分鐘撮合，預設的交易成本。"""
    recipe = make_recipe(symbols)
    settings: dict[str, Any] = {
        "exchange": "okx",
        "symbols": symbols,
        "start": RANGE_START,
        "end": RANGE_END,
        "warmup_days": WARMUP_DAYS,
        "definitions": recipe.definitions,
        "smc_configs": recipe.smc_configs,
        "regime": RegimeConfig(timeframe=H1),
        "execution": ExecutionConfig(timeframe=M5, max_holding_bars=48),
        **changes,
    }
    return BacktestSpec(**settings)


def with_filters(spec: BacktestSpec, *filters: tuple[str, float]) -> BacktestSpec:
    """加上模型門檻的同一份設定。"""
    return make_backtest_spec(
        spec.symbols,
        start=spec.start,
        end=spec.end,
        execution=spec.execution,
        management=spec.management,
        account=spec.account,
        risk=spec.risk,
        decision=spec.decision,
        ai_filters=tuple(AiFilter(model_id, threshold) for model_id, threshold in filters),
    )


def new_backtest(
    session: Session, spec: BacktestSpec | None = None, name: str = "test-backtest"
) -> BacktestJob:
    job = create_backtest_job(
        session, name=name, spec=spec or make_backtest_spec(), requested_by="tester"
    )
    session.commit()  # 執行回測的函式會自己管理交易：先把工作紀錄交出去
    return job


def execute(session: Session, job: BacktestJob, **options: Any) -> BacktestJob:
    return run_backtest(session, job.id, **{"max_bars": MAX_BARS, **options})


def results_of(session: Session, job: BacktestJob) -> list[BacktestResult]:
    return list(session.scalars(results_stmt([job.id], with_detail=True)))


def pipeline_result(
    session: Session, spec: BacktestSpec, symbols: Sequence[TradingSymbol]
) -> SimulationResult:
    """直接執行純運算的流程（讀資料庫裡的資料），作為「資料庫裡應該有什麼」的對照。"""
    sources = [load_market_source(session, spec, symbol) for symbol in symbols]
    engine_timeframes = {*spec.engine_timeframes, spec.regime.timeframe}
    detected = [
        generate_signals(
            source.symbol,
            {tf: bars for tf, bars in source.data.series.items() if tf in engine_timeframes},
            spec=spec,
            funding=source.data.funding,
        )
        for source in sources
    ]
    return simulate(
        spec,
        {source.symbol: source.market(spec) for source in sources},
        [signal for item in detected for signal in item.signals],
        [event for item in detected for event in item.invalidations],
    )
