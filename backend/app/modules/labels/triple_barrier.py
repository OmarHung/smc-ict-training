"""Triple Barrier 標籤：給定一筆交易計畫與計畫成立之後的 K 線，判定它的結果。

三道界線是停利、停損、時間上限。K 線看不到一根之內的先後，所以先後不確定的地方一律往
對交易不利的方向判定，任何情況都不假設停利先到：

進場與停利都是掛在交易所的限價單，「到了沒有」用同一條 `fill_rule`：預設要越過才算
（`through`），或碰到就算（`touch`）。停損是觸價單，碰到就出場。

1. **等待成交**（最多 `max_entry_bars` 根）：依 `fill_rule` 判斷有沒有成交。沒有成交的一根如果
   到了停利，計畫取消（價格沒有回來就先到目標）——只在計畫成立當下**停利還在價格前方**時適用。
   成立時價格已經越過停利的計畫（回撤型進場常見：停利介於進場價與現價之間）本來就是等價格
   回撤，價格停在停利的另一邊不代表行情走完，所以不取消，一直等到成交或期限。
   開盤就跳空越過進場價時仍以進場價記帳。
2. **成交那一根**：限價單一直掛在交易所，要不要取消是每根 K 線收盤時才決定的，所以同一根
   先到停利、再回到進場價仍然會成交。這一根之內：
   - 只碰到停損 → 停損。這是確定的（停損在進場價的另一側，價格一定先經過進場價）。
   - 碰到停利、沒碰到停損，而且**收盤價已經到停利** → 停利。這也是確定的（收盤是最後一筆，
     成交之後價格一定到過停利）。
   - 碰到停利但收盤沒有到 → 不算（不能確定是成交之後才到的），繼續持有。
   - 停損與停利都碰到 → 停損（保守）。
3. **持有**（成交那一根之後最多 `max_holding_bars` 根）：只碰到一邊就是那一邊；同一根兩邊都碰到
   → 停損。停損以停損價記帳，開盤就跳空越過時以開盤價記帳（更差）；停利一律以停利價記帳
   （跳空越過也不給更好的價格）。持有期滿以最後一根的收盤價出場。
4. **小週期資料**（選填）只在第 2、3 步「同一根內有先後問題」時使用：逐根小 K 線重做同樣的判斷
   （先找到成交的小 K 線，再從它開始看停損 / 停利，成交的那一根小 K 線套用第 2 步同樣的規則）。
   同一根小 K 線內仍然無法分辨的照樣保守。
   能不能採用的條件見 `lower_timeframe.py`；不能採用時視為沒有小週期資料。
5. **最大有利 / 不利幅度**（R）：成交那一根的不利幅度用它最不利的價格，有利幅度只用收盤價
   （最有利的價格可能發生在成交之前）。之後的 K 線用最高 / 最低價。停利出場那一根的有利幅度
   就是停利，它的最低價仍計入不利幅度；停損出場那一根的不利幅度是實際出場價，
   它的最高價與收盤價都不計入有利幅度。

`detected_at` 之前開盤的 K 線完全不使用；結果決定之後的 K 線不會被讀取（見 `label_end_time`）。
K 線的根數以實際存在的 K 線計算：標籤區間內有缺漏時照樣判定，並在 `notes` 註明。
"""

import bisect
from collections.abc import Sequence
from dataclasses import dataclass, replace
from datetime import datetime
from itertools import pairwise

from app.core.timeframes import ensure_utc
from app.modules.labels.candles import Candle, Levels, plan_problem, require_ordered
from app.modules.labels.lower_timeframe import LowerTimeframe
from app.modules.labels.types import (
    LabelConfig,
    LabelOutcome,
    LabelResolution,
    LabelResult,
    TradePlan,
)
from app.modules.smc.types import Bar

