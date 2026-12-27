"""每週計算一次型態的準度並存起來。只讀取行情，不改變規則、策略或模擬交易。

行情是研究用的固定檔案，加上資料庫裡之後的 5 分鐘 K 線（合併成 15 分鐘）：
基準就是用 15 分鐘的路徑算的，兩邊的算法要一樣。
"""

import logging
import uuid
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime, timedelta
from pathlib import Path

from sqlalchemy import Select, func, select
from sqlalchemy.orm import Session

from app.core.timeframes import Timeframe
from app.database.locks import LockNotAcquiredError, advisory_lock
from app.models import MarketCandle, PatternHealthResult
from app.modules.monitoring.pattern_health import (
    BASELINES,
    POLICY_VERSION,
    WINDOW,
    Baseline,
    is_ready,
    judge,
    week_of,
)
from app.modules.pattern_study.path import resample
from app.modules.research.catalog import DEVELOPMENT, PATTERNS
from app.modules.research.evaluation import effect_of
from app.modules.research.observations import observe
from app.modules.smc.types import Bar
from app.repositories.market_data import find_symbol, load_candles
from app.services.research_data import PATH_TIMEFRAME, load_development

logger = logging.getLogger(__name__)

PATTERN_HEALTH_TASK = "monitoring.pattern_health"
LOCK_KEY = 0x7061747465726E
"""advisory lock（"pattern" 的 ASCII）。"""
EXCHANGE = "okx"
LIVE_TIMEFRAME = Timeframe.M5
"""模擬交易進行時會持續更新的最小時間框架。"""
WARMUP = timedelta(days=365)
"""計分範圍之前多讀多久，讓外部結構與趨勢先就緒。"""

type Bases = Mapping[str, Sequence[Bar]]


def latest_results() -> Select[tuple[PatternHealthResult]]:
    """目前標準之下最近一週的結果。"""
    is_current = PatternHealthResult.policy_version == POLICY_VERSION
    newest = select(func.max(PatternHealthResult.as_of)).where(is_current).scalar_subquery()
    return (
        select(PatternHealthResult)
        .where(is_current, PatternHealthResult.as_of == newest)
        .order_by(PatternHealthResult.timeframe, PatternHealthResult.pattern)
    )


def _live_end(session: Session, symbol: str) -> datetime | None:
    """資料庫裡最後一根已收盤的 5 分鐘 K 線的收盤時間。"""
    found = find_symbol(session, EXCHANGE, symbol)
    if found is None:
        return None
    opened = session.scalar(
        select(func.max(MarketCandle.open_time)).where(
            MarketCandle.symbol_id == found.id,
            MarketCandle.timeframe == LIVE_TIMEFRAME.value,
            MarketCandle.is_closed,
        )
    )
    return None if opened is None else opened + LIVE_TIMEFRAME.delta


def _load(session: Session, data_dir: Path, symbol: str, digest: str, as_of: datetime) -> list[Bar]:
    fixed = load_development(data_dir, symbol, digest)
    found = find_symbol(session, EXCHANGE, symbol)
    recent: list[Bar] = []
    if found is not None and fixed[-1].close_time < as_of:
        candles = load_candles(session, found.id, LIVE_TIMEFRAME, fixed[-1].close_time, as_of)
        recent = resample(
            [
                Bar(
                    item.open_time,
                    item.open_time + LIVE_TIMEFRAME.delta,
                    float(item.open),
                    float(item.high),
                    float(item.low),
                    float(item.close),
                    float(item.volume),
                )
                for item in candles
            ],
            PATH_TIMEFRAME,
        )
    first = as_of - WINDOW - WARMUP
    return [bar for bar in (*fixed, *recent) if bar.open_time >= first and bar.close_time <= as_of]


def evaluate(bases: Bases, baseline: Baseline, as_of: datetime) -> PatternHealthResult:
    """`bases`：每個商品到 `as_of` 為止的 15 分鐘 K 線。"""
    start = as_of - WINDOW
    pattern = PATTERNS[baseline.pattern]
    recent = effect_of(
        [
            item
            for base in bases.values()
            for item in observe(base, baseline.timeframe, pattern, start, as_of)
        ]
    )
    health = judge(baseline, recent)
    return PatternHealthResult(
        id=uuid.uuid4(),
        as_of=as_of,
        pattern=baseline.pattern,
        timeframe=baseline.timeframe.value,
        policy_version=POLICY_VERSION,
        window_start=start,
        status=health.status.value,
        event_count=recent.count if recent else 0,
        hit_rate=recent.hit_rate if recent else None,
        expected_rate=recent.expected_rate if recent else None,
        difference=recent.difference if recent else None,
        low=recent.low if recent else None,
        high=recent.high if recent else None,
        baseline_difference=baseline.difference,
        z_score=health.z_score,
    )


def _is_done(session: Session, as_of: datetime) -> bool:
    stmt = select(PatternHealthResult.id).where(
        PatternHealthResult.as_of == as_of, PatternHealthResult.policy_version == POLICY_VERSION
    )
    return session.scalar(stmt.limit(1)) is not None


def update_pattern_health(session: Session, data_dir: Path, *, now: datetime | None = None) -> int:
    """這一週還沒算、而且行情都到齊時才計算，回傳寫了幾筆。同一週的結果一起寫入。"""
    as_of = week_of(now or datetime.now(UTC))
    try:
        with advisory_lock(session, LOCK_KEY):
            if _is_done(session, as_of):
                return 0
            ends = [_live_end(session, symbol) for symbol, _ in DEVELOPMENT.digests]
            if not is_ready(ends, as_of):
                logger.info("型態準度：行情還沒到 %s，晚點再算", as_of.date())
                return 0
            bases = {
                symbol: _load(session, data_dir, symbol, digest, as_of)
                for symbol, digest in DEVELOPMENT.digests
            }
            rows = [evaluate(bases, baseline, as_of) for baseline in BASELINES]
            session.add_all(rows)
            session.commit()
            return len(rows)
    except LockNotAcquiredError:
        return 0
