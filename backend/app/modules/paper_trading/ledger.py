"""模擬交易的帳本：把一次模擬（`SessionSimulation`）攤成可以存進資料庫的列。

五種列，各自回答一個問題：

- **訊號**（`signals`）：規則引擎提出的每一個 Setup，決策引擎怎麼決定、為什麼。
  被拒絕的、因為帳戶狀態而沒有進場的都在裡面。
- **進場單**（`orders`）：每一個核准的決策下的那張單，現在怎麼了。
- **部位**（`positions`）：成交之後的部位——還持有的（以最後一根收盤價計算未實現損益），
  以及已經出場的（完整的損益拆分）。
- **交易明細**（`transactions`）：每一筆讓餘額改變的事：成交與資金費率。
  `amount` 是餘額的變化，全部加起來就是「餘額 − 起始資金」。
- **權益**（`equity`）：每一個有 K 線收盤的時刻的餘額與權益。

模擬交易每次都從頭重算（見 `PAPER_TRADING.md`），所以帳本要能回答「過去有沒有變」：
`checksum(until)` 是到某一刻為止所有紀錄的雜湊。上一次算到 T 時的雜湊，必須等於這一次
重算之後 `checksum(until=T)` 的值；不相等就代表已經記下來的歷史被改寫了。
寫入時只需要寫 `changed_since(T)`：T 之後（含）才出現或有變動的列。

停止模擬交易時的強制平倉與取消，在這裡叫做 `session_end`（引擎裡的名稱是回測用的）。
"""

import hashlib
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from app.core.jsonable import json_safe
from app.modules.backtesting.broker import OpenPosition
from app.modules.backtesting.config import BacktestSpec
from app.modules.backtesting.simulator import DecisionRecord, SessionSimulation
from app.modules.backtesting.types import ENTRY, ExitReason, Fill, OrderOutcome, Trade
from app.modules.risk_management.contract import ContractSpec
from app.modules.setups.types import DetectedSetup

SESSION_END = "session_end"
"""模擬交易停止（或帳戶權益歸零）時，部位被強制平倉、進場單被取消。"""
PENDING = "pending"
OPEN = "open"
CLOSED = "closed"
FUNDING = "funding"

_FORCED = {ExitReason.END_OF_BACKTEST.value: SESSION_END}
# Setup 成立之後才知道的事：存下來的是成立當下的 Setup，不帶這些欄位
_FUTURE_SETUP_KEYS = ("invalidated_at", "invalidation_reason")
# 同一個時刻、同一個部位的先後（與事件迴圈相同）：一般的成交 → 資金費率 → 到期與強制平倉
_RANK_FILL, _RANK_FUNDING, _RANK_CLOSE_OUT = range(3)
_CLOSE_OUT_KINDS = frozenset({ExitReason.TIME_LIMIT.value, ExitReason.END_OF_BACKTEST.value})

Row = dict[str, Any]


def _named(value: str) -> str:
    return _FORCED.get(value, value)


def session_named(counts: Mapping[str, int]) -> dict[str, int]:
    """各種結局的筆數，把引擎裡回測用的名稱換成模擬交易的（`end_of_backtest` → `session_end`）。"""
    return {_named(name): count for name, count in counts.items()}


@dataclass(frozen=True, slots=True)
class Ledger:
    """到 `as_of` 為止的帳本。每一列都是欄位名稱 → 值（時間是 datetime）。"""

    as_of: datetime
    signals: tuple[Row, ...]
    """依決策的先後。"""
    orders: tuple[Row, ...]
    """依下單的先後。"""
    positions: tuple[Row, ...]
    """已經出場的（依出場的先後）在前，還持有的在後。"""
    transactions: tuple[Row, ...]
    """依 `sequence`（時間先後）。"""
    equity: tuple[Row, ...]

    def changed_since(self, moment: datetime | None) -> "Ledger":
        """`moment` 之後（含）才出現、或有變動的列；`None` 代表全部。

        訊號寫下之後不會變；進場單與部位在了結之前會變；交易明細與權益只會增加。
        剛好在 `moment` 的列也算：停止時是在同一個時刻多出平倉與取消。
        """
        if moment is None:
            return self
        return Ledger(
            as_of=self.as_of,
            signals=tuple(row for row in self.signals if row["detected_at"] >= moment),
            orders=tuple(
                row for row in self.orders if row["closed_at"] is None or row["closed_at"] >= moment
            ),
            positions=tuple(
                row
                for row in self.positions
                if row["exit_time"] is None or row["exit_time"] >= moment
            ),
            transactions=tuple(row for row in self.transactions if row["time"] >= moment),
            equity=tuple(row for row in self.equity if row["time"] >= moment),
        )

    def checksum(self, until: datetime | None = None) -> str:
        """到 `until`（預設是 `as_of`）為止所有紀錄的雜湊。

        涵蓋每一個決策、每一張進場單的結局、每一筆成交與資金費率、每一個時刻的權益。
        數值以 `repr` 寫入：差一個最小單位也會得到不同的雜湊。
        """
        moment = self.as_of if until is None else until
        digest = hashlib.sha256()
        for line in _history(self, moment):
            digest.update(line.encode())
            digest.update(b"\n")
        return digest.hexdigest()


