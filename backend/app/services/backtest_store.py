"""把回測的結果存下來：每個策略的績效報告、逐筆交易、權益曲線與分組績效。

全部寫在呼叫端的交易裡（不 commit）：任何一步失敗，這次回測就完全不留下結果。
"""

import uuid
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from sqlalchemy.orm import Session

from app.core.jsonable import json_safe
from app.models import (
    BacktestEquityPoint,
    BacktestJob,
    BacktestMetric,
    BacktestResult,
    BacktestTrade,
)
from app.modules.backtesting.config import BacktestSpec
from app.modules.backtesting.curve import equity_curve
from app.modules.backtesting.metrics import compute_metrics, trade_statistics
from app.modules.backtesting.report import breakdowns, result_checksum
from app.modules.backtesting.simulator import SimulationResult
from app.modules.backtesting.types import Trade
from app.modules.setups.types import DetectedSetup
from app.repositories.backtests import write_rows

BASELINE_LABEL = "純規則策略"
OVERALL_DIMENSION = "overall"
OVERALL_KEY = "all"
# `trade_statistics` 的欄位裡，直接對應到 `backtest_metrics` 欄位的那些
_METRIC_COLUMNS = (
    "trades",
    "wins",
    "losses",
    "win_rate",
    "net_profit",
    "gross_profit_before_costs",
    "fees",
    "slippage",
    "funding",
    "profit_factor",
    "expectancy",
    "average_r",
    "average_r_before_costs",
    "total_r",
    "average_win_r",
    "average_loss_r",
    "average_holding_seconds",
    "is_small_sample",
)
# Setup 成立之後才知道的事：存下來的是成立當下的 Setup，不帶這些欄位
_FUTURE_SETUP_KEYS = ("invalidated_at", "invalidation_reason")


@dataclass(frozen=True, slots=True, eq=False)
class Variant:
    """回測裡的一個策略：純規則的基準，或加上一個模型門檻或一份 LLM 審查。"""

    key: str
    label: str
    result: SimulationResult
    model_id: uuid.UUID | None = None
    threshold: float | None = None
    review_set_id: uuid.UUID | None = None
    comparison: Mapping[str, Any] | None = None
    """與純規則基準的比較；基準自己沒有。"""
    warnings: tuple[str, ...] = ()
    """只跟這個策略有關的提醒（模型適用的範圍、沒有分數的 Setup）。"""

    @property
    def is_baseline(self) -> bool:
        return self.model_id is None and self.review_set_id is None


def _result_record(
    job: BacktestJob, spec: BacktestSpec, variant: Variant, position: int
) -> BacktestResult:
    metrics = compute_metrics(
        variant.result,
        initial_equity=spec.account.initial_equity,
        start=spec.start,
        end=spec.end,
    )
    # 提醒只放在一個地方：績效報告上。與基準比較時發現的事（樣本內的筆數、樣本外沒有
    # 可以比較的交易）修飾的是績效本身，所以也寫在這裡，排在模型的提醒之前
    comparison = None if variant.comparison is None else dict(variant.comparison)
    notes = comparison.pop("warnings", ()) if comparison else ()
    metrics["warnings"] = [*metrics["warnings"], *notes, *variant.warnings]
    evidence = comparison or {}
    return BacktestResult(
        id=uuid.uuid4(),
        job_id=job.id,
        variant=variant.key,
        label=variant.label,
        position=position,
        is_baseline=variant.is_baseline,
        model_id=variant.model_id,
        threshold=variant.threshold,
        review_set_id=variant.review_set_id,
        trade_count=metrics["trades"],
        net_profit=metrics["net_profit"],
        total_return_pct=metrics["total_return_pct"],
        max_drawdown_pct=metrics["max_drawdown_pct"],
        win_rate=metrics["win_rate"],
        profit_factor=metrics["profit_factor"],
        average_r=metrics["average_r"],
        sharpe=metrics["sharpe"]["value"],
        verdict=evidence.get("verdict"),
        out_of_sample_from=evidence.get("out_of_sample_from"),
        in_sample_trades=evidence.get("in_sample_filtered_trades"),
        metrics=json_safe(metrics),
        comparison=None if comparison is None else json_safe(comparison),
        checksum=result_checksum(variant.result),
    )


