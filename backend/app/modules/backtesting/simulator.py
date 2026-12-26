"""事件迴圈：依時間先後把撮合 K 線、資金費率、Setup 與失效事件送進決策引擎與撮合。

同一個時刻 T 的事件固定依這個順序處理：

1. **在 T 收盤的撮合 K 線**（所有商品）：T 之前就存在的進場單與部位，用這一根判斷成交與出場。
2. **在 T 結算的資金費率**：此刻還持有的部位收付。
3. **持倉期限在 T 到期的部位**以這一根的收盤價出場（排在資金費率之後：它們在結算當下還持有）。
4. **帳戶的風險狀態**：用 T 的權益更新；期限已經到了的進場單移除；帳戶層級的限制
   （最大回撤、單日虧損、連續虧損）成立時，還沒成交的進場單全部取消。
5. **在 T 才知道的 Setup 失效**：取消還沒成交的進場單。
6. **在 T 成立的 Setup**：交給決策引擎；核准的進場單從「開盤時間 ≥ T」的 K 線才可能成交。

所以任何決策都只用到 T 以前（含）已經收盤的資料，而一張單不可能在建立它的那一根 K 線成交。
風險限制是在每一個時刻、那一刻的 K 線都處理完之後檢查的：同一根 K 線裡的成交與虧損看不出先後，
所以在觸發限制的那一根裡成交的單不會被收回，但之後不會再有任何成交。
Setup 的偵測不受帳戶狀態影響，可以事先算好再依時間送進來（見 `signals.py`），結果與逐根偵測相同。

權益以撮合 K 線的收盤價計算，每一個有 K 線收盤的時刻記一個點。

`simulate` 是回測：到 `spec.end` 為止，還持有的部位強制平倉。`simulate_session` 給模擬交易用：
同一個事件迴圈、同一個撮合器，但結束時不平倉，並把每一個決策、每一張進場單的結局、
每一次資金費率的收付逐筆留下來。因為任何時刻的結果都只取決於那一刻之前的資料，
把同一段時間從頭再算一次（後面多了新的 K 線），已經發生的部分會完全相同。
"""

from collections import Counter
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from itertools import groupby
from operator import itemgetter
from typing import Any

from app.modules.backtesting.broker import Broker, OpenPosition, OrderTicket
from app.modules.backtesting.config import BacktestSpec, EntryOrderType, ExecutionConfig
from app.modules.backtesting.types import (
    EquityPoint,
    Invalidation,
    OrderOutcome,
    Signal,
    Trade,
)
from app.modules.decision.engine import (
    AccountView,
    CostEstimate,
    Decision,
    DecisionEngine,
    ModelScore,
    SetupReview,
    TradeIdea,
)
from app.modules.features.extractor import FundingRates
from app.modules.labels.candles import Levels, require_ordered
from app.modules.risk_management.contract import ContractSpec
from app.modules.risk_management.engine import Exposure, RiskEngine
from app.modules.risk_management.state import RiskState
from app.modules.setups.types import DetectedSetup
from app.modules.smc.types import Bar

_BAR, _FUNDING, _INVALIDATION, _SIGNAL = range(4)
TICK_EVERY_MOMENTS = 2_000
PERCENT = 100.0

Event = tuple[datetime, int, str, str, Any]
"""（時刻, 種類, 商品, Setup 識別碼, 內容）。前四項決定處理的順序，所以順序是確定的。"""


@dataclass(frozen=True, slots=True)
class SymbolMarket:
    """一個商品回測要用的市場資料。"""

    spec: ContractSpec
    bars: Sequence[Bar]
    """撮合用的 K 線（`execution.timeframe`），依時間排序。"""
    funding: FundingRates = ()
    """（結算時間, 費率），依時間排序。沒有資料的期間不會計入資金費率。"""