def _history(ledger: Ledger, until: datetime) -> Iterable[str]:
    for row in ledger.signals:
        if row["detected_at"] <= until:
            yield _line("signal", row, _SIGNAL_KEYS)
    closed = [row for row in ledger.orders if row["closed_at"] and row["closed_at"] <= until]
    for row in sorted(closed, key=lambda item: (item["closed_at"], item["setup_id"])):
        yield _line("order", row, _ORDER_KEYS)
    for row in ledger.transactions:
        if row["time"] <= until:
            yield _line("transaction", row, _TRANSACTION_KEYS)
    for row in ledger.equity:
        if row["time"] <= until:
            yield _line("equity", row, _EQUITY_KEYS)


_SIGNAL_KEYS = (
    "detected_at",
    "setup_id",
    "action",
    "reason",
    "entry_price",
    "stop_loss",
    "take_profit",
    "contracts",
    "score",
)
_ORDER_KEYS = ("closed_at", "setup_id", "status")
_TRANSACTION_KEYS = (
    "sequence",
    "time",
    "setup_id",
    "kind",
    "contracts",
    "price",
    "fee",
    "rate",
    "amount",
)
_EQUITY_KEYS = ("time", "balance", "equity")


def _line(kind: str, row: Mapping[str, Any], keys: Sequence[str]) -> str:
    values = (
        value.isoformat() if isinstance(value, datetime) else repr(value)
        for value in (row[key] for key in keys)
    )
    return f"{kind}|{'|'.join(values)}"


# ---- 訊號 ----
def _setup_record(setup: DetectedSetup) -> dict[str, Any]:
    record = setup.to_dict()
    for key in _FUTURE_SETUP_KEYS:
        record.pop(key, None)
    return dict(json_safe(record))


def _signal_row(record: DecisionRecord) -> Row:
    setup, decision, size = record.signal.setup, record.decision, record.decision.size
    regime = record.signal.regime
    score = record.scores[0] if record.scores else None
    risk_checks = () if decision.risk is None else decision.risk.checks
    features = record.signal.features
    return {
        "setup_id": setup.setup_id,
        "symbol": setup.symbol,
        "definition": setup.definition,
        "definition_version": setup.definition_version,
        "model": setup.model,
        "timeframe": setup.timeframe.value,
        "direction": setup.direction.value,
        "setup_status": setup.status.value,
        "detected_at": record.time,
        "expires_at": setup.expires_at,
        "action": decision.action.value,
        "reason": decision.reason,
        "checks": [
            {"name": check.name, "passed": check.passed, "detail": check.detail}
            for check in decision.checks
        ],
        "risk_checks": [
            {
                "name": check.name,
                "passed": check.passed,
                "detail": check.detail,
                "scope": str(check.scope),
            }
            for check in risk_checks
        ],
        "entry_price": record.entry_price,
        "stop_loss": record.stop_loss,
        "take_profit": record.take_profit,
        "contracts": size.contracts if size else None,
        "notional": size.notional if size else None,
        "margin": size.margin if size else None,
        "risk_amount": size.risk_amount if size else None,
        "risk_budget": size.risk_budget if size else None,
        "score": score.score if score else None,
        "threshold": score.threshold if score else None,
        "scored_by": score.name if score else None,
        "sessions": list(record.signal.sessions),
        "trend": regime.trend.value if regime.trend else None,
        "volatility": regime.volatility.value if regime.volatility else None,
        "setup": _setup_record(setup),
        "features": None if features is None else dict(json_safe(dict(features))),
    }


