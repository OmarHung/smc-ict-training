"""Displacement BOS：外部結構順勢突破，而且伴隨 Displacement。

核心型態：外部結構出現 BOS。突破那根 K 線收盤時型態成立，**以收盤價附近立刻進場**，不等回測。

- 進場區域：收盤價（上下緣相同）。
- 停損依據：收盤價；實際距離由 `stop_loss.buffer_atr` 決定（ATR 的倍數）。
- 結構目標：無。

依據是型態原理檢驗（`docs/concepts/PATTERN_VALIDATION.md` 第二輪）：4H 的這個型態，
先往突破方向走 1 ATR 的比例高於隨機時刻。所以停損與停利都用 ATR 的倍數，與檢驗的方式一致。
"""

from app.modules.setups.models.base import SetupModel
from app.modules.setups.types import MarketContext, SetupCandidate, trade_direction
from app.modules.smc.types import BreakKind, Scope, StructureBreak


def _external_bos(context: MarketContext) -> list[StructureBreak]:
    return [
        event.subject
        for event in context.events
        if isinstance(event.subject, StructureBreak)
        and event.subject.kind is BreakKind.BOS
        and event.subject.scope is Scope.EXTERNAL
    ]


class DisplacementBos(SetupModel):
    name = "displacement_bos"
    conditions = frozenset({"break_with_displacement", "after_sweep", "has_prior_trend"})

    def on_bar(self, context: MarketContext) -> list[SetupCandidate]:
        return [self._candidate(context, found) for found in _external_bos(context)]

    @staticmethod
    def _candidate(context: MarketContext, found: StructureBreak) -> SetupCandidate:
        close = context.bar.close
        return SetupCandidate(
            direction=trade_direction(found.direction),
            anchor=f"bos:{found.time.isoformat()}",
            entry_low=close,
            entry_high=close,
            stop_anchor=close,
            conditions={
                "break_with_displacement": found.with_displacement,
                "after_sweep": found.after_sweep,
                "has_prior_trend": found.trend_before is not None,
            },
            evidence={
                "bos": {
                    "time": found.time.isoformat(),
                    "level": found.level,
                    "level_time": found.level_time.isoformat(),
                    "confirmed_at": found.confirmed_at.isoformat(),
                }
            },
        )