@dataclass(frozen=True, slots=True)
class ModelFilter:
    """一個模型對每個 Setup 的分數。沒有分數的 Setup 視為沒有通過（不會因此放行）。"""

    name: str
    threshold: float
    scores: Mapping[str, float | None]
    """Setup 識別碼 → 分數。"""

    def score(self, setup_id: str) -> ModelScore:
        return ModelScore(self.name, self.scores.get(setup_id), self.threshold)

    def approves(self, setup_id: str) -> bool:
        """這個 Setup 有沒有通過模型的門檻——與決策引擎用的是同一個判斷。"""
        return self.score(setup_id).passes


@dataclass(frozen=True, slots=True)
class ReviewGate:
    """預先錄下的 LLM 審查。回測只重播紀錄，不呼叫 LLM；沒有紀錄的 Setup 視為沒有通過。"""

    name: str
    reviews: Mapping[str, SetupReview]
    """Setup 識別碼 → 審查結果。"""

    def review(self, setup_id: str) -> SetupReview:
        found = self.reviews.get(setup_id)
        return found or SetupReview(False, f"{self.name} 沒有這個 Setup 的紀錄，視為沒有通過")

    def approves(self, setup_id: str) -> bool:
        return self.review(setup_id).is_approved


@dataclass(frozen=True, slots=True)
class SimulationResult:
    trades: tuple[Trade, ...]
    """依出場的先後排序。"""
    equity: tuple[EquityPoint, ...]
    signals: int
    """送進決策引擎的 Setup 數量（包含規則引擎判定不成立的）。"""
    decisions: Mapping[str, int]
    """決策的結果 → 次數。鍵是 `buy`、`sell`，或 `wait:<原因>`、`reject:<原因>`。"""
    orders: Mapping[str, int]
    """進場單最後的結果（`OrderOutcome` 的值）→ 張數。"""
    funding_settlements: int
    funding_paid: float
    exits_over_participation: int
    stop_moves: int
    """保本或移動停損把停損往有利方向移動的次數。"""
    stop_moves_retraced: int
    """其中，移動的那一根撮合 K 線也到過新的停損價的次數（停損是收盤才移動的，部位沒有出場）。"""
    halted_at: datetime | None
    """最大回撤觸發、停止開新倉的時間。"""
    depleted_at: datetime | None
    """帳戶權益歸零、回測提前結束的時間。"""
    final_balance: float


@dataclass(frozen=True, slots=True)
class DecisionRecord:
    """決策引擎對一個 Setup 的決定，以及決定當下用的價位與模型分數。"""

    time: datetime
    signal: Signal
    decision: Decision
    entry_price: float
    """預計的進場價（限價單是掛單價，市價單是當下的價格，觸價單是觸發價）。"""
    stop_loss: float
    take_profit: float
    scores: tuple[ModelScore, ...]


@dataclass(frozen=True, slots=True)
class OrderEvent:
    """一張進場單在 `time` 有了結局：成交、取消或過期。"""

    time: datetime
    setup_id: str
    symbol: str
    outcome: OrderOutcome


@dataclass(frozen=True, slots=True)
class FundingEvent:
    """一個部位在 `time` 的資金費率結算。"""

    time: datetime
    setup_id: str
    symbol: str
    rate: float
    payment: float
    """支付的金額；收到的是負數。"""


@dataclass(frozen=True, slots=True)
class SessionSimulation:
    """模擬到 `as_of` 為止的帳戶：已經了結的（`result`）、還沒了結的，以及逐筆的紀錄。"""

    as_of: datetime
    result: SimulationResult
    decisions: tuple[DecisionRecord, ...]
    """每一個送進決策引擎的 Setup，依時間先後。"""
    order_events: tuple[OrderEvent, ...]
    funding_events: tuple[FundingEvent, ...]
    open_positions: tuple[OpenPosition, ...]
    pending_orders: tuple[OrderTicket, ...]
    balance: float
    equity: float
    used_margin: float
    exposures: tuple[Exposure, ...]
    risk_state: RiskState


def _check_market(spec: BacktestSpec, symbol: str, market: SymbolMarket) -> None:
    require_ordered(market.bars, f"{symbol} 的撮合 K 線")
    delta = spec.execution.timeframe.delta
    for bar in market.bars:
        if bar.close_time - bar.open_time != delta:
            raise ValueError(
                f"{symbol} 的撮合 K 線必須是 {spec.execution.timeframe.value}："
                f"開盤於 {bar.open_time.isoformat()} 的那一根不是"
            )