# ---- 進場單 ----
def _order_rows(simulation: SessionSimulation, spec: BacktestSpec) -> list[Row]:
    closures = {event.setup_id: event for event in simulation.order_events}
    rows: list[Row] = []
    for record in simulation.decisions:
        size = record.decision.size
        if not record.decision.is_order or size is None:
            continue
        setup = record.signal.setup
        closure = closures.get(setup.setup_id)
        rows.append(
            {
                "setup_id": setup.setup_id,
                "symbol": setup.symbol,
                "direction": setup.direction.value,
                "order_type": spec.execution.entry_order.value,
                "price": record.entry_price,
                "stop_loss": record.stop_loss,
                "take_profit": record.take_profit,
                "contracts": size.contracts,
                "risk_amount": size.risk_amount,
                "submitted_at": record.time,
                # 與撮合相同：跨過期限的那一根不算
                "deadline": setup.timeframe.floor(setup.expires_at),
                "status": PENDING if closure is None else _order_status(closure.outcome),
                "closed_at": None if closure is None else closure.time,
            }
        )
    return rows


def _order_status(outcome: OrderOutcome) -> str:
    return SESSION_END if outcome is OrderOutcome.END_OF_BACKTEST else outcome.value


# ---- 部位 ----
def _fill_record(fill: Fill) -> dict[str, Any]:
    return {**fill.to_dict(), "kind": _named(fill.kind)}


def _closed_row(trade: Trade) -> Row:
    regime = trade.regime
    return {
        "setup_id": trade.setup_id,
        "symbol": trade.symbol,
        "definition": trade.definition,
        "model": trade.model,
        "timeframe": trade.timeframe.value,
        "direction": trade.direction.value,
        "status": CLOSED,
        "sequence": trade.sequence,
        "detected_at": trade.detected_at,
        "entry_time": trade.entry_time,
        "entry_price": trade.entry_price,
        "initial_contracts": trade.contracts,
        "contracts": 0.0,
        "notional": trade.notional,
        "initial_stop_loss": trade.stop_loss,
        "stop_loss": trade.stop_loss,
        "take_profit": trade.take_profit,
        "initial_risk": trade.initial_risk,
        "mark_price": None,
        "unrealized_pnl": None,
        "holding_deadline": None,
        "fees": trade.fees,
        "funding": trade.funding,
        "exit_time": trade.exit_time,
        "exit_price": trade.exit_price,
        "gross_pnl": trade.gross_pnl,
        "slippage_cost": trade.slippage_cost,
        "net_pnl": trade.net_pnl,
        "r_gross": trade.r_gross,
        "r_net": trade.r_net,
        "exit_reason": _named(trade.exit_reason.value),
        "sessions": list(trade.sessions),
        "trend": regime.trend.value if regime.trend else None,
        "volatility": regime.volatility.value if regime.volatility else None,
        "scores": dict(json_safe(dict(trade.scores))),
        "fills": [_fill_record(fill) for fill in trade.fills],
        "notes": list(trade.notes),
    }


def _open_row(position: OpenPosition, contract: ContractSpec) -> Row:
    ticket, setup, regime = position.ticket, position.ticket.setup, position.ticket.signal.regime
    return {
        "setup_id": setup.setup_id,
        "symbol": setup.symbol,
        "definition": setup.definition,
        "model": setup.model,
        "timeframe": setup.timeframe.value,
        "direction": setup.direction.value,
        "status": OPEN,
        "sequence": None,
        "detected_at": setup.detected_at,
        "entry_time": position.entry_time,
        "entry_price": position.entry_price,
        "initial_contracts": position.initial_contracts,
        "contracts": position.contracts,
        "notional": contract.notional(position.initial_contracts, position.entry_price),
        "initial_stop_loss": ticket.stop_loss,
        "stop_loss": position.stop_loss,
        "take_profit": position.take_profit,
        "initial_risk": position.initial_risk,
        "mark_price": position.mark_price,
        "unrealized_pnl": position.unrealized_pnl,
        "holding_deadline": position.holding_deadline,
        "fees": sum(fill.fee for fill in position.fills),
        "funding": position.funding,
        "exit_time": None,
        "exit_price": None,
        "gross_pnl": None,
        "slippage_cost": None,
        "net_pnl": None,
        "r_gross": None,
        "r_net": None,
        "exit_reason": None,
        "sessions": list(ticket.signal.sessions),
        "trend": regime.trend.value if regime.trend else None,
        "volatility": regime.volatility.value if regime.volatility else None,
        "scores": {score.name: json_safe(score.score) for score in ticket.scores},
        "fills": [_fill_record(fill) for fill in position.fills],
        "notes": [],
    }