NOTE_ENTRY_GAP = "開盤就跳空越過進場價，仍以進場價記帳"
NOTE_STOP_GAP = "開盤就跳空越過停損，以開盤價出場"
NOTE_TARGET_GAP = "開盤就跳空越過停利，仍以停利價記帳"
NOTE_MISSING_BARS = "標籤區間內的 K 線有缺漏，缺漏期間的價格沒有納入判斷"
NOTE_LATE_START = (
    "計畫成立之後到第一根可用的 K 線之間有一段時間沒有 K 線，這段期間的價格沒有納入判斷"
)
NOTE_STILL_WAITING = "等待成交的期限還沒到，K 線資料就結束了"
NOTE_STILL_HOLDING = "已經成交，但持有期間還沒結束，K 線資料就結束了"
NOTE_ENTRY_BOTH_SIDES = "成交的那一根 K 線同時碰到停損與停利"
NOTE_LOWER_ENTRY_BOTH_SIDES = "成交的那一根小週期 K 線同時碰到停損與停利，視為停損"
NOTE_LOWER_BOTH_SIDES = "同一根小週期 K 線同時碰到停損與停利，視為停損"
NOTE_LOWER_TARGET_NOT_AFTER_ENTRY = (
    "成交的那一根 K 線碰到停利，但小週期資料無法確認是在成交之後才到的，不算停利"
)


@dataclass(frozen=True, slots=True)
class _Position:
    """已成交的部位：成交時間、到目前為止的最大有利 / 不利幅度（R），以及一路上的說明。"""

    entry_time: datetime
    mfe: float
    mae: float
    notes: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class _Exit:
    outcome: LabelOutcome
    time: datetime
    price: float
    """正規化之後的出場價（見 `candles.py`）。"""
    resolution: LabelResolution
    position: _Position


def _fill(levels: Levels, candle: Candle) -> _Position:
    """在這一根成交：一律以進場價記帳（跳空也不給更好的價格），還沒有任何幅度。"""
    notes = (NOTE_ENTRY_GAP,) if candle.open < levels.entry else ()
    return _Position(entry_time=candle.close_time, mfe=0.0, mae=0.0, notes=notes)


def _settle_entry(levels: Levels, position: _Position, candle: Candle) -> _Position:
    """成交那一根沒有出場：不利幅度用最不利的價格，有利幅度只用收盤價。"""
    return replace(
        position,
        mfe=max(0.0, levels.r(candle.close)),
        mae=max(0.0, -levels.r(candle.worst)),
    )


def _noted(position: _Position, *notes: str) -> _Position:
    return replace(position, notes=(*position.notes, *notes))


def _stop_out(
    levels: Levels, position: _Position, candle: Candle, resolution: LabelResolution, *notes: str
) -> _Exit:
    """在這一根停損。這一根的最有利價格與收盤價都不算有利幅度（不確定是不是出場之後的事）。"""
    is_gap = candle.open < levels.stop
    price = candle.open if is_gap else levels.stop
    gap_note = (NOTE_STOP_GAP,) if is_gap else ()
    final = replace(_noted(position, *notes, *gap_note), mae=max(position.mae, -levels.r(price)))
    return _Exit(LabelOutcome.SL_FIRST, candle.close_time, price, resolution, final)


def _take_profit(
    levels: Levels,
    position: _Position,
    candle: Candle,
    resolution: LabelResolution,
    *,
    held_at_open: bool = True,
) -> _Exit:
    """在這一根停利。越過停利的部分不算有利幅度；這一根最不利的價格可能發生在出場之前，要算。

    `held_at_open`：這一根開盤時已經持有部位。成交的那一根開盤時還沒有部位，開在停利之上不是跳空。
    """
    gap_note = (NOTE_TARGET_GAP,) if held_at_open and candle.open > levels.target else ()
    final = replace(
        _noted(position, *gap_note),
        mfe=max(position.mfe, levels.r(levels.target)),
        mae=max(position.mae, -levels.r(candle.worst)),
    )
    return _Exit(LabelOutcome.TP_FIRST, candle.close_time, levels.target, resolution, final)