def _events(
    spec: BacktestSpec,
    markets: Mapping[str, SymbolMarket],
    signals: Iterable[Signal],
    invalidations: Iterable[Invalidation],
    *,
    is_session: bool = False,
) -> list[Event]:
    """`is_session`：剛好在 `spec.end` 成立的 Setup 也算（它的進場單留給之後的 K 線成交），
    而在那之後才成立的 Setup 不應該存在——有的話代表偵測用到了還沒發生的資料。"""
    events: list[Event] = []
    for symbol, market in markets.items():
        _check_market(spec, symbol, market)
        events.extend(
            (bar.close_time, _BAR, symbol, "", bar)
            for bar in market.bars
            if bar.open_time >= spec.start and bar.close_time <= spec.end
        )
        if spec.execution.apply_funding:
            events.extend(
                (moment, _FUNDING, symbol, "", rate)
                for moment, rate in market.funding
                if spec.start < moment <= spec.end
            )
    for signal in signals:
        setup = signal.setup
        if setup.symbol not in markets:
            raise ValueError(f"Setup {setup.setup_id} 的商品 {setup.symbol} 沒有市場資料")
        if is_session and setup.detected_at > spec.end:
            raise ValueError(
                f"Setup {setup.setup_id} 在 {setup.detected_at.isoformat()} 才成立，"
                f"是模擬的時刻（{spec.end.isoformat()}）之後才成立的"
            )
        is_last_moment = is_session and setup.detected_at == spec.end
        if spec.start <= setup.detected_at < spec.end or is_last_moment:
            events.append((setup.detected_at, _SIGNAL, setup.symbol, setup.setup_id, signal))
    events.extend(
        (item.at, _INVALIDATION, item.symbol, item.setup_id, item)
        for item in invalidations
        if item.at <= spec.end
    )
    events.sort(key=itemgetter(0, 1, 2, 3))
    return events


def entry_plan(
    setup: DetectedSetup, contract: ContractSpec, execution: ExecutionConfig
) -> tuple[float, float, float]:
    """預計的（進場價, 停損, 停利），都落在價格的格線上。只用 Setup 成立當下已經知道的值。"""
    stop = contract.round_price(setup.stop_loss)
    target = contract.round_price(setup.take_profit)
    if execution.entry_order is EntryOrderType.LIMIT:
        return contract.round_price(setup.entry_price), stop, target
    if execution.entry_order is EntryOrderType.MARKET:
        return setup.reference_price, stop, target
    offset = execution.stop_entry_offset_r * setup.risk
    trigger = setup.reference_price + setup.direction.sign * offset
    return contract.round_price(trigger), stop, target


def _is_marketable(setup: DetectedSetup, entry: float, execution: ExecutionConfig) -> bool:
    """下單當下價格已經在限價的另一邊：這張限價單會以吃單成交。"""
    sign = float(setup.direction.sign)
    is_limit = execution.entry_order is EntryOrderType.LIMIT
    return is_limit and sign * setup.reference_price <= sign * entry


def is_marketable_entry(
    setup: DetectedSetup, contract: ContractSpec, execution: ExecutionConfig
) -> bool:
    """這個 Setup 的限價進場單，送出時是不是就會立刻成交（吃單）。"""
    return _is_marketable(setup, entry_plan(setup, contract, execution)[0], execution)


def _cost_estimate(execution: ExecutionConfig, *, is_marketable: bool) -> CostEstimate:
    """預估的成本，只用來決定部位大小：停損出場一定是吃單。"""
    taker = execution.taker_fee_pct + execution.taker_slip * PERCENT
    if execution.entry_order is not EntryOrderType.LIMIT:
        return CostEstimate(entry_pct=taker, stop_exit_pct=taker)
    fee = execution.taker_fee_pct if is_marketable else execution.maker_fee_pct
    return CostEstimate(entry_pct=fee, stop_exit_pct=taker)