# ---- 交易明細 ----
@dataclass(frozen=True, slots=True)
class _Holding:
    """一個部位（已出場或還持有）算交易明細要用的值。"""

    setup_id: str
    symbol: str
    sign: float
    entry_price: float
    fills: tuple[Fill, ...]


def _holdings(simulation: SessionSimulation) -> list[_Holding]:
    closed = [
        _Holding(
            trade.setup_id,
            trade.symbol,
            float(trade.direction.sign),
            trade.entry_price,
            trade.fills,
        )
        for trade in simulation.result.trades
    ]
    held = [
        _Holding(
            position.setup_id,
            position.symbol,
            float(position.direction.sign),
            position.entry_price,
            position.fills,
        )
        for position in simulation.open_positions
    ]
    return [*closed, *held]


def _fill_transaction(holding: _Holding, fill: Fill, contract_size: float) -> Row:
    is_entry = fill.kind == ENTRY
    # 進場只付手續費；出場是這一次平掉的張數的價差，再扣手續費（與撮合器記餘額的方式相同）
    realized = (
        0.0
        if is_entry
        else holding.sign * (fill.price - holding.entry_price) * fill.contracts * contract_size
    )
    return {
        "time": fill.time,
        "kind": _named(fill.kind),
        "setup_id": holding.setup_id,
        "symbol": holding.symbol,
        "contracts": fill.contracts,
        "price": fill.price,
        "reference_price": fill.reference_price,
        "fee": fill.fee,
        "is_taker": fill.is_taker,
        "rate": None,
        "amount": realized - fill.fee,
        "note": fill.note,
    }


def _transaction_rows(
    simulation: SessionSimulation, contracts: Mapping[str, ContractSpec]
) -> list[Row]:
    keyed: list[tuple[tuple[datetime, str, int, int], Row]] = []
    symbols: dict[str, str] = {}
    for holding in _holdings(simulation):
        symbols[holding.setup_id] = holding.symbol
        size = contracts[holding.symbol].contract_size
        for index, fill in enumerate(holding.fills):
            rank = _RANK_CLOSE_OUT if fill.kind in _CLOSE_OUT_KINDS else _RANK_FILL
            keyed.append(
                ((fill.time, holding.setup_id, rank, index), _fill_transaction(holding, fill, size))
            )
    for index, event in enumerate(simulation.funding_events):
        row = {
            "time": event.time,
            "kind": FUNDING,
            "setup_id": event.setup_id,
            "symbol": event.symbol,
            "contracts": None,
            "price": None,
            "reference_price": None,
            "fee": 0.0,
            "is_taker": None,
            "rate": event.rate,
            "amount": -event.payment,
            "note": None,
        }
        keyed.append(((event.time, event.setup_id, _RANK_FUNDING, index), row))
    keyed.sort(key=lambda item: item[0])
    return [{"sequence": number, **row} for number, (_, row) in enumerate(keyed, start=1)]


def build_ledger(
    simulation: SessionSimulation, spec: BacktestSpec, contracts: Mapping[str, ContractSpec]
) -> Ledger:
    """把模擬的結果攤成帳本。`contracts`：商品 → 合約規格（算成交的金額用）。"""
    closed = sorted(simulation.result.trades, key=lambda trade: trade.sequence)
    held = sorted(simulation.open_positions, key=lambda item: (item.entry_time, item.setup_id))
    return Ledger(
        as_of=simulation.as_of,
        signals=tuple(_signal_row(record) for record in simulation.decisions),
        orders=tuple(_order_rows(simulation, spec)),
        positions=(
            *(_closed_row(trade) for trade in closed),
            *(_open_row(position, contracts[position.symbol]) for position in held),
        ),
        transactions=tuple(_transaction_rows(simulation, contracts)),
        equity=tuple(
            {"time": point.time, "balance": point.balance, "equity": point.equity}
            for point in simulation.result.equity
        ),
    )