def _setup_record(setup: DetectedSetup) -> dict[str, Any]:
    record = setup.to_dict()
    for key in _FUTURE_SETUP_KEYS:
        record.pop(key, None)
    return json_safe(record)


def _trade_row(
    result_id: uuid.UUID, trade: Trade, setups: Mapping[str, DetectedSetup]
) -> dict[str, Any]:
    regime = trade.regime
    return {
        "result_id": result_id,
        "sequence": trade.sequence,
        "setup_id": trade.setup_id,
        "symbol": trade.symbol,
        "definition": trade.definition,
        "model": trade.model,
        "timeframe": trade.timeframe.value,
        "direction": trade.direction.value,
        "detected_at": trade.detected_at,
        "entry_time": trade.entry_time,
        "exit_time": trade.exit_time,
        "entry_price": trade.entry_price,
        "exit_price": trade.exit_price,
        "contracts": trade.contracts,
        "notional": trade.notional,
        "stop_loss": trade.stop_loss,
        "take_profit": trade.take_profit,
        "initial_risk": trade.initial_risk,
        "gross_pnl": trade.gross_pnl,
        "fees": trade.fees,
        "slippage_cost": trade.slippage_cost,
        "funding": trade.funding,
        "net_pnl": trade.net_pnl,
        "r_gross": trade.r_gross,
        "r_net": trade.r_net,
        "exit_reason": trade.exit_reason.value,
        "sessions": list(trade.sessions),
        "trend": regime.trend.value if regime.trend else None,
        "volatility": regime.volatility.value if regime.volatility else None,
        "scores": json_safe(dict(trade.scores)),
        "setup": _setup_record(setups[trade.setup_id]),
        "fills": [fill.to_dict() for fill in trade.fills],
        "notes": list(trade.notes),
    }


def _metric_row(
    result_id: uuid.UUID, dimension: str, key: str, statistics: Mapping[str, Any]
) -> dict[str, Any]:
    interval = statistics["win_rate_interval"]
    return {
        "result_id": result_id,
        "dimension": dimension,
        "key": key,
        **{column: statistics[column] for column in _METRIC_COLUMNS},
        "win_rate_low": interval["low"] if interval else None,
        "win_rate_high": interval["high"] if interval else None,
    }


def _metric_rows(result_id: uuid.UUID, trades: Sequence[Trade]) -> list[dict[str, Any]]:
    rows = [_metric_row(result_id, OVERALL_DIMENSION, OVERALL_KEY, trade_statistics(trades))]
    rows.extend(
        _metric_row(result_id, group["dimension"], group["key"], group)
        for group in breakdowns(trades)
    )
    return rows


def _equity_rows(
    result_id: uuid.UUID, spec: BacktestSpec, result: SimulationResult
) -> list[dict[str, Any]]:
    curve = equity_curve(result.equity, spec.account.initial_equity, spec.start)
    return [
        {
            "result_id": result_id,
            "time": point.time,
            "balance": point.balance,
            "equity": point.equity,
            "equity_low": point.equity_low,
            "drawdown_pct": point.drawdown_pct,
        }
        for point in curve
    ]


def store_results(
    session: Session,
    job: BacktestJob,
    spec: BacktestSpec,
    variants: Sequence[Variant],
    setups: Mapping[str, DetectedSetup],
) -> list[BacktestResult]:
    """寫入每個策略的結果，依 `variants` 的順序（基準在最前面）。

    `setups`：Setup 識別碼 → 成立當下的 Setup，讓每一筆交易可以追溯到「為什麼進場」。
    """
    records: list[BacktestResult] = []
    for position, variant in enumerate(variants):
        record = _result_record(job, spec, variant, position)
        session.add(record)
        session.flush()
        trades = variant.result.trades
        write_rows(
            session, BacktestTrade, [_trade_row(record.id, trade, setups) for trade in trades]
        )
        write_rows(session, BacktestEquityPoint, _equity_rows(record.id, spec, variant.result))
        write_rows(session, BacktestMetric, _metric_rows(record.id, trades))
        records.append(record)
    session.flush()
    return records
