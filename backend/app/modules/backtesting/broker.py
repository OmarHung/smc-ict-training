"""撮合：把核准的進場單與持有中的部位，對著一根一根的撮合 K 線算出成交、成本與損益。

K 線看不到一根之內的先後，所以先後不確定的地方一律往對交易不利的方向判定——
與資料集標籤（`labels/triple_barrier.py`）是同一套規則，直接共用它的價位判斷（`Levels`）：

- **只用已經收盤的 K 線**。進場單在建立它的那一刻之後才開盤的 K 線才可能成交；
  只有在期限之前收盤的 K 線算數。
- **限價進場**：依 `fill_rule` 判斷（預設要越過才算），一律以掛單價成交，跳空也不給更好的價格。
  還沒成交價格就先到停利 → 取消（只在下單當下停利還在價格前方時適用）。
- **市價進場**：下一根 K 線的開盤價，加上滑價與一半的點差。
- **觸價進場**：價格碰到觸發價才成交，成交在觸發價與開盤價之中較差的那一個，再加滑價與點差。
- **市價與觸價進場的張數**是用下單當下的價格算的；成交價離停損更遠時張數會跟著減少，
  讓停損的虧損不超過原本的預算（只減不增；減到不足最小下單數量就不成交）。
- **停損**是觸價單：碰到就出場，以停損價成交；開盤就跳空越過時以開盤價成交（更差）。
  停損都是吃單：再扣滑價與一半的點差。
- **停利**是限價單：以停利價成交，不給更好的價格，沒有滑價。
- **同一根 K 線同時碰到停損與停利 → 停損**。
- **限價進場成交的那一根**：碰到停利但收盤沒有到停利 → 不算（不能確定是成交之後才到的）。
- **手續費**每一次成交只收一次，依成交金額計算：掛單成交用 maker 費率，吃單用 taker 費率。
- **停損的移動**（保本、移動停損）用到這一根為止的價格計算，從下一根 K 線才生效。
  這是「每一根撮合 K 線收盤時更新一次停損」的做法，不是交易所的即時移動停損：那一根裡價格
  又回到新的停損價時部位不會出場。這種情況會計數（`stop_moves_retraced`），讓報告可以提醒。
- **持倉期限**到了的部位以那一根的收盤價出場；出場排在同一時刻的資金費率結算之後
  （出場的單是看到收盤才送的，結算當下還持有部位）。

內部的價格全部乘上方向（多單 +1、空單 −1）：數值越大對這筆交易越有利，兩個方向共用一份邏輯。
"""

from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import datetime

from app.core.trading import TradeDirection
from app.modules.backtesting.config import EntryOrderType, ExecutionConfig, ManagementConfig
from app.modules.backtesting.types import (
    ENTRY,
    ExitReason,
    Fill,
    OrderOutcome,
    Signal,
    Trade,
)
from app.modules.decision.engine import ModelScore
from app.modules.labels.candles import Candle, Levels
from app.modules.labels.triple_barrier import NOTE_ENTRY_GAP, NOTE_STOP_GAP, NOTE_TARGET_GAP
from app.modules.risk_management.contract import ContractSpec
from app.modules.risk_management.engine import Exposure
from app.modules.risk_management.sizing import cap_to_risk
from app.modules.setups.types import DetectedSetup
from app.modules.smc.types import Bar

NOTE_SAME_BAR = "同一根撮合 K 線同時碰到停損與停利，視為停損"
NOTE_ENTRY_BAR_TARGET = "成交的那一根 K 線碰到停利但收盤沒有到，無法確定是成交之後才到的，不算停利"
NOTE_RESIZED = "成交價比下單時的價格更遠離停損，張數已經減少，讓停損的虧損不超過原本的風險預算"
PERCENT = 100.0


