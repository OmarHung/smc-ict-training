"""資料集測試共用的樣本：直接建立 Setup、特徵與標籤，不經過規則引擎。

組裝（篩選、切分、權重、統計、品質檢查）只看樣本的時間與結果，所以用手寫的樣本測試：
每一筆的成立時間、標籤結束時間與結果都是明確指定的，預期的結果可以用手算。
"""

from datetime import datetime, timedelta
from types import MappingProxyType
from typing import Any

from app.core.timeframes import Timeframe
from app.core.trading import TradeDirection
from app.modules.datasets.builder import Sample, SymbolBuild
from app.modules.datasets.recipe import DatasetRecipe
from app.modules.datasets.recipe_io import recipe_from_dict
from app.modules.datasets.regime import Regime, TrendRegime, VolatilityRegime
from app.modules.features.extractor import Features
from app.modules.labels.types import LabelOutcome, LabelResolution, LabelResult
from app.modules.setups.types import DetectedSetup, SetupStatus, make_setup_id
from tests.fixtures.bars import BAR_START

BTC, ETH = "BTC-USDT-SWAP", "ETH-USDT-SWAP"
DEFINITION = "sweep_mss_fvg_15m"
OTHER_DEFINITION = "order_block_retest_1h"
TRADED = (LabelOutcome.TP_FIRST, LabelOutcome.SL_FIRST, LabelOutcome.TIME_EXPIRED)
UNKNOWN = (LabelOutcome.INCOMPLETE, LabelOutcome.INVALID_SETUP)
REALIZED_R = {
    LabelOutcome.TP_FIRST: 2.0,
    LabelOutcome.SL_FIRST: -1.0,
    LabelOutcome.TIME_EXPIRED: 0.5,
}
COST_R = 0.25
FUNDING_STARTS_AT = 10
BULL_NORMAL = Regime(TrendRegime.BULL, VolatilityRegime.NORMAL, 0.6, 1.0)


def at(hours: float) -> datetime:
    """測試起點（2026-03-02 00:00 UTC）之後第幾個小時。"""
    return BAR_START + timedelta(hours=hours)


def recipe(**changes: Any) -> DatasetRecipe:
    base: dict[str, Any] = {
        "exchange": "okx",
        "symbols": [BTC, ETH],
        "start": "2026-03-01T00:00:00Z",
        "end": "2026-06-01T00:00:00Z",
        "definitions": [DEFINITION],
        "split": {"embargo_hours": 0},
    }
    return recipe_from_dict({**base, **changes})


def make_setup(
    hours: float,
    *,
    symbol: str = BTC,
    direction: TradeDirection = TradeDirection.LONG,
    status: SetupStatus = SetupStatus.VALID,
    definition: str = DEFINITION,
) -> DetectedSetup:
    """在第 `hours` 個小時成立的 Setup：進場 100、停損 95、停利 110（空單是它的鏡射）。"""
    sign = direction.sign
    failed = ("htf_bias_aligned",) if status is SetupStatus.REJECTED else ()
    hit = ("stop_too_wide",) if status is SetupStatus.EXCLUDED else ()
    return DetectedSetup(
        setup_id=make_setup_id(
            definition=definition,
            definition_version="1",
            symbol=symbol,
            timeframe=Timeframe.M15,
            direction=direction,
            anchor=f"test:{hours}",
        ),
        definition=definition,
        definition_version="1",
        model="sweep_mss_fvg",
        symbol=symbol,
        timeframe=Timeframe.M15,
        direction=direction,
        status=status,
        detected_at=at(hours),
        expires_at=at(hours) + timedelta(hours=5),
        entry_low=100.0 - sign * 0.5,
        entry_high=100.0 + sign * 0.5,
        entry_price=100.0,
        stop_loss=100.0 - sign * 5.0,
        take_profit=100.0 + sign * 10.0,
        reference_price=100.0 + sign * 2.0,
        risk_reward=2.0,
        htf_bias="bullish",
        conditions=MappingProxyType({"htf_bias_aligned": not failed, "stop_too_wide": bool(hit)}),
        failed_required=failed,
        hit_exclusions=hit,
        optional_met=(),
        evidence=MappingProxyType({"anchor": f"test:{hours}"}),
    )


def make_label(
    hours: float, *, outcome: LabelOutcome = LabelOutcome.TP_FIRST, lasts: float = 1.0
) -> LabelResult:
    """在第 `hours` 個小時成立、`lasts` 個小時之後知道結果的標籤。"""
    is_traded = outcome in TRADED
    end = None if outcome in UNKNOWN else at(hours + lasts)
    realized = REALIZED_R.get(outcome)
    return LabelResult(
        outcome=outcome,
        is_win=(outcome is LabelOutcome.TP_FIRST) if is_traded else None,
        entry_time=at(hours + 0.25) if is_traded else None,
        exit_time=end if is_traded else None,
        exit_price=(100.0 + 5.0 * realized) if realized is not None else None,
        realized_r=realized,
        realized_r_net=(realized - COST_R) if realized is not None else None,
        mfe_r=max(realized, 0.0) if realized is not None else None,
        mae_r=max(-realized, 0.0) if realized is not None else None,
        bars_to_entry=1 if is_traded else None,
        bars_held=3 if is_traded else None,
        seconds_to_exit=(lasts - 0.25) * 3600 if is_traded else None,
        label_end_time=end,
        resolution=LabelResolution.BAR if is_traded else LabelResolution.NOT_FILLED,
        notes=(),
    )


def make_features(hours: float, direction: TradeDirection) -> Features:
    """三個特徵；`funding_rate` 在前 10 個小時還沒有資料（None）。"""
    return {
        "is_long": 1.0 if direction is TradeDirection.LONG else 0.0,
        "risk_atr": 1.0 + hours / 100,
        "funding_rate": 0.0001 if hours >= FUNDING_STARTS_AT else None,
    }


def make_sample(
    hours: float,
    *,
    symbol: str = BTC,
    outcome: LabelOutcome = LabelOutcome.TP_FIRST,
    lasts: float = 1.0,
    direction: TradeDirection = TradeDirection.LONG,
    status: SetupStatus = SetupStatus.VALID,
    sessions: tuple[str, ...] = ("london",),
    regime: Regime = BULL_NORMAL,
    definition: str = DEFINITION,
) -> Sample:
    setup = make_setup(
        hours, symbol=symbol, direction=direction, status=status, definition=definition
    )
    if status is not SetupStatus.VALID:
        return Sample(setup, sessions, regime, None, None)
    features = make_features(hours, direction)
    return Sample(
        setup, sessions, regime, features, make_label(hours, outcome=outcome, lasts=lasts)
    )


def make_build(symbol: str, samples: list[Sample]) -> SymbolBuild:
    ordered = sorted(samples, key=lambda item: (item.setup.detected_at, item.setup.setup_id))
    return SymbolBuild(symbol, tuple(ordered), MappingProxyType({Timeframe.M15: 1000}))


def alternating(count: int, *, symbol: str = BTC, every: float = 2.0) -> list[Sample]:
    """`count` 筆互不重疊的樣本（每 `every` 小時一筆、1 小時後有結果），停利與停損交替出現。"""
    outcomes = (LabelOutcome.TP_FIRST, LabelOutcome.SL_FIRST)
    return [
        make_sample(index * every, symbol=symbol, outcome=outcomes[index % 2])
        for index in range(count)
    ]
