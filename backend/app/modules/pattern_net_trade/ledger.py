"""模擬交易的帳本：寫進去的不能改，並依事先寫定的標準決定要不要停用。"""

import math
from collections.abc import Sequence
from dataclasses import dataclass, replace
from enum import StrEnum

import numpy as np

from app.modules.pattern_net_trade.evaluation import Report, Results, report_on
from app.modules.pattern_net_trade.forward_spec import StopRule
from app.modules.pattern_net_trade.spec import TIMEFRAME
from app.modules.pattern_study.scoring import SECONDS_PER_DAY, STUDY_FRAMES

SCORE_TOLERANCE = 1e-5
PRICE_TOLERANCE = 1e-9
SECONDS_PER_YEAR = 365.25 * SECONDS_PER_DAY


class LedgerConflictError(Exception):
    """重算的結果和已經記錄的不同：不覆蓋，停下來查原因。"""


class Decision(StrEnum):
    CONTINUE = "continue"
    STOPPED_BY_LOSS = "stopped_by_loss"
    STOPPED_AT_REVIEW = "stopped_at_review"
    CONFIRMED = "confirmed"
    NO_EVIDENCE = "no_evidence"


@dataclass(frozen=True, slots=True)
class Trade:
    """時刻都是 UTC 的秒數。還在場上時，出場的欄位是 None。"""

    symbol: str
    opened_at: float
    side: int
    entry: float
    atr: float
    score: float
    is_high: bool
    recorded_at: float
    closed_at: float | None = None
    exit_reason: str | None = None
    exit: float | None = None
    gross_r: float | None = None
    net_r: float | None = None

    @property
    def key(self) -> tuple[float, str]:
        return self.opened_at, self.symbol


def _is_same(old: Trade, new: Trade) -> bool:
    if (old.side, old.is_high) != (new.side, new.is_high):
        return False
    if not math.isclose(old.score, new.score, abs_tol=SCORE_TOLERANCE):
        return False
    if old.closed_at is not None and (old.closed_at, old.exit_reason) != (
        new.closed_at,
        new.exit_reason,
    ):
        return False
    names = ("entry", "atr") if old.closed_at is None else ("entry", "atr", "exit", "net_r")
    pairs = [(getattr(old, name), getattr(new, name)) for name in names]
    return all(
        a is not None and b is not None and math.isclose(a, b, rel_tol=PRICE_TOLERANCE)
        for a, b in pairs
    )


def merge(recorded: Sequence[Trade], computed: Sequence[Trade]) -> list[Trade]:
    """加入新的交易與出場。已記錄的保留原本的記錄時刻；有任何不同就拒絕。"""
    found = {trade.key: trade for trade in computed}
    result = dict(found)
    for old in recorded:
        new = found.get(old.key)
        if new is None or not _is_same(old, new):
            raise LedgerConflictError(f"{old.symbol} {old.opened_at:.0f} 重算的結果和帳本不同")
        kept = replace(new, recorded_at=old.recorded_at, score=old.score)
        result[old.key] = old if old.closed_at is not None else kept
    return [result[key] for key in sorted(result)]


def closed_in_order(trades: Sequence[Trade], *, is_high: bool) -> list[Trade]:
    """已出場的交易，依出場的先後；同時出場的依進場時刻與商品。"""
    chosen = [t for t in trades if t.closed_at is not None and t.is_high == is_high]
    return sorted(chosen, key=lambda trade: (trade.closed_at or 0.0, *trade.key))


def _report(high: Sequence[Trade], low: Sequence[Trade]) -> Report:
    trades = [*high, *low]
    opened = np.array([trade.opened_at for trade in trades])
    block_seconds = STUDY_FRAMES[TIMEFRAME][2] * SECONDS_PER_DAY
    is_high = np.array([trade.is_high for trade in trades])
    return report_on(
        Results(
            year=(opened // SECONDS_PER_YEAR).astype(np.int64),
            block=(opened // block_seconds).astype(np.int64),
            symbol=np.zeros(len(trades), dtype=np.int64),
            side=np.array([trade.side for trade in trades]),
            net_r=np.array([trade.net_r for trade in trades], dtype=np.float64),
            gross_r=np.array([trade.gross_r for trade in trades], dtype=np.float64),
            net=np.array([trade.score for trade in trades]),
            simple=np.zeros(len(trades)),
            net_high=is_high,
            simple_high=np.zeros(len(trades), dtype=bool),
        )
    )


def decide(trades: Sequence[Trade], rule: StopRule) -> Decision:
    """每一項標準都固定在該看的那一筆判斷，之後的交易不會改變已經做出的決定。"""
    high = closed_in_order(trades, is_high=True)[: rule.final_trades]
    values = np.array([trade.net_r for trade in high], dtype=np.float64)
    broken = np.flatnonzero(np.cumsum(values) <= -rule.max_loss_r)
    first_break = int(broken[0]) + 1 if len(broken) else math.inf
    if len(values) >= rule.review_trades and values[: rule.review_trades].mean() <= 0:
        is_first = first_break <= rule.review_trades
        return Decision.STOPPED_BY_LOSS if is_first else Decision.STOPPED_AT_REVIEW
    if first_break < math.inf:
        return Decision.STOPPED_BY_LOSS
    if len(values) < rule.final_trades:
        return Decision.CONTINUE
    last = high[-1].closed_at or 0.0
    low = [t for t in closed_in_order(trades, is_high=False) if (t.closed_at or 0.0) <= last]
    report = _report(high, low)
    gap, average = report.high_minus_low, report.high
    has_edge = average is not None and average.low is not None and average.low > 0
    is_better = gap is not None and gap.value > 0 and gap.p_value < rule.significance
    return Decision.CONFIRMED if has_edge and is_better else Decision.NO_EVIDENCE