@dataclass(frozen=True, slots=True)
class OrderTicket:
    """決策引擎核准、還沒成交的進場單（連同成交之後要掛的停損與停利）。價格都是實際價格。"""

    signal: Signal
    order_type: EntryOrderType
    price: float
    """限價單的掛單價、觸價單的觸發價；市價單是下單當下的價格（只用來估算保證金）。"""
    stop_loss: float
    take_profit: float
    contracts: float
    risk_amount: float
    created_at: datetime
    deadline: datetime
    """只有在這個時刻之前（含）收盤的 K 線可以成交。"""
    cancels_on_target: bool = False
    """限價單：還沒成交價格就先到停利時取消。"""
    is_marketable: bool = False
    """限價單：下單當下價格已經在掛單價的另一邊，會以吃單成交（收 taker 手續費）。"""
    scores: tuple[ModelScore, ...] = ()

    @property
    def setup(self) -> DetectedSetup:
        return self.signal.setup

    @property
    def symbol(self) -> str:
        return self.signal.setup.symbol

    @property
    def direction(self) -> TradeDirection:
        return self.signal.setup.direction


@dataclass(frozen=True, slots=True)
class _Target:
    price: float
    contracts: float


@dataclass(frozen=True, slots=True)
class _Position:
    """持有中的部位。價格都是乘上方向之後的（見模組說明）。"""

    ticket: OrderTicket
    sign: float
    contracts: float
    """還沒出場的張數。"""
    initial_contracts: float
    entry: float
    """實際的進場成交價。"""
    entry_time: datetime
    risk: float
    """1R 的價格距離：進場成交價到最初的停損。"""
    stop: float
    stop_reason: ExitReason
    target: float
    targets: tuple[_Target, ...]
    """還沒到的分批停利，由近到遠。"""
    best: float
    """成交之後看過最有利的價格。"""
    holding_deadline: datetime
    fills: tuple[Fill, ...]
    funding: float = 0.0
    notes: tuple[str, ...] = ()

    @property
    def symbol(self) -> str:
        return self.ticket.symbol


@dataclass(frozen=True, slots=True)
class OpenPosition:
    """還沒出場的部位在某一刻的樣子。價格是實際的價格（沒有乘上方向）。"""

    ticket: OrderTicket
    contracts: float
    """還沒出場的張數。"""
    initial_contracts: float
    entry_price: float
    entry_time: datetime
    stop_loss: float
    """目前的停損（保本或移動停損可能已經移動過它）。"""
    stop_reason: ExitReason
    """目前的停損被碰到時的出場原因。"""
    take_profit: float
    mark_price: float
    """這個商品最後一根撮合 K 線的收盤價。"""
    unrealized_pnl: float
    """以 `mark_price` 計算、還沒出場的張數的損益；不含之後出場的手續費與滑價。"""
    initial_risk: float
    """1R 的金額：進場成交價到最初停損的距離 × 進場的張數。"""
    funding: float
    """到目前為止資金費率的淨支出（收到的是負數）。"""
    fills: tuple[Fill, ...]
    holding_deadline: datetime

    @property
    def setup_id(self) -> str:
        return self.ticket.setup.setup_id

    @property
    def symbol(self) -> str:
        return self.ticket.symbol

    @property
    def direction(self) -> TradeDirection:
        return self.ticket.direction


OrderClosure = tuple[str, str, OrderOutcome]
"""（Setup 識別碼, 商品, 進場單的結局）。"""
FundingPayment = tuple[str, str, float, float]
"""（Setup 識別碼, 商品, 費率, 支付的金額——收到的是負數）。"""


@dataclass(frozen=True, slots=True)
class _FillSize:
    """一張進場單實際成交的張數，以及它為什麼比核准的少。"""

    contracts: float
    is_partial: bool
    """受那一根 K 線的成交量限制，只成交一部分。"""
    is_cut: bool
    """成交價比預計的更遠離停損，張數依風險預算減少。"""


def _reached(levels: Levels, price: float, target: float) -> bool:
    """`price` 算不算到了 `target`（限價單：依 `fill_rule` 碰到就算，或要越過才算）。"""
    return price >= target if levels.fills_on_touch else price > target