def preview_decision(spec: BacktestSpec, contract: ContractSpec, signal: Signal) -> Decision:
    """用一個全新的帳戶評估一個 Setup：與回測同一個決策引擎、進場計畫與成本估計。

    只看規則與風險，不含模型門檻與 LLM 審查。結果不代表回測當下的帳戶也會通過
    （那時可能已經有持倉、虧損或回撤）。
    """
    setup, equity = signal.setup, spec.account.initial_equity
    entry, stop, target = entry_plan(setup, contract, spec.execution)
    account = AccountView(
        now=setup.detected_at,
        equity=equity,
        available_margin=equity,
        leverage=spec.account.leverage,
        risk_state=RiskState.start(setup.detected_at, equity),
        exposures=(),
    )
    engine = DecisionEngine(spec.decision, spec.account.sizing, RiskEngine(spec.risk))
    is_marketable = _is_marketable(setup, entry, spec.execution)
    return engine.decide(
        TradeIdea(setup, signal.sessions, signal.regime, entry, stop, target),
        account,
        contract,
        costs=_cost_estimate(spec.execution, is_marketable=is_marketable),
    )


class _Run:
    """一次回測的狀態：撮合、風險狀態，以及一路累積的交易、權益與決策。"""

    def __init__(
        self,
        spec: BacktestSpec,
        markets: Mapping[str, SymbolMarket],
        model_filter: ModelFilter | None,
        review_gate: ReviewGate | None = None,
    ) -> None:
        self.spec = spec
        self.markets = markets
        self.model_filter = model_filter
        self.review_gate = review_gate
        self.broker = Broker(
            execution=spec.execution,
            management=spec.management,
            leverage=spec.account.leverage,
            initial_equity=spec.account.initial_equity,
            specs={symbol: market.spec for symbol, market in markets.items()},
        )
        self.risk_engine = RiskEngine(spec.risk)
        self.engine = DecisionEngine(spec.decision, spec.account.sizing, self.risk_engine)
        self.risk_state = RiskState.start(spec.start, spec.account.initial_equity)
        self.trades: list[Trade] = []
        self.equity: list[EquityPoint] = []
        self.decisions: Counter[str] = Counter()
        self.signals = 0
        self.depleted_at: datetime | None = None
        self.decision_log: list[DecisionRecord] = []
        self.order_log: list[OrderEvent] = []
        self.funding_log: list[FundingEvent] = []

    # ---- 事件 ----
    def run(
        self,
        events: Sequence[Event],
        tick: Callable[[], None] | None,
        *,
        closes_at_end: bool = True,
        closes_at: datetime | None = None,
    ) -> None:
        """`closes_at_end`：結束時取消進場單、把部位平倉。帳戶權益歸零時一律這麼做。

        `closes_at`：了結記在哪一刻；沒有給就是最後一個事件的時刻（回測）。模擬交易給的是
        `spec.end`——停止是那一刻的事，即使那一刻沒有任何 K 線收盤；價格仍然是最後一根的收盤價。
        權益歸零時一律記在歸零的那一刻。
        """
        last = self.spec.start
        for count, (moment, group) in enumerate(groupby(events, key=itemgetter(0))):
            if tick is not None and count % TICK_EVERY_MOMENTS == 0:
                tick()
            self._step(moment, group)
            last = moment
            if self.broker.equity() <= 0:
                self.depleted_at = moment
                break
        if not closes_at_end and self.depleted_at is None:
            return
        moment = last if self.depleted_at is not None or closes_at is None else closes_at
        for trade in self.broker.close_all(moment):
            self._record(trade)
        self._collect(moment)
        if self.equity and self.equity[-1].time == moment:
            self.equity.pop()
        self.equity.append(EquityPoint(moment, self.broker.balance, self.broker.equity()))

    def _step(self, moment: datetime, group: Iterable[Event]) -> None:
        has_market_event = False
        later: list[Event] = []
        for event in group:
            _, kind, symbol, _, payload = event
            if kind == _BAR:
                self._record(self.broker.on_bar(symbol, payload))
                has_market_event = True
            elif kind == _FUNDING:
                self.broker.on_funding(symbol, payload)
                has_market_event = True
            else:
                later.append(event)
        for trade in self.broker.close_overdue():
            self._record(trade)
        # 這一刻的 K 線與資金費率都處理完了，才更新風險狀態，接著才做新的決策
        self._observe(moment)
        for _, kind, symbol, setup_id, payload in later:
            if kind == _INVALIDATION:
                self.broker.cancel(symbol, setup_id, OrderOutcome.INVALIDATED)
            else:
                self._decide(moment, payload)
        self._collect(moment)
        if has_market_event:
            self.equity.append(EquityPoint(moment, self.broker.balance, self.broker.equity()))

    def _collect(self, moment: datetime) -> None:
        """把撮合器在這一刻產生的事件記下來：進場單的結局與資金費率的收付。"""
        self.order_log.extend(
            OrderEvent(moment, setup_id, symbol, outcome)
            for setup_id, symbol, outcome in self.broker.take_order_closures()
        )
        self.funding_log.extend(
            FundingEvent(moment, setup_id, symbol, rate, payment)
            for setup_id, symbol, rate, payment in self.broker.take_funding_payments()
        )

    def _observe(self, moment: datetime) -> None:
        """用這一刻的權益更新風險狀態，並把不該再留著的進場單清掉。"""
        limits, equity = self.spec.risk, self.broker.equity()
        self.risk_state = self.risk_state.observe(
            moment,
            equity,
            max_drawdown_pct=limits.max_drawdown_pct,
            max_daily_loss_pct=limits.max_daily_loss_pct,
        )
        self.broker.expire_orders(moment)
        block = self.risk_engine.account_block(now=moment, equity=equity, state=self.risk_state)
        if block is not None:
            # 帳戶已經不可以再開新倉：掛著的進場單也不可以在之後成交
            self.broker.cancel_all(OrderOutcome.RISK_LIMIT)

    def _record(self, trade: Trade | None) -> None:
        if trade is None:
            return
        self.trades.append(trade)
        self.risk_state = self.risk_state.record_trade(trade.exit_time, trade.net_pnl)

    # ---- 決策 ----
    def _decide(self, moment: datetime, signal: Signal) -> None:
        setup, execution = signal.setup, self.spec.execution
        contract = self.markets[setup.symbol].spec
        entry, stop, target = entry_plan(setup, contract, execution)
        sign = float(setup.direction.sign)
        is_limit = execution.entry_order is EntryOrderType.LIMIT
        is_marketable = _is_marketable(setup, entry, execution)
        equity = self.broker.equity()
        account = AccountView(
            now=moment,
            equity=equity,
            available_margin=equity - self.broker.used_margin(),
            leverage=self.spec.account.leverage,
            risk_state=self.risk_state,
            exposures=self.broker.exposures(),
        )
        scores = () if self.model_filter is None else (self.model_filter.score(setup.setup_id),)
        decision = self.engine.decide(
            TradeIdea(setup, signal.sessions, signal.regime, entry, stop, target),
            account,
            contract,
            scores=scores,
            costs=_cost_estimate(execution, is_marketable=is_marketable),
            review=None if self.review_gate is None else self.review_gate.review(setup.setup_id),
        )
        self.signals += 1
        self.decisions[_decision_key(decision)] += 1
        self.decision_log.append(
            DecisionRecord(moment, signal, decision, entry, stop, target, scores)
        )
        if not decision.is_order or decision.size is None:
            return
        levels = Levels(
            sign, sign * entry, sign * stop, sign * target, execution.fill_rule == "touch"
        )
        self.broker.submit(
            OrderTicket(
                signal=signal,
                order_type=execution.entry_order,
                price=entry,
                stop_loss=stop,
                take_profit=target,
                contracts=decision.size.contracts,
                risk_amount=decision.size.risk_amount,
                created_at=moment,
                # 與標籤相同：跨過期限的那一根不算——它裡面的成交可能發生在期限之後
                deadline=setup.timeframe.floor(setup.expires_at),
                cancels_on_target=is_limit and levels.target_is_ahead_of(setup.reference_price),
                is_marketable=is_marketable,
                scores=scores,
            )
        )