def _open_position(
    levels: Levels, candle: Candle, resolution: LabelResolution, both_sides_note: str
) -> _Position | _Exit | None:
    """在這一根成交之後，這一根之內能確定的結果；None 代表碰到停利但不能確定是成交之後才到的。

    `resolution`：只看這一根就能確定的結果是依據什麼判定的（整根 K 線或小週期 K 線）。
    """
    filled = _fill(levels, candle)
    stops, reaches = levels.stops(candle), levels.reaches_target(candle)
    if stops and reaches:
        return _stop_out(
            levels, filled, candle, LabelResolution.CONSERVATIVE_SAME_BAR, both_sides_note
        )
    if stops:
        return _stop_out(levels, filled, candle, resolution)
    if not reaches:
        return _settle_entry(levels, filled, candle)
    if levels.at_target(candle.close):
        return _take_profit(levels, filled, candle, resolution, held_at_open=False)
    return None


def _advance(
    levels: Levels,
    position: _Position,
    candle: Candle,
    resolution: LabelResolution,
    both_sides_note: str,
) -> _Position | _Exit:
    """持有中走過一根：兩邊都碰到 → 停損（保守）；只碰到一邊 → 那一邊（依據是 `resolution`）。"""
    if levels.stops(candle):
        if levels.reaches_target(candle):
            return _stop_out(
                levels, position, candle, LabelResolution.CONSERVATIVE_SAME_BAR, both_sides_note
            )
        return _stop_out(levels, position, candle, resolution)
    if levels.reaches_target(candle):
        return _take_profit(levels, position, candle, resolution)
    return replace(
        position,
        mfe=max(position.mfe, levels.r(candle.best)),
        mae=max(position.mae, -levels.r(candle.worst)),
    )


def _walk_lower(
    levels: Levels, position: _Position, children: Sequence[Candle]
) -> _Position | _Exit:
    """持有中逐根走過小週期 K 線，直到出場或走完。"""
    current = position
    for child in children:
        outcome = _advance(
            levels, current, child, LabelResolution.LOWER_TIMEFRAME, NOTE_LOWER_BOTH_SIDES
        )
        if isinstance(outcome, _Exit):
            return outcome
        current = outcome
    return current


def _enter_on_lower(levels: Levels, children: Sequence[Candle]) -> _Position | _Exit:
    """成交那一根底下的小 K 線：先找到成交的那一根，再從它開始看停損 / 停利。

    成交之前的小 K 線不看（那時還沒有部位，限價單也還掛著）；成交的那一根小 K 線本身
    套用與整根 K 線相同的規則（見 `_open_position`）。
    """
    at = next(index for index, child in enumerate(children) if levels.fills(child))
    opened = _open_position(
        levels, children[at], LabelResolution.LOWER_TIMEFRAME, NOTE_LOWER_ENTRY_BOTH_SIDES
    )
    if isinstance(opened, _Exit):
        return opened
    if opened is None:
        # 成交的那一根小 K 線碰到停利但收盤沒有到：不能確定是成交之後才到的，不算
        opened = _settle_entry(levels, _fill(levels, children[at]), children[at])
    outcome = _walk_lower(levels, opened, children[at + 1 :])
    if isinstance(outcome, _Exit):
        return outcome
    # 走完還沒出場：那一根碰到的停利在成交之前，或與成交在同一根小 K 線裡（分不出先後）
    return _noted(outcome, NOTE_LOWER_TARGET_NOT_AFTER_ENTRY)