class Broker:
    """一次回測的帳戶與委託簿。同一個商品同時只有一個部位或一張進場單（單向持倉）。"""

    def __init__(
        self,
        *,
        execution: ExecutionConfig,
        management: ManagementConfig,
        leverage: float,
        initial_equity: float,
        specs: Mapping[str, ContractSpec],
    ) -> None:
        self.balance = initial_equity
        """已實現的餘額：起始資金加上每一次出場的損益，扣掉手續費與資金費率。"""
        self.outcomes: Counter[str] = Counter()
        """每一張進場單最後的結果（`OrderOutcome` 的值 → 張數）。"""
        self.funding_settlements = 0
        self.funding_paid = 0.0
        self.exits_over_participation = 0
        """出場的張數超過那一根 K 線成交量上限的次數（出場一律假設全部成交，這裡只計數）。"""
        self.stop_moves = 0
        """停損被保本或移動停損往有利方向移動的次數。"""
        self.stop_moves_retraced = 0
        """其中，移動的那一根 K 線也到過新的停損價（即時的移動停損會在那一根裡出場）的次數。"""
        self._execution = execution
        self._management = management
        self._leverage = leverage
        self._specs = specs
        self._orders: dict[str, OrderTicket] = {}
        self._positions: dict[str, _Position] = {}
        self._marks: dict[str, float] = {}
        self._overdue: dict[str, Bar] = {}
        """持倉期限剛到、等這一刻的資金費率結算完才出場的部位（商品 → 到期的那一根 K 線）。"""
        self._closed = 0
        self._order_closures: list[OrderClosure] = []
        self._funding_payments: list[FundingPayment] = []

    # ---- 帳戶 ----
    def equity(self) -> float:
        """餘額加上持倉的未實現損益（以各商品最後一根撮合 K 線的收盤價計算）。"""
        unrealised = sum(
            (position.sign * self._marks[symbol] - position.entry)
            * position.contracts
            * self._specs[symbol].contract_size
            for symbol, position in self._positions.items()
        )
        return self.balance + unrealised

    def used_margin(self) -> float:
        """持倉與還沒成交的進場單占用的保證金。"""
        held = sum(
            self._margin(symbol, position.contracts, abs(position.entry))
            for symbol, position in self._positions.items()
        )
        return held + sum(self._ticket_margin(ticket) for ticket in self._orders.values())

    def exposures(self) -> tuple[Exposure, ...]:
        """帳戶目前承擔的風險：每一個部位與每一張還沒成交的進場單。"""
        items: list[Exposure] = []
        for symbol, position in self._positions.items():
            spec = self._specs[symbol]
            # 停損已經移到進場價的有利一側時，這個部位不再有虧損的風險
            at_risk = max(0.0, position.entry - position.stop)
            items.append(
                Exposure(
                    symbol=symbol,
                    direction=position.ticket.direction,
                    notional=spec.notional(position.contracts, abs(position.entry)),
                    risk_amount=at_risk * position.contracts * spec.contract_size,
                )
            )
        for symbol, ticket in self._orders.items():
            notional = self._specs[symbol].notional(ticket.contracts, ticket.price)
            items.append(
                Exposure(symbol, ticket.direction, notional, ticket.risk_amount, is_pending=True)
            )
        return tuple(items)

    def open_positions(self) -> tuple[OpenPosition, ...]:
        """持有中的部位（依商品排序），以各商品最後一根撮合 K 線的收盤價計算未實現損益。"""
        return tuple(self._view(self._positions[symbol]) for symbol in sorted(self._positions))

    def pending_orders(self) -> tuple[OrderTicket, ...]:
        """還沒成交的進場單（依商品排序）。"""
        return tuple(self._orders[symbol] for symbol in sorted(self._orders))

    def take_order_closures(self) -> list[OrderClosure]:
        """上一次呼叫之後有了結局的進場單（成交、取消、過期…），依發生的先後。"""
        taken, self._order_closures = self._order_closures, []
        return taken

    def take_funding_payments(self) -> list[FundingPayment]:
        """上一次呼叫之後的資金費率收付，依發生的先後。"""
        taken, self._funding_payments = self._funding_payments, []
        return taken

    def _view(self, position: _Position) -> OpenPosition:
        symbol, size = position.symbol, self._specs[position.symbol].contract_size
        mark = self._marks[symbol]
        return OpenPosition(
            ticket=position.ticket,
            contracts=position.contracts,
            initial_contracts=position.initial_contracts,
            entry_price=abs(position.entry),
            entry_time=position.entry_time,
            stop_loss=abs(position.stop),
            stop_reason=position.stop_reason,
            take_profit=abs(position.target),
            mark_price=mark,
            unrealized_pnl=(position.sign * mark - position.entry) * position.contracts * size,
            initial_risk=position.risk * position.initial_contracts * size,
            funding=position.funding,
            fills=position.fills,
            holding_deadline=position.holding_deadline,
        )

    def _margin(self, symbol: str, contracts: float, price: float) -> float:
        return self._specs[symbol].notional(contracts, price) / self._leverage

    def _ticket_margin(self, ticket: OrderTicket) -> float:
        return self._margin(ticket.symbol, ticket.contracts, ticket.price)

    # ---- 委託 ----
    def submit(self, ticket: OrderTicket) -> None:
        if ticket.symbol in self._orders or ticket.symbol in self._positions:
            raise ValueError(f"{ticket.symbol} 已經有部位或進場單，不能再下單")
        self._orders[ticket.symbol] = ticket

    def cancel(self, symbol: str, setup_id: str, outcome: OrderOutcome) -> bool:
        """取消 `setup_id` 還沒成交的進場單；已經成交或不存在時不做任何事。"""
        ticket = self._orders.get(symbol)
        if ticket is None or ticket.setup.setup_id != setup_id:
            return False
        self._drop(symbol, outcome)
        return True

    def cancel_all(self, outcome: OrderOutcome) -> None:
        """取消所有還沒成交的進場單。"""
        for symbol in sorted(self._orders):
            self._drop(symbol, outcome)

    def expire_orders(self, moment: datetime) -> None:
        """期限已經到了的進場單不可能再成交（只有在期限之前收盤的 K 線算數）：立刻移除，
        不讓它繼續占用商品、持倉數與保證金。要在 `moment` 收盤的 K 線都處理完之後呼叫。"""
        for symbol in sorted(self._orders):
            if self._orders[symbol].deadline <= moment:
                self._drop(symbol, OrderOutcome.EXPIRED)

    def _drop(self, symbol: str, outcome: OrderOutcome) -> None:
        self._close_order(self._orders[symbol], outcome)

    def _close_order(self, ticket: OrderTicket, outcome: OrderOutcome) -> None:
        """進場單離開委託簿：成交、取消或過期。每一張單只會有一個結局。"""
        del self._orders[ticket.symbol]
        self.outcomes[outcome.value] += 1
        self._order_closures.append((ticket.setup.setup_id, ticket.symbol, outcome))

    # ---- 一根撮合 K 線 ----
    def on_bar(self, symbol: str, bar: Bar) -> Trade | None:
        """`symbol` 的一根撮合 K 線收盤了。回傳在這一根裡完全出場的交易。"""
        trade: Trade | None = None
        position = self._positions.get(symbol)
        ticket = self._orders.get(symbol)
        if position is not None:
            trade = self._advance(position, bar, on_limit_entry_bar=False)
        elif ticket is not None and bar.open_time >= ticket.created_at:
            trade = self._try_enter(ticket, bar)
        self._marks[symbol] = bar.close
        return trade

    def on_funding(self, symbol: str, rate: float) -> None:
        """資金費率結算：此刻還持有的部位依名目價值收付（費率為正時多單付給空單）。"""
        position = self._positions.get(symbol)
        if position is None:
            return
        notional = self._specs[symbol].notional(position.contracts, self._marks[symbol])
        payment = position.sign * notional * rate
        self.balance -= payment
        self.funding_settlements += 1
        self.funding_paid += payment
        self._funding_payments.append((position.ticket.setup.setup_id, symbol, rate, payment))
        self._positions[symbol] = replace(position, funding=position.funding + payment)

    def close_overdue(self) -> list[Trade]:
        """持倉期限到了的部位以到期那一根的收盤價出場。要在同一時刻的資金費率結算之後呼叫。"""
        trades: list[Trade] = []
        for symbol in sorted(self._overdue):
            bar = self._overdue.pop(symbol)
            position = self._positions[symbol]
            closed = self._exit(
                position,
                bar.close_time,
                position.contracts,
                position.sign * bar.close,
                ExitReason.TIME_LIMIT,
                is_taker=True,
                bar=bar,
            )
            trades.append(self._finish(closed))
        return trades

    def close_all(self, moment: datetime) -> list[Trade]:
        """回測結束：取消還沒成交的進場單，持有中的部位以最後的收盤價強制平倉。"""
        self.cancel_all(OrderOutcome.END_OF_BACKTEST)
        trades: list[Trade] = self.close_overdue()
        for symbol in sorted(self._positions):
            position = self._positions[symbol]
            reference = position.sign * self._marks[symbol]
            closed = self._exit(
                position,
                moment,
                position.contracts,
                reference,
                ExitReason.END_OF_BACKTEST,
                is_taker=True,
            )
            trades.append(self._finish(closed))
        return trades

    # ---- 進場 ----
    def _levels(self, ticket: OrderTicket) -> Levels:
        sign = float(ticket.direction.sign)
        return Levels(
            sign=sign,
            entry=sign * ticket.price,
            stop=sign * ticket.stop_loss,
            target=sign * ticket.take_profit,
            fills_on_touch=self._execution.fill_rule == "touch",
        )

    def _try_enter(self, ticket: OrderTicket, bar: Bar) -> Trade | None:
        symbol = ticket.symbol
        if bar.close_time > ticket.deadline:
            self._drop(symbol, OrderOutcome.EXPIRED)
            return None
        levels = self._levels(ticket)
        candle = levels.view(bar)
        reference = self._entry_reference(ticket, levels, candle)
        if isinstance(reference, OrderOutcome):
            self._drop(symbol, reference)
            return None
        if reference is None:
            return None
        wanted = self._within_risk(ticket, levels, reference)
        if wanted is None:
            self._drop(symbol, OrderOutcome.PRICE_MOVED)
            return None
        contracts = self._fillable(symbol, wanted, bar)
        if contracts is None:
            return None
        is_limit = ticket.order_type is EntryOrderType.LIMIT
        price = reference if is_limit else reference + abs(reference) * self._execution.taker_slip
        others = self.used_margin() - self._ticket_margin(ticket)
        if self.equity() - others < self._margin(symbol, contracts, abs(price)):
            self._drop(symbol, OrderOutcome.INSUFFICIENT_MARGIN)
            return None
        size = _FillSize(contracts, is_partial=contracts < wanted, is_cut=wanted < ticket.contracts)
        position = self._open(ticket, bar, candle, size, reference, price)
        return self._advance(position, bar, on_limit_entry_bar=is_limit)

    @staticmethod
    def _entry_reference(
        ticket: OrderTicket, levels: Levels, candle: Candle
    ) -> float | OrderOutcome | None:
        """這一根能不能成交：成交的價格（不含滑價）、取消的原因，或 None（繼續等）。"""
        if ticket.order_type is EntryOrderType.LIMIT:
            if levels.fills(candle):
                return levels.entry
            if ticket.cancels_on_target and levels.reaches_target(candle):
                return OrderOutcome.TARGET_BEFORE_ENTRY
            return None
        if ticket.order_type is EntryOrderType.MARKET:
            reference = candle.open
        elif candle.best >= levels.entry:
            # 開盤就跳空越過觸發價時，成交在開盤價（更差）
            reference = max(levels.entry, candle.open)
        else:
            return OrderOutcome.STOP_BEFORE_ENTRY if levels.stops(candle) else None
        if not levels.stop < reference < levels.target:
            return OrderOutcome.PRICE_MOVED
        return reference

    def _within_risk(self, ticket: OrderTicket, levels: Levels, reference: float) -> float | None:
        """以 `reference` 成交時可以下幾張；None 代表連最小下單數量都不夠，這一筆放棄。

        限價單一律以掛單價成交，張數不變。市價與觸價單的成交價可能比下單時預計的更遠離停損，
        張數由風險模組依實際的距離減少（`cap_to_risk`）。
        """
        if ticket.order_type is EntryOrderType.LIMIT:
            return ticket.contracts
        spec = self._specs[ticket.symbol]
        contracts = cap_to_risk(
            spec,
            ticket.contracts,
            planned_distance=levels.entry - levels.stop,
            actual_distance=reference - levels.stop,
        )
        return contracts if contracts >= spec.min_order_size else None

    def _fillable(self, symbol: str, wanted: float, bar: Bar) -> float | None:
        """這一根最多可以成交幾張；None 代表這一根的成交量連最小下單數量都不夠，繼續等。"""
        share = self._execution.max_participation_pct
        if share is None:
            return wanted
        spec = self._specs[symbol]
        cap = spec.round_quantity_down(bar.volume * share / PERCENT / spec.contract_size)
        if cap >= wanted:
            return wanted
        return cap if cap >= spec.min_order_size else None

    def _open(
        self,
        ticket: OrderTicket,
        bar: Bar,
        candle: Candle,
        size: _FillSize,
        reference: float,
        price: float,
    ) -> _Position:
        symbol, levels = ticket.symbol, self._levels(ticket)
        sign, contracts = levels.sign, size.contracts
        is_limit = ticket.order_type is EntryOrderType.LIMIT
        is_taker = not is_limit or ticket.is_marketable
        note = NOTE_ENTRY_GAP if is_limit and candle.open < levels.entry else None
        if size.is_cut:
            note = NOTE_RESIZED
        fee = self._fee(symbol, contracts, abs(price), is_taker=is_taker)
        self.balance -= fee
        self._close_order(
            ticket, OrderOutcome.PARTIALLY_FILLED if size.is_partial else OrderOutcome.FILLED
        )
        timeframe = ticket.setup.timeframe
        risk = price - levels.stop
        position = _Position(
            ticket=ticket,
            sign=sign,
            contracts=contracts,
            initial_contracts=contracts,
            entry=price,
            entry_time=bar.close_time,
            risk=risk,
            stop=levels.stop,
            stop_reason=ExitReason.STOP_LOSS,
            target=levels.target,
            targets=self._partial_targets(symbol, sign, price, risk, levels.target, contracts),
            best=price,
            # 與標籤相同：成交那一根（Setup 的時間框架）之後最多再持有 max_holding_bars 根
            holding_deadline=timeframe.floor(bar.open_time)
            + timeframe.delta * (1 + self._execution.max_holding_bars),
            fills=(
                Fill(
                    bar.close_time,
                    ENTRY,
                    contracts,
                    abs(price),
                    abs(reference),
                    fee,
                    is_taker,
                    note,
                ),
            ),
        )
        self._positions[symbol] = position
        return position

    def _partial_targets(
        self, symbol: str, sign: float, entry: float, risk: float, final: float, contracts: float
    ) -> tuple[_Target, ...]:
        spec = self._specs[symbol]
        targets: list[_Target] = []
        for rule in self._management.partial_targets:
            level = sign * spec.round_price(sign * (entry + rule.r_multiple * risk))
            if level >= final:
                break  # 不在最終停利之前的分批目標沒有意義：到那裡時整個部位已經出場
            size = spec.round_quantity_down(contracts * rule.fraction)
            if size >= spec.min_order_size:
                targets.append(_Target(level, size))
        return tuple(targets)

    # ---- 持有中 ----
    def _advance(self, position: _Position, bar: Bar, *, on_limit_entry_bar: bool) -> Trade | None:
        """部位走過一根撮合 K 線。`on_limit_entry_bar`：這一根就是限價單成交的那一根。"""
        levels = Levels(
            sign=position.sign,
            entry=position.entry,
            stop=position.stop,
            target=position.target,
            fills_on_touch=self._execution.fill_rule == "touch",
        )
        candle = levels.view(bar)
        if levels.stops(candle):
            return self._finish(self._stop_out(position, bar, candle, levels))
        # 限價單成交的那一根：最有利的價格可能發生在成交之前，只有收盤價確定是成交之後的
        seen = candle.close if on_limit_entry_bar else candle.best
        position = self._take_targets(position, bar, candle, levels, seen)
        if position.contracts <= 0:
            return self._finish(position)
        if on_limit_entry_bar and levels.reaches_target(candle):
            # 最高（低）價到了停利、收盤沒有到：不算停利，但要留下紀錄
            position = replace(position, notes=(*position.notes, NOTE_ENTRY_BAR_TARGET))
        if bar.close_time >= position.holding_deadline:
            # 先留在帳上：這一刻結算的資金費率還是要付，之後才出場（`close_overdue`）
            self._positions[position.symbol] = position
            self._overdue[position.symbol] = bar
            return None
        # 成交的那一根只用收盤價移動停損：收盤是最後的價格，沒有「之後又回落」的問題
        worst = None if on_limit_entry_bar else candle.worst
        self._positions[position.symbol] = self._trail(position, seen, worst)
        return None

    def _stop_out(self, position: _Position, bar: Bar, candle: Candle, levels: Levels) -> _Position:
        is_gap = candle.open < levels.stop
        nearest = position.targets[0].price if position.targets else position.target
        notes = [NOTE_STOP_GAP] if is_gap else []
        if _reached(levels, candle.best, nearest):
            notes.append(NOTE_SAME_BAR)
        return self._exit(
            position,
            bar.close_time,
            position.contracts,
            candle.open if is_gap else levels.stop,
            position.stop_reason,
            is_taker=True,
            note="；".join(notes) or None,
            bar=bar,
        )

    def _take_targets(
        self, position: _Position, bar: Bar, candle: Candle, levels: Levels, seen: float
    ) -> _Position:
        """到了的分批停利各自出場；到了最終停利就全部出場。停利以停利價成交，不給更好的價格。"""
        is_held_at_open = position.entry_time < bar.close_time
        pending: list[_Target] = []
        for target in position.targets:
            if not _reached(levels, seen, target.price):
                pending.append(target)
                continue
            note = NOTE_TARGET_GAP if is_held_at_open and candle.open > target.price else None
            position = self._exit(
                position,
                bar.close_time,
                min(target.contracts, position.contracts),
                target.price,
                ExitReason.PARTIAL_TARGET,
                is_taker=False,
                note=note,
                bar=bar,
            )
        position = replace(position, targets=tuple(pending))
        if position.contracts <= 0 or not _reached(levels, seen, position.target):
            return position
        note = NOTE_TARGET_GAP if is_held_at_open and candle.open > position.target else None
        return self._exit(
            position,
            bar.close_time,
            position.contracts,
            position.target,
            ExitReason.TAKE_PROFIT,
            is_taker=False,
            note=note,
            bar=bar,
        )

    def _trail(self, position: _Position, seen: float, worst: float | None) -> _Position:
        """依到這一根為止最有利的價格移動停損。停損只會往有利的方向移動，下一根才生效。

        `worst`：這一根最不利的價格；None 代表不需要檢查這一根有沒有回到新的停損價。
        """
        best = max(position.best, seen)
        stop, reason = position.stop, position.stop_reason
        rule = self._management.break_even
        if rule is not None and best >= position.entry + rule.trigger_r * position.risk:
            level = position.entry + rule.offset_r * position.risk
            if level > stop:
                stop, reason = level, ExitReason.BREAK_EVEN_STOP
        trail = self._management.trailing_stop
        if trail is not None and best >= position.entry + trail.activation_r * position.risk:
            level = best - trail.distance_r * position.risk
            if level > stop:
                stop, reason = level, ExitReason.TRAILING_STOP
        if stop > position.stop:
            spec = self._specs[position.symbol]
            rounded = position.sign * spec.round_price(position.sign * stop)
            if rounded > position.stop:
                self.stop_moves += 1
                if worst is not None and worst <= rounded:
                    self.stop_moves_retraced += 1
                return replace(position, best=best, stop=rounded, stop_reason=reason)
        return replace(position, best=best)

    # ---- 成交與結算 ----
    def _fee(self, symbol: str, contracts: float, price: float, *, is_taker: bool) -> float:
        rate = self._execution.taker_fee_pct if is_taker else self._execution.maker_fee_pct
        return self._specs[symbol].notional(contracts, price) * rate / PERCENT

    def _exit(
        self,
        position: _Position,
        moment: datetime,
        contracts: float,
        reference: float,
        reason: ExitReason,
        *,
        is_taker: bool,
        note: str | None = None,
        bar: Bar | None = None,
    ) -> _Position:
        """出場 `contracts` 張。`reference` 是乘上方向之後、沒有滑價的價格。"""
        symbol, spec = position.symbol, self._specs[position.symbol]
        slip = abs(reference) * self._execution.taker_slip if is_taker else 0.0
        price = reference - slip
        fee = self._fee(symbol, contracts, abs(price), is_taker=is_taker)
        self.balance += (price - position.entry) * contracts * spec.contract_size - fee
        if bar is not None:
            self._count_participation(spec, bar, contracts)
        fill = Fill(
            moment, reason.value, contracts, abs(price), abs(reference), fee, is_taker, note
        )
        return replace(
            position,
            contracts=spec.round_quantity_down(position.contracts - contracts),
            fills=(*position.fills, fill),
        )

    def _count_participation(self, spec: ContractSpec, bar: Bar, contracts: float) -> None:
        share = self._execution.max_participation_pct
        if share is not None and contracts > bar.volume * share / PERCENT / spec.contract_size:
            self.exits_over_participation += 1

    def _finish(self, position: _Position) -> Trade:
        """部位已經全部出場：從帳戶移除，整理成一筆交易。"""
        self._positions.pop(position.symbol, None)
        self._closed += 1
        return _trade(position, self._specs[position.symbol], self._closed)


