"""把模型提出的候選變成完整的 Setup：套用進場、停損、停利規則，再分別評估三種條件。

三種條件各自判斷、各自記錄，不合併成一個分數：
排除條件有任何一項成立 → `excluded`；否則必要條件有任何一項不成立 → `rejected`；否則 `valid`。
加分條件只記錄成立了哪些，不影響結果。
"""

import math
from datetime import datetime

from app.core.trading import TradeDirection
from app.modules.setups.definition import SetupDefinition
from app.modules.setups.types import (
    DetectedSetup,
    MarketContext,
    SetupCandidate,
    SetupStatus,
    make_setup_id,
    market_direction,
    target_side,
)
from app.modules.smc.multi_timeframe import combine_bias
from app.modules.smc.premium_discount import PriceZone, price_zone
from app.modules.smc.types import Scope

_FAVOURABLE_ZONE = {
    TradeDirection.LONG: PriceZone.DISCOUNT,
    TradeDirection.SHORT: PriceZone.PREMIUM,
}


def htf_bias(definition: SetupDefinition, context: MarketContext) -> str | None:
    """`bias_timeframes` 的外部結構趨勢：全部一致才有方向，否則是 neutral；沒有設定時為 None。"""
    if not definition.bias_timeframes:
        return None
    trends = [
        context.engines[timeframe].trend(Scope.EXTERNAL) for timeframe in definition.bias_timeframes
    ]
    return combine_bias(trends)


def _entry_price(candidate: SetupCandidate, level: float) -> float:
    size = candidate.entry_high - candidate.entry_low
    if candidate.direction is TradeDirection.LONG:
        return candidate.entry_high - level * size  # 價格由上往下回到區域：近端是上緣
    return candidate.entry_low + level * size


def _nearest_liquidity(
    context: MarketContext, direction: TradeDirection, entry: float
) -> float | None:
    side = target_side(direction)
    beyond = [
        level.price
        for level in context.engine.intact_liquidity()
        if level.side is side and (level.price - entry) * direction.sign > 0
    ]
    return min(beyond, key=lambda price: abs(price - entry)) if beyond else None


def _target(
    definition: SetupDefinition,
    candidate: SetupCandidate,
    context: MarketContext,
    entry: float,
    risk: float,
) -> tuple[float, float, str]:
    """（停利價, 報酬風險比, 來源）。找不到指定的目標時退回固定的風險倍數，並在來源註明。

    固定倍數的報酬風險比就是那個倍數本身：停利價是「進場價 ± 風險 × 倍數」算出來的，
    再反推回去會有浮點誤差（1.4999999999999978），拿它跟門檻比較會隨價格的小數位任意拒絕 Setup。
    """
    rule = definition.take_profit
    sign = candidate.direction.sign
    by_multiple = entry + sign * risk * rule.risk_multiple
    if rule.mode == "risk_multiple":
        return by_multiple, rule.risk_multiple, "risk_multiple"
    if rule.mode == "structure":
        found = candidate.target
    else:
        found = _nearest_liquidity(context, candidate.direction, entry)
    if found is None or (found - entry) * sign <= 0:
        return by_multiple, rule.risk_multiple, f"{rule.mode}_unavailable"
    return found, (found - entry) * sign / risk, rule.mode


def _generic_conditions(
    definition: SetupDefinition,
    context: MarketContext,
    direction: TradeDirection,
    *,
    entry: float,
    risk: float,
    risk_reward: float,
    atr: float | None,
    bias: str | None,
) -> dict[str, bool]:
    dealing_range = context.engine.dealing_range
    conditions = {
        "risk_reward_ok": risk_reward >= definition.min_risk_reward,
        "favourable_price_zone": dealing_range is not None
        and price_zone(dealing_range, entry) is _FAVOURABLE_ZONE[direction],
        # 做多的限價單要掛在現價之下：收盤價已經在進場價（含）以下，就不是「等價格回來」了
        "entry_already_passed": (context.bar.close - entry) * direction.sign <= 0,
    }
    if definition.bias_timeframes:
        market = market_direction(direction)
        conditions["htf_bias_aligned"] = bias == market.value
        conditions["htf_bias_opposed"] = bias == market.opposite.value
    if definition.sessions:
        active = context.engine.active_sessions(context.now)
        conditions["in_session"] = any(name in active for name in definition.sessions)
    if definition.max_risk_atr is not None and atr is not None:
        conditions["stop_too_wide"] = risk > definition.max_risk_atr * atr
    if definition.min_risk_atr is not None and atr is not None:
        conditions["stop_too_tight"] = risk < definition.min_risk_atr * atr
    return conditions


