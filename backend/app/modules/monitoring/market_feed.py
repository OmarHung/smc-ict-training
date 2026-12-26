"""進行中的模擬交易用到的行情，有沒有準時進到資料庫。"""

from collections.abc import Sequence
from datetime import datetime, timedelta
from itertools import pairwise

from app.core.timeframes import Timeframe
from app.modules.monitoring.findings import Finding, Severity
from app.modules.paper_trading.horizon import SymbolFeed, next_settlement

SERIES = "market_series"
CANDLE_GRACE = timedelta(minutes=15)
"""K 線收盤之後，最多等多久。"""
FUNDING_GRACE = timedelta(hours=1)
"""資金費率結算之後，最多等多久（交易所公布得比較慢）。"""


def _late(symbol: str, series: str, due: datetime, now: datetime) -> Finding:
    hours = (now - due).total_seconds() / 3600
    message = (
        f"{symbol} {series} 的行情中斷：{due:%Y-%m-%d %H:%M} UTC 該有的資料還沒到，"
        f"已經晚了 {hours:.1f} 小時"
    )
    name = f"{symbol} {series}"
    details = {"due": due.isoformat()}
    return Finding("feed_late", Severity.CRITICAL, SERIES, name, name, message, details)


def _missing(symbol: str, timeframe: Timeframe) -> Finding:
    name = f"{symbol} {timeframe.value}"
    message = f"{name} 沒有任何已收盤的 K 線，模擬交易無法處理"
    return Finding("feed_missing", Severity.CRITICAL, SERIES, name, name, message)


def feed_findings(feed: SymbolFeed, *, now: datetime) -> list[Finding]:
    found: list[Finding] = []
    for timeframe in sorted(feed.last_closed, key=lambda item: item.seconds):
        last = feed.last_closed[timeframe]
        if last is None:
            found.append(_missing(feed.symbol, timeframe))
            continue
        due = last + timeframe.delta
        if now - due > CANDLE_GRACE:
            found.append(_late(feed.symbol, timeframe.value, due, now))
    settlement = next_settlement(feed.funding_times)
    if settlement is not None and now - settlement > FUNDING_GRACE:
        found.append(_late(feed.symbol, "資金費率", settlement, now))
    return found


def missing_opens(opens: Sequence[datetime], step: timedelta) -> list[datetime]:
    """由舊到新的開盤時間中間缺了哪幾根。最後一根之後的不算（那是還沒到，不是缺漏）。"""
    missing: list[datetime] = []
    for earlier, later in pairwise(opens):
        moment = earlier + step
        while moment < later:
            missing.append(moment)
            moment += step
    return missing


def gap_finding(symbol: str, timeframe: Timeframe, missing: Sequence[datetime]) -> Finding | None:
    """最近的 K 線中間少了幾根。帳戶不會自己發現：它只看最後一根到哪裡。"""
    if not missing:
        return None
    name = f"{symbol} {timeframe.value}"
    message = (
        f"{name} 的 K 線中間少了 {len(missing)} 根"
        f"（最早的一根在 {missing[0]:%Y-%m-%d %H:%M} UTC），可能漏掉進場或出場"
    )
    details = {"missing": len(missing)}
    return Finding("feed_gap", Severity.WARNING, SERIES, name, name, message, details)