def _average_price(fills: Sequence[Fill]) -> float:
    """依數量加權的平均成交價；只有一筆時就是那一筆的價格（不經過浮點運算）。"""
    if len(fills) == 1:
        return fills[0].price
    contracts = sum(fill.contracts for fill in fills)
    return sum(fill.price * fill.contracts for fill in fills) / contracts


def _trade(position: _Position, spec: ContractSpec, sequence: int) -> Trade:
    ticket, setup, sign = position.ticket, position.ticket.setup, position.sign
    entry, exits = position.fills[0], position.fills[1:]
    size = spec.contract_size
    gross = sum(
        sign * (fill.reference_price - entry.reference_price) * fill.contracts * size
        for fill in exits
    )
    slippage = sum(
        abs(fill.price - fill.reference_price) * fill.contracts * size for fill in position.fills
    )
    fees = sum(fill.fee for fill in position.fills)
    net = gross - slippage - fees - position.funding
    risk_amount = position.risk * position.initial_contracts * size
    notes = (*position.notes, *(fill.note for fill in position.fills if fill.note))
    return Trade(
        sequence=sequence,
        setup_id=setup.setup_id,
        symbol=setup.symbol,
        definition=setup.definition,
        model=setup.model,
        timeframe=setup.timeframe,
        direction=setup.direction,
        detected_at=setup.detected_at,
        entry_time=position.entry_time,
        exit_time=exits[-1].time,
        entry_price=entry.price,
        exit_price=_average_price(exits),
        contracts=position.initial_contracts,
        notional=spec.notional(position.initial_contracts, entry.price),
        stop_loss=ticket.stop_loss,
        take_profit=ticket.take_profit,
        initial_risk=risk_amount,
        gross_pnl=gross,
        fees=fees,
        slippage_cost=slippage,
        funding=position.funding,
        net_pnl=net,
        r_gross=gross / risk_amount,
        r_net=net / risk_amount,
        exit_reason=ExitReason(exits[-1].kind),
        fills=position.fills,
        sessions=ticket.signal.sessions,
        regime=ticket.signal.regime,
        scores={item.name: item.score for item in ticket.scores},
        notes=tuple(dict.fromkeys(notes)),
    )