def _without_trade(
    outcome: LabelOutcome,
    resolution: LabelResolution,
    *notes: str,
    label_end_time: datetime | None = None,
) -> LabelResult:
    """沒有成交、計畫不合理、或結果還不知道：交易相關的欄位全部是 None。"""
    return LabelResult(
        outcome=outcome,
        is_win=None,
        entry_time=None,
        exit_time=None,
        exit_price=None,
        realized_r=None,
        realized_r_net=None,
        mfe_r=None,
        mae_r=None,
        bars_to_entry=None,
        bars_held=None,
        seconds_to_exit=None,
        label_end_time=label_end_time,
        resolution=resolution,
        notes=notes,
    )


@dataclass(frozen=True, slots=True)
class _Labeler:
    """一次標籤判定的輸入。`first` 是第一根可用（`open_time >= detected_at`）K 線的位置。"""

    plan: TradePlan
    config: LabelConfig
    levels: Levels
    bars: Sequence[Bar]
    first: int
    lower: LowerTimeframe

    def label(self) -> LabelResult:
        waiting = self.bars[self.first : self.first + self.plan.max_entry_bars]
        # 成立時價格已經越過停利的計畫：停在停利的另一邊是它的常態，不是「先到目標」
        can_run_away = self.levels.target_is_ahead_of(self.plan.reference_price)
        for offset, bar in enumerate(waiting):
            candle = self.levels.view(bar)
            if self.levels.fills(candle):
                return self._after_entry(self.first + offset, self._enter(bar, candle))
            if can_run_away and self.levels.reaches_target(candle):
                return self._cancelled(LabelResolution.TARGET_BEFORE_ENTRY, self.first + offset)
        if len(waiting) < self.plan.max_entry_bars:
            return _without_trade(
                LabelOutcome.INCOMPLETE, LabelResolution.INSUFFICIENT_DATA, NOTE_STILL_WAITING
            )
        return self._cancelled(LabelResolution.NOT_FILLED, self.first + len(waiting) - 1)

    def _enter(self, bar: Bar, candle: Candle) -> _Position | _Exit:
        """成交那一根。也碰到停損或停利時，有小週期資料就用它找出成交與出場的時間。

        沒有小週期資料時：確定的結果照實判定，先後不確定的才保守。
        """
        levels = self.levels
        if not (levels.stops(candle) or levels.reaches_target(candle)):
            return _settle_entry(levels, _fill(levels, candle), candle)
        children, problem = self.lower.inside(bar)
        if children is not None:
            return _enter_on_lower(levels, children)
        both_sides = f"{NOTE_ENTRY_BOTH_SIDES}，{problem}，視為停損"
        opened = _open_position(levels, candle, LabelResolution.BAR, both_sides)
        if opened is not None:
            return opened
        note = f"成交的那一根 K 線也碰到停利，{problem}，無法確定是成交之後才到的，不算停利"
        return _noted(_settle_entry(levels, _fill(levels, candle), candle), note)

    def _after_entry(self, entry_index: int, opened: _Position | _Exit) -> LabelResult:
        if isinstance(opened, _Exit):
            return self._closed(opened, entry_index, entry_index)
        return self._hold(entry_index, opened)

    def _hold(self, entry_index: int, position: _Position) -> LabelResult:
        start = entry_index + 1
        holding = self.bars[start : start + self.plan.max_holding_bars]
        current = position
        for offset, bar in enumerate(holding):
            outcome = self._step(current, bar)
            if isinstance(outcome, _Exit):
                return self._closed(outcome, entry_index, start + offset)
            current = outcome
        if len(holding) < self.plan.max_holding_bars:
            return _without_trade(
                LabelOutcome.INCOMPLETE, LabelResolution.INSUFFICIENT_DATA, NOTE_STILL_HOLDING
            )
        last = self.levels.view(holding[-1])
        expired = _Exit(
            LabelOutcome.TIME_EXPIRED,
            last.close_time,
            last.close,
            LabelResolution.TIME_LIMIT,
            current,
        )
        return self._closed(expired, entry_index, start + len(holding) - 1)

    def _step(self, position: _Position, bar: Bar) -> _Position | _Exit:
        """持有中走過一根標籤 K 線；兩邊都碰到時先看小週期資料能不能分辨。"""
        levels = self.levels
        candle = levels.view(bar)
        if not (levels.stops(candle) and levels.reaches_target(candle)):
            return _advance(levels, position, candle, LabelResolution.BAR, "")
        children, problem = self.lower.inside(bar)
        if children is not None:
            return _walk_lower(levels, position, children)
        note = f"同一根 K 線同時碰到停損與停利，{problem}，視為停損"
        return _advance(levels, position, candle, LabelResolution.BAR, note)

    def _cancelled(self, resolution: LabelResolution, index: int) -> LabelResult:
        return _without_trade(
            LabelOutcome.CANCELLED,
            resolution,
            *self._missing_bars(index),
            label_end_time=self.bars[index].close_time,
        )

    def _closed(self, exit_: _Exit, entry_index: int, exit_index: int) -> LabelResult:
        levels, position = self.levels, exit_.position
        exit_price = levels.actual(exit_.price)
        realized = levels.r(exit_.price)
        traded = self.plan.entry_price + exit_price
        costs = traded * self.config.cost_per_side_pct / 100 / levels.risk
        return LabelResult(
            outcome=exit_.outcome,
            is_win=exit_.outcome is LabelOutcome.TP_FIRST,
            entry_time=position.entry_time,
            exit_time=exit_.time,
            exit_price=exit_price,
            realized_r=realized,
            realized_r_net=realized - costs,
            mfe_r=position.mfe,
            mae_r=position.mae,
            bars_to_entry=entry_index - self.first + 1,
            bars_held=exit_index - entry_index,
            seconds_to_exit=(exit_.time - position.entry_time).total_seconds(),
            label_end_time=self.bars[exit_index].close_time,
            resolution=exit_.resolution,
            notes=(*position.notes, *self._missing_bars(exit_index)),
        )

    def _missing_bars(self, last_index: int) -> tuple[str, ...]:
        """沒有看到價格的期間：成立之後到第一根可用的 K 線之前，以及用到的 K 線之間的缺漏。"""
        used = self.bars[self.first : last_index + 1]
        starts_late = used[0].open_time > ensure_utc(self.plan.detected_at)
        has_gap = any(later.open_time != earlier.close_time for earlier, later in pairwise(used))
        late_note = (NOTE_LATE_START,) if starts_late else ()
        return (*late_note, NOTE_MISSING_BARS) if has_gap else late_note


