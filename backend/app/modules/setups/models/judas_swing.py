"""Judas Swing。

核心型態（以做多為例）：在指定的時間窗（預設是倫敦與紐約的 Kill Zone）裡，
價格先跌破「參考時段」（預設是亞洲時段）的低點、再收回——一次假跌破。
規則引擎回報這個時段低點的 Sweep 的那根 K 線收盤時，型態成立。

- 參考時段必須是剛結束不久的那一個（`max_session_age_hours` 之內），更早的時段高低點不算。
- 進場區域：被掃的時段價位，到確認 Sweep 那根 K 線的收盤價之間。
  `entry.level = 1` 就是掛在被掃的價位上，等價格回測。
- 停損依據：從價位被越過的那根 K 線起，到型態成立為止的極值。
- 結構目標：參考時段的另一端（做多 → 時段高點）。
"""

import math
from dataclasses import dataclass
from datetime import timedelta
from typing import Any

from app.core.trading import TradeDirection
from app.modules.setups.definition import SetupDefinition
from app.modules.setups.models.base import SetupModel
from app.modules.setups.recent import RecentEvents
from app.modules.setups.types import MarketContext, SetupCandidate, swept_side
from app.modules.smc.types import EventType, LiquidityKind, LiquidityLevel

MAX_NAMES = 10
MAX_SESSION_AGE_HOURS = 168.0
_HIGH, _LOW = "_high", "_low"


@dataclass(frozen=True, slots=True)
class JudasSwingParams:
    reference_sessions: tuple[str, ...] = ("asia",)
    """高低點會被拿來當假突破目標的時段（必須是規則設定裡 category 為 session 的時段）。"""
    windows: tuple[str, ...] = ("london_killzone", "new_york_killzone")
    """假突破必須發生在這些時間窗裡（以確認 Sweep 的那根 K 線的開盤時間判斷）。"""
    max_session_age_hours: float = 12.0
    """參考時段結束之後幾小時內的假突破才算。"""
    open_name: str = "midnight_open"
    """`beyond_open` 條件所比較的開盤價（規則設定裡的開盤價名稱）。"""

    def __post_init__(self) -> None:
        for label, names in (
            ("reference_sessions", self.reference_sessions),
            ("windows", self.windows),
        ):
            if not 1 <= len(names) <= MAX_NAMES:
                raise ValueError(f"{label} 必須有 1 到 {MAX_NAMES} 個")
        age = self.max_session_age_hours
        if not (math.isfinite(age) and 0 < age <= MAX_SESSION_AGE_HOURS):
            raise ValueError(f"max_session_age_hours 必須 > 0 且不超過 {MAX_SESSION_AGE_HOURS:g}")


class JudasSwing(SetupModel):
    name = "judas_swing"
    conditions = frozenset({"beyond_open"})
    has_structure_target = True
    params_type = JudasSwingParams

    def __init__(self, definition: SetupDefinition) -> None:
        super().__init__(definition)
        self._recent = RecentEvents()

    def session_names(self) -> tuple[str, ...]:
        return (*self.params.reference_sessions, *self.params.windows)

    def on_bar(self, context: MarketContext) -> list[SetupCandidate]:
        self._recent.observe(context)
        swept = [
            event.subject
            for event in context.events
            if event.type is EventType.LIQUIDITY_SWEEP and isinstance(event.subject, LiquidityLevel)
        ]
        active = context.engine.active_sessions(context.bar.open_time)
        if not swept or not any(name in active for name in self.params.windows):
            return []
        found = [self._candidate(context, level) for level in swept]
        return [candidate for candidate in found if candidate is not None]

    def _reference(self, level: LiquidityLevel) -> str | None:
        """這個價位是哪一個參考時段的高 / 低點；不是的話回傳 None。"""
        if level.kind is not LiquidityKind.SESSION:
            return None
        for name in self.params.reference_sessions:
            if level.label in (f"{name}{_HIGH}", f"{name}{_LOW}"):
                return name
        return None

    def _candidate(self, context: MarketContext, level: LiquidityLevel) -> SetupCandidate | None:
        session = self._reference(level)
        max_age = timedelta(hours=self.params.max_session_age_hours)
        if session is None or context.now - level.created_at > max_age:
            return None
        direction = next(d for d in TradeDirection if swept_side(d) is level.side)
        is_long = direction is TradeDirection.LONG
        close = context.bar.close
        extreme = self._recent.extreme_since(direction, level.raided_at or context.now)
        if extreme is None or (close - level.price) * direction.sign <= 0:
            return None  # 收盤沒有回到價位之內：不是「假」突破
        other = self._other_end(context, level, session)
        return SetupCandidate(
            direction=direction,
            anchor=f"judas:{level.label}:{level.time.isoformat()}",
            entry_low=level.price if is_long else close,
            entry_high=close if is_long else level.price,
            stop_anchor=extreme,
            target=other.price if other else None,
            conditions={"beyond_open": self._is_beyond_open(context, direction, extreme)},
            evidence=_evidence(level, other, session),
        )

    def _other_end(
        self, context: MarketContext, level: LiquidityLevel, session: str
    ) -> LiquidityLevel | None:
        """同一個參考時段的另一端（高點對低點）。"""
        suffix = _HIGH if level.label.endswith(_LOW) else _LOW
        label = f"{session}{suffix}"
        return next(
            (
                other
                for other in reversed(context.engine.liquidity_levels())
                if other.label == label and other.time == level.time
            ),
            None,
        )

    def _is_beyond_open(
        self, context: MarketContext, direction: TradeDirection, extreme: float
    ) -> bool:
        """假突破越過了當日的開盤價：做多時極值在開盤價之下，做空時在開盤價之上。"""
        opened = context.engine.open_prices().get(self.params.open_name)
        return opened is not None and (opened.price - extreme) * direction.sign > 0


def _evidence(level: LiquidityLevel, other: LiquidityLevel | None, session: str) -> dict[str, Any]:
    return {
        "session": session,
        "swept": {
            "label": level.label,
            "price": level.price,
            "session_start": level.time.isoformat(),
            "raided_at": level.raided_at.isoformat() if level.raided_at else None,
            "swept_at": level.swept_at.isoformat() if level.swept_at else None,
        },
        "other_end": {"label": other.label, "price": other.price} if other else None,
    }