def _decision_key(decision: Decision) -> str:
    if decision.reason is None:
        return decision.action.value
    return f"{decision.action.value}:{decision.reason}"


def simulate(
    spec: BacktestSpec,
    markets: Mapping[str, SymbolMarket],
    signals: Sequence[Signal],
    invalidations: Sequence[Invalidation] = (),
    *,
    model_filter: ModelFilter | None = None,
    review_gate: ReviewGate | None = None,
    tick: Callable[[], None] | None = None,
) -> SimulationResult:
    """執行一次回測。

    `markets`：每個商品的合約規格、撮合 K 線與資金費率。只會使用開盤時間不早於 `spec.start`、
    收盤時間不晚於 `spec.end` 的 K 線。
    `signals` / `invalidations`：規則引擎的輸出（見 `signals.py`），在各自的時刻才會被處理。
    `model_filter`：有給的話，每個 Setup 還要通過這個模型的門檻；沒有給就是純規則的策略。
    `review_gate`：有給的話，每個 Setup 還要有「審查通過」的紀錄。
    `tick`：每處理一批時刻呼叫一次；丟出例外可以中止回測。
    """
    run = _Run(spec, markets, model_filter, review_gate)
    run.run(_events(spec, markets, signals, invalidations), tick)
    return _result(run)