def _open_time(bar: Bar) -> datetime:
    return bar.open_time


def generate_label(
    plan: TradePlan,
    bars: Sequence[Bar],
    *,
    lower_bars: Sequence[Bar] | None = None,
    config: LabelConfig = LabelConfig(),
) -> LabelResult:
    """判定 `plan` 的結果。

    `bars` 是標籤時間框架的 K 線，`lower_bars` 是較小時間框架的 K 線（選填）；兩者都必須依時間
    遞增而且互不重疊，否則丟 `ValueError`。可以傳入整段行情：`open_time < plan.detected_at` 的
    K 線會被忽略，不影響結果。`plan.detected_at` 沒有時區時丟 `ValueError`。

    計畫本身不合理時不丟例外，回傳 `INVALID_SETUP`（資料集需要記錄它）。
    """
    ensure_utc(plan.detected_at)
    require_ordered(bars, "bars")
    if lower_bars is not None:
        require_ordered(lower_bars, "lower_bars")
    problem = plan_problem(plan)
    if problem is not None:
        return _without_trade(LabelOutcome.INVALID_SETUP, LabelResolution.INVALID_PLAN, problem)
    levels = Levels.of(plan, config)
    first = bisect.bisect_left(bars, plan.detected_at, key=_open_time)
    lower = LowerTimeframe(lower_bars, levels)
    return _Labeler(plan, config, levels, bars, first, lower).label()
