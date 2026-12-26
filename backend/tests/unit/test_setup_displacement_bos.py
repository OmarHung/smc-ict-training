"""Displacement BOS 模型：外部結構順勢突破，收盤就進場。"""

from dataclasses import replace

import pytest

from app.core.timeframes import Timeframe
from app.core.trading import TradeDirection
from app.modules.backtesting.config import EntryOrderType, ExecutionConfig
from app.modules.backtesting.simulator import entry_plan
from app.modules.pattern_study.hypotheses import BOS_DISPLACEMENT, find_events
from app.modules.setups.definition_io import builtin_definitions
from app.modules.setups.engine import SetupEngine
from app.modules.setups.types import DetectedSetup, SetupStatus
from app.modules.smc.config import SwingConfig
from app.modules.smc.types import Bar
from tests.fixtures.backtests import CONTRACT
from tests.fixtures.bars import close_time, random_walk_bars
from tests.fixtures.setups import SMALL, Row, detect, make_definition, mirror, only

pytestmark = pytest.mark.unit

MODEL = "displacement_bos"
# 外部結構也用 1/1，手算的情境才不會太長
EXTERNAL = replace(
    SMALL, swing=SwingConfig(internal_left=1, internal_right=1, external_left=1, external_right=1)
)
RALLY: list[Row] = [
    (100.0, 101.0, 99.0, 100.5),
    (100.5, 102.0, 100.0, 101.5),
    (101.5, 103.0, 101.0, 102.5),  # 2：Swing High 103
    (102.5, 102.8, 100.5, 101.0),
    (101.0, 106.0, 100.8, 105.5),  # 4：Displacement，收盤突破 103 → BOS
    (105.5, 106.5, 105.0, 106.0),
]


def found_in(rows: list[Row], **changes: object) -> tuple[int, DetectedSetup]:
    return only(detect(make_definition(MODEL, **changes), rows, config=EXTERNAL))


def test_setup_appears_when_the_break_closes_and_enters_at_that_close() -> None:
    index, setup = found_in(RALLY, stop_loss={"buffer_atr": 1.0})

    assert (index, setup.detected_at) == (4, close_time(4))
    assert setup.direction is TradeDirection.LONG
    assert setup.entry_price == setup.reference_price == 105.5
    assert setup.stop_loss == pytest.approx(105.5 - setup.evidence["atr"])
    assert setup.take_profit == pytest.approx(105.5 + 2 * setup.evidence["atr"])
    assert setup.evidence["bos"]["level"] == 103.0
    assert setup.conditions["break_with_displacement"] is True
    assert setup.conditions["has_prior_trend"] is False


def test_bearish_break_gives_a_short_setup() -> None:
    index, setup = found_in(mirror(RALLY), stop_loss={"buffer_atr": 1.0})

    assert (index, setup.direction) == (4, TradeDirection.SHORT)
    assert setup.stop_loss > setup.entry_price > setup.take_profit


def test_break_without_displacement_is_rejected_by_the_builtin_rules() -> None:
    slow = [*RALLY[:4], (102.9, 106.0, 100.8, 103.1), RALLY[5]]
    index, setup = found_in(
        slow, stop_loss={"buffer_atr": 1.0}, required=["break_with_displacement"]
    )

    assert index in (4, 5)
    assert setup.status is SetupStatus.REJECTED
    assert setup.failed_required == ("break_with_displacement",)


def test_builtin_definition_finds_exactly_the_events_that_were_validated() -> None:
    """策略與型態檢驗必須是同一件事：同樣的 K 線、同樣的方向、停損停利都是 1 ATR。"""
    definition = builtin_definitions()["displacement_bos_4h"]
    bars = random_walk_bars(3_000, seed=5, timeframe=definition.timeframe)
    validated = {
        (bars[event.index].close_time, event.side)
        for event in find_events(bars, lambda _: None)
        if event.hypothesis == BOS_DISPLACEMENT
    }
    engine = SetupEngine("TEST", [definition])
    setups = [setup for bar in bars for setup in engine.on_bar(definition.timeframe, bar).setups]
    valid = [setup for setup in setups if setup.status is SetupStatus.VALID]

    assert len(valid) > 20
    ready = {key for key in validated if key[0] >= bars[14].close_time}
    assert {(item.detected_at, item.direction.sign) for item in valid} == ready
    for setup in valid:
        assert setup.risk == pytest.approx(setup.evidence["atr"])
        assert setup.risk_reward == 1.01


def btc_like_bars(seed: int) -> list[Bar]:
    """隨機走勢放大到 BTC 的價位，並落在 0.1 的價格格線上。"""

    def price(value: float) -> float:
        return round(value * 700.0, 1)

    return [
        replace(
            bar, open=price(bar.open), high=price(bar.high), low=price(bar.low),
            close=price(bar.close),
        )
        for bar in random_walk_bars(3_000, seed=seed, timeframe=Timeframe.H4)
    ]  # fmt: skip


@pytest.mark.parametrize("order", [EntryOrderType.MARKET, EntryOrderType.LIMIT])
def test_rounded_plan_never_falls_below_the_minimum_reward_ratio(order: EntryOrderType) -> None:
    """決策引擎的下限是 1：停利剛好 1 ATR 時，浮點誤差會讓一部分訊號被拒絕。"""
    contract = replace(CONTRACT, tick_size=0.1)
    engine = SetupEngine("TEST", [builtin_definitions()["displacement_bos_4h"]])
    execution = ExecutionConfig(entry_order=order)
    plans = [
        entry_plan(setup, contract, execution)
        for bar in btc_like_bars(seed=8)
        for setup in engine.on_bar(Timeframe.H4, bar).setups
    ]

    assert len(plans) > 20
    assert all(abs(target - entry) / abs(entry - stop) > 1.0 for entry, stop, target in plans)