def _result(run: _Run) -> SimulationResult:
    broker = run.broker
    return SimulationResult(
        trades=tuple(run.trades),
        equity=tuple(run.equity),
        signals=run.signals,
        decisions=dict(sorted(run.decisions.items())),
        orders=dict(sorted(broker.outcomes.items())),
        funding_settlements=broker.funding_settlements,
        funding_paid=broker.funding_paid,
        exits_over_participation=broker.exits_over_participation,
        stop_moves=broker.stop_moves,
        stop_moves_retraced=broker.stop_moves_retraced,
        halted_at=run.risk_state.halted_at,
        depleted_at=run.depleted_at,
        final_balance=broker.balance,
    )


def simulate_session(
    spec: BacktestSpec,
    markets: Mapping[str, SymbolMarket],
    signals: Sequence[Signal],
    invalidations: Sequence[Invalidation] = (),
    *,
    model_filter: ModelFilter | None = None,
    tick: Callable[[], None] | None = None,
    is_final: bool = False,
) -> SessionSimulation:
    """模擬到 `spec.end` 為止，不強制平倉：模擬交易每次用它從頭重算到最新的時刻。

    與 `simulate` 的差別：

    - 結束時還持有的部位與還沒成交的進場單保留下來，放在 `open_positions` / `pending_orders`。
      `is_final`（模擬交易停止）或帳戶權益歸零時，才像回測一樣取消進場單、把部位平倉。
    - 剛好在 `spec.end` 成立的 Setup 也會做決策；在那之後才成立的 Setup 會被拒絕（`ValueError`）。
    - 每一個決策、每一張進場單的結局、每一次資金費率的收付都逐筆回傳。

    撮合、成本、決策與風險限制完全相同；`is_final` 時的交易與權益和同一段範圍的回測一樣。
    唯一的例外是了結的時刻：`is_final` 的平倉與取消記在 `spec.end`，回測記在最後一根 K 線收盤的
    時刻——兩者只有在 `spec.end` 那一刻沒有任何 K 線收盤（資料有缺漏）時才不同。
    """
    run = _Run(spec, markets, model_filter)
    events = _events(spec, markets, signals, invalidations, is_session=True)
    run.run(events, tick, closes_at_end=is_final, closes_at=spec.end)
    broker = run.broker
    return SessionSimulation(
        as_of=spec.end,
        result=_result(run),
        decisions=tuple(run.decision_log),
        order_events=tuple(run.order_log),
        funding_events=tuple(run.funding_log),
        open_positions=broker.open_positions(),
        pending_orders=broker.pending_orders(),
        balance=broker.balance,
        equity=broker.equity(),
        used_margin=broker.used_margin(),
        exposures=broker.exposures(),
        risk_state=run.risk_state,
    )
