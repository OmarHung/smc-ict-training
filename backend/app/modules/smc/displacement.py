"""Displacement（位移）判定：一根明顯強於近期平均的單向 K 線。

所有啟用的條件都必須成立：
1. 實體 >= `min_body_atr` × ATR（ATR 只含這根之前的 K 線）。
2. 實體 / 整根範圍 >= `min_body_ratio`（影線不能太長）。
3. 收盤位置夠接近極端（`min_close_position`，0 表示不檢查）。
4. 成交量 >= `min_volume_ratio` × 近期平均（None 表示不檢查）。
5. 連續同方向的 K 線 >= `min_consecutive` 根（1 表示不檢查）。
6. 實體 >= `min_relative_body` × 之前幾根的平均實體（相對動能；None 表示不檢查）。

另外可以要求「必須留下同方向的 FVG」（`require_fvg`）：那要等下一根 K 線收盤才知道，
由引擎負責延後一根確認。

ATR、平均成交量或平均實體還沒有足夠的資料時，一律判定為「不是 Displacement」，不做猜測。
"""

from app.modules.smc.config import DisplacementConfig
from app.modules.smc.types import Bar, Direction, Displacement


def _ratio(value: float, average: float | None) -> float | None:
    if average is None or average <= 0:
        return None
    return value / average


def detect_displacement(
    bar: Bar,
    atr: float | None,
    average_volume: float | None,
    config: DisplacementConfig,
    *,
    consecutive: int = 1,
    average_body: float | None = None,
) -> Displacement | None:
    """`atr`、`average_volume`、`average_body` 都只能包含這根之前的 K 線。"""
    if atr is None or atr <= 0 or bar.range <= 0 or bar.body <= 0:
        return None

    direction = Direction.BULLISH if bar.is_bullish else Direction.BEARISH
    body_atr = bar.body / atr
    body_ratio = bar.body / bar.range
    distance_from_far_end = bar.close - bar.low if bar.is_bullish else bar.high - bar.close
    close_position = distance_from_far_end / bar.range
    volume_ratio = _ratio(bar.volume, average_volume)
    relative_body = _ratio(bar.body, average_body)

    if body_atr < config.min_body_atr or body_ratio < config.min_body_ratio:
        return None
    if close_position < config.min_close_position:
        return None
    if config.min_volume_ratio is not None and (
        volume_ratio is None or volume_ratio < config.min_volume_ratio
    ):
        return None
    if consecutive < config.min_consecutive:
        return None
    if config.min_relative_body is not None and (
        relative_body is None or relative_body < config.min_relative_body
    ):
        return None

    return Displacement(
        direction=direction,
        time=bar.open_time,
        confirmed_at=bar.close_time,
        body_atr=body_atr,
        body_ratio=body_ratio,
        volume_ratio=volume_ratio,
        consecutive=consecutive,
        relative_body=relative_body,
    )
