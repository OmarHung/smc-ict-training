"""Silver Bullet。

核心型態：在指定的時間窗（預設是紐約時間 03:00–04:00、10:00–11:00、14:00–15:00，
以當地時間定義，日光節約時間自動處理）之內形成的 FVG。

- FVG 中間那根 K 線、以及確認它的第三根 K 線，開盤時間都必須在同一段時間窗內。
- 每一段時間窗、每個方向只取第一個（`first_only`，可關閉）。
- 必須在時間窗結束之前成交：Setup 的期限是時間窗的結尾（與 `max_age_bars` 取較早者）。

- 進場區域：那個 FVG。
- 停損依據：形成 FVG 的三根 K 線的極值（做多看最低價、做空看最高價）。
- 結構目標：無。
"""

from dataclasses import dataclass
from datetime import datetime

from app.core.trading import TradeDirection
from app.modules.setups.definition import SetupDefinition
from app.modules.setups.models.base import SetupModel
from app.modules.setups.models.zones import (
    MAX_LOOKBACK,
    created_zones,
    swept_recently,
    zone_evidence,
)
from app.modules.setups.recent import RecentEvents
from app.modules.setups.types import MarketContext, SetupCandidate, trade_direction
from app.modules.smc.sessions import session_window
from app.modules.smc.types import Zone, ZoneKind
from app.modules.smc.windows import Window

_FVG_BARS = 3
MAX_WINDOWS = 10


@dataclass(frozen=True, slots=True)
class SilverBulletParams:
    windows: tuple[str, ...] = ("silver_bullet_london", "silver_bullet_am", "silver_bullet_pm")
    """時間窗的名稱：必須是規則設定（`SmcConfig.session.sessions`）裡定義的時段。"""
    first_only: bool = True
    """每一段時間窗、每個方向只取第一個 FVG。"""
    sweep_lookback: int = 12
    """`after_sweep` 條件：FVG 確認的那根 K 線（含）往回幾根之內，有沒有掃過反方向的流動性。"""

    def __post_init__(self) -> None:
        if not 1 <= len(self.windows) <= MAX_WINDOWS:
            raise ValueError(f"windows 必須有 1 到 {MAX_WINDOWS} 個")
        if not 1 <= self.sweep_lookback <= MAX_LOOKBACK:
            raise ValueError(f"sweep_lookback 必須介於 1 與 {MAX_LOOKBACK}")


class SilverBullet(SetupModel):
    name = "silver_bullet"
    conditions = frozenset({"fvg_with_displacement", "after_sweep"})
    params_type = SilverBulletParams

    def __init__(self, definition: SetupDefinition) -> None:
        super().__init__(definition)
        self._recent = RecentEvents()
        # 每個方向最近一次取用的是哪一段時間窗（以開始時間識別）
        self._taken: dict[TradeDirection, datetime] = {}

    def session_names(self) -> tuple[str, ...]:
        return self.params.windows

    def on_bar(self, context: MarketContext) -> list[SetupCandidate]:
        self._recent.observe(context)
        gaps = created_zones(context, ZoneKind.FVG)
        window = self._window(context) if gaps else None
        if window is None:
            return []
        found = [self._candidate(context, gap, window) for gap in gaps]
        return [candidate for candidate in found if candidate is not None]

    def _window(self, context: MarketContext) -> tuple[str, Window] | None:
        """確認 FVG 的那根 K 線開盤時，正在進行的時間窗。"""
        for definition in context.engine.config.session.sessions:
            if definition.name not in self.params.windows:
                continue
            window = session_window(definition, context.bar.open_time)
            if window is not None:
                return definition.name, window
        return None

    def _candidate(
        self, context: MarketContext, gap: Zone, found: tuple[str, Window]
    ) -> SetupCandidate | None:
        name, window = found
        direction = trade_direction(gap.direction)
        if gap.time < window.start:
            return None  # 位移的那根 K 線在時間窗開始之前
        if self.params.first_only and self._taken.get(direction) == window.start:
            return None
        self._taken[direction] = window.start
        bars = context.engine.recent_bars(_FVG_BARS)
        is_long = direction is TradeDirection.LONG
        lookback = self.params.sweep_lookback
        return SetupCandidate(
            direction=direction,
            anchor=f"fvg:{gap.time.isoformat()}",
            entry_low=gap.bottom,
            entry_high=gap.top,
            stop_anchor=min(bar.low for bar in bars) if is_long else max(bar.high for bar in bars),
            expires_at=window.end,
            conditions={
                "fvg_with_displacement": bool(gap.with_displacement),
                "after_sweep": swept_recently(self._recent, context, direction, lookback),
            },
            evidence={
                "fvg": zone_evidence(gap),
                "window": {
                    "name": name,
                    "start": window.start.isoformat(),
                    "end": window.end.isoformat(),
                },
            },
        )