def _needs_atr(definition: SetupDefinition) -> bool:
    return (
        definition.stop_loss.buffer_atr > 0
        or definition.max_risk_atr is not None
        or definition.min_risk_atr is not None
    )


def _expiry(
    definition: SetupDefinition, candidate: SetupCandidate, detected_at: datetime
) -> datetime:
    by_age = detected_at + definition.max_age_bars * definition.timeframe.delta
    if candidate.expires_at is None:
        return by_age
    return min(by_age, candidate.expires_at)


def _status(
    definition: SetupDefinition, conditions: dict[str, bool]
) -> tuple[SetupStatus, tuple[str, ...], tuple[str, ...], tuple[str, ...]]:
    missing = [name for name in definition.all_conditions if name not in conditions]
    if missing:
        raise KeyError(f"模型 {definition.model} 沒有提供條件 {', '.join(missing)} 的結果")
    failed = tuple(name for name in definition.required if not conditions[name])
    hit = tuple(name for name in definition.exclusions if conditions[name])
    met = tuple(name for name in definition.optional if conditions[name])
    if hit:
        return SetupStatus.EXCLUDED, failed, hit, met
    if failed:
        return SetupStatus.REJECTED, failed, hit, met
    return SetupStatus.VALID, failed, hit, met


def build_setup(
    definition: SetupDefinition, candidate: SetupCandidate, context: MarketContext
) -> DetectedSetup | None:
    """候選 → Setup。無法形成合理的交易計畫時（方向不在定義內、ATR 還沒有資料、
    停損不在進場價的另一側、任何一個價位不是有限的正數、已經沒有時間成交）回傳 None。"""
    direction = candidate.direction
    atr = context.engine.atr
    if direction not in definition.directions or (_needs_atr(definition) and atr is None):
        return None
    expires_at = _expiry(definition, candidate, context.now)
    if expires_at <= context.now:
        return None

    entry = _entry_price(candidate, definition.entry.level)
    rule = definition.stop_loss
    buffer = rule.buffer_atr * (atr or 0.0) + abs(candidate.stop_anchor) * rule.buffer_pct / 100
    stop = candidate.stop_anchor - direction.sign * buffer
    risk = (entry - stop) * direction.sign
    prices = (candidate.entry_low, candidate.entry_high, entry, stop)
    if risk <= 0 or not all(math.isfinite(price) and price > 0 for price in prices):
        return None

    target, risk_reward, target_source = _target(definition, candidate, context, entry, risk)
    if not (math.isfinite(target) and target > 0):
        return None  # 空單的目標算出來是負的（風險倍數太大）：不是可以成交的價格
    bias = htf_bias(definition, context)
    conditions = {
        **_generic_conditions(
            definition,
            context,
            direction,
            entry=entry,
            risk=risk,
            risk_reward=risk_reward,
            atr=atr,
            bias=bias,
        ),
        **candidate.conditions,
    }
    status, failed, hit, met = _status(definition, conditions)
    return DetectedSetup(
        setup_id=make_setup_id(
            definition=definition.name,
            definition_version=definition.version,
            symbol=context.symbol,
            timeframe=context.timeframe,
            direction=direction,
            anchor=candidate.anchor,
        ),
        definition=definition.name,
        definition_version=definition.version,
        model=definition.model,
        symbol=context.symbol,
        timeframe=context.timeframe,
        direction=direction,
        status=status,
        detected_at=context.now,
        expires_at=expires_at,
        entry_low=candidate.entry_low,
        entry_high=candidate.entry_high,
        entry_price=entry,
        stop_loss=stop,
        take_profit=target,
        reference_price=context.bar.close,
        risk_reward=risk_reward,
        htf_bias=bias,
        conditions=conditions,
        failed_required=failed,
        hit_exclusions=hit,
        optional_met=met,
        evidence={
            **candidate.evidence,
            "anchor": candidate.anchor,
            "stop_anchor": candidate.stop_anchor,
            "target_source": target_source,
            "atr": atr,
        },
    )
