"""Triple Barrier 標籤的保守性：與「逐筆價格實際發生的順序」比較。

K 線看不到一根之內的先後，所以標籤可以比實際悲觀，但絕不可以比實際樂觀。
這裡用固定亂數種子產生逐筆價格，每 15 筆組成一根 15 分鐘 K 線；每一筆同時是一根
開高低收都相同的 1 分鐘 K 線（一根只有一個價格，不會有無法分辨先後的情況）。

- 只有 15 分鐘 K 線：標籤說停利先到，實際上一定是停利先到；其餘的結局都與實際相同，
  唯一允許的差別是把實際的停利判得比較差（停損、到期、或還不知道）。
- 加上 1 分鐘 K 線：標籤的結局與實際完全相同。
"""

import random
from collections import Counter
from dataclasses import dataclass

import pytest

from app.core.timeframes import Timeframe
from app.modules.labels.triple_barrier import generate_label
from app.modules.labels.types import LabelConfig, LabelOutcome, TradeDirection, TradePlan
from app.modules.smc.types import Bar
from tests.fixtures.bars import bar_time, make_bar

pytestmark = pytest.mark.unit

TICKS_PER_BAR = 15
# 最長的等待 + 最長的持有是 4 + 5 根；K 線的根數隨機，短的會在結果出來之前就結束
MAX_BAR_COUNT = 9
SCENARIOS = 4000
# 實際是停利時，只有 K 線的標籤可以判成這些比較差的結局
WORSE_THAN_A_WIN = {LabelOutcome.SL_FIRST, LabelOutcome.TIME_EXPIRED, LabelOutcome.INCOMPLETE}


@dataclass(frozen=True, slots=True)
class Scenario:
    plan: TradePlan
    config: LabelConfig
    ticks_by_bar: tuple[tuple[float, ...], ...]

    def bars(self) -> list[Bar]:
        return [
            make_bar(index, ticks[0], max(ticks), min(ticks), ticks[-1])
            for index, ticks in enumerate(self.ticks_by_bar)
        ]

    def minute_bars(self) -> list[Bar]:
        return [
            make_bar(index * TICKS_PER_BAR + offset, tick, tick, tick, tick, timeframe=Timeframe.M1)
            for index, ticks in enumerate(self.ticks_by_bar)
            for offset, tick in enumerate(ticks)
        ]


def random_scenario(generator: random.Random) -> Scenario:
    direction = generator.choice(list(TradeDirection))
    sign = 1.0 if direction is TradeDirection.LONG else -1.0
    risk, reward = generator.choice([0.5, 1.0, 1.5]), generator.choice([0.5, 1.0, 2.0])
    # 價格取到小數一位：會出現「剛好碰到」進場價、停損、停利的情況。
    # 起點有時已經越過進場價（-0.2），有時已經越過停利（停利 +0.5 時的 +0.6）
    price = 100.0 + sign * generator.choice([-0.2, 0.1, 0.3, 0.6])
    plan = TradePlan(
        direction=direction,
        entry_price=100.0,
        stop_loss=100.0 - sign * risk,
        take_profit=100.0 + sign * reward,
        reference_price=price,
        detected_at=bar_time(0),
        max_entry_bars=generator.randint(1, 4),
        max_holding_bars=generator.randint(1, 5),
    )
    volatility = generator.choice([0.05, 0.25])
    ticks_by_bar: list[tuple[float, ...]] = []
    for _ in range(generator.randint(1, MAX_BAR_COUNT)):
        ticks: list[float] = []
        for _ in range(TICKS_PER_BAR):
            price = round(price + generator.gauss(0.0, volatility), 1)
            ticks.append(price)
        ticks_by_bar.append(tuple(ticks))
    config = LabelConfig(fill_rule=generator.choice(["touch", "through"]))
    return Scenario(plan, config, tuple(ticks_by_bar))


def actual_outcome(scenario: Scenario) -> LabelOutcome:
    """逐筆走過價格，得到實際的結局。

    限價單一直掛著，每根 K 線收盤時才檢查要不要取消；成交之後先到哪一邊就是哪一邊。
    停利也是限價單：與進場一樣，`through` 規則下要越過才算到，`touch` 規則下碰到就算；
    停損是觸價單，碰到就出場。
    「還沒成交就先到停利」只在計畫成立時停利還在價格前方才會取消。
    """
    plan = scenario.plan
    sign = 1.0 if plan.direction is TradeDirection.LONG else -1.0
    entry, stop, target = sign * plan.entry_price, sign * plan.stop_loss, sign * plan.take_profit
    fills_on_touch = scenario.config.fill_rule == "touch"

    def at_target(price: float) -> bool:
        return price > target or (fills_on_touch and price == target)

    target_is_ahead = not at_target(sign * plan.reference_price)
    entry_bar: int | None = None
    for number, ticks in enumerate(scenario.ticks_by_bar):
        signed = [sign * tick for tick in ticks]
        for tick in signed:
            if entry_bar is None and (tick < entry or (fills_on_touch and tick == entry)):
                entry_bar = number
            if entry_bar is None:
                continue
            if tick <= stop:
                return LabelOutcome.SL_FIRST
            if at_target(tick):
                return LabelOutcome.TP_FIRST
        ran_away = target_is_ahead and at_target(max(signed))
        if entry_bar is None and (ran_away or number + 1 >= plan.max_entry_bars):
            return LabelOutcome.CANCELLED
        if entry_bar is not None and number - entry_bar >= plan.max_holding_bars:
            return LabelOutcome.TIME_EXPIRED
    return LabelOutcome.INCOMPLETE


@pytest.fixture(scope="module")
def scenarios() -> list[Scenario]:
    generator = random.Random(20261226)
    return [random_scenario(generator) for _ in range(SCENARIOS)]


def test_bar_only_label_is_never_more_optimistic_than_what_actually_happened(
    scenarios: list[Scenario],
) -> None:
    downgraded: Counter[LabelOutcome] = Counter()

    for scenario in scenarios:
        actual = actual_outcome(scenario)
        labelled = generate_label(scenario.plan, scenario.bars(), config=scenario.config).outcome
        if labelled is actual:
            continue
        assert actual is LabelOutcome.TP_FIRST, f"實際是 {actual}，標籤卻是 {labelled}"
        assert labelled in WORSE_THAN_A_WIN
        downgraded[labelled] += 1

    # 保守的判定確實發生過，這個檢查才有意義
    assert set(downgraded) == WORSE_THAN_A_WIN


def test_label_with_single_price_lower_bars_matches_what_actually_happened(
    scenarios: list[Scenario],
) -> None:
    seen: Counter[LabelOutcome] = Counter()

    for scenario in scenarios:
        actual = actual_outcome(scenario)
        labelled = generate_label(
            scenario.plan,
            scenario.bars(),
            lower_bars=scenario.minute_bars(),
            config=scenario.config,
        )
        assert labelled.outcome is actual
        seen[actual] += 1

    assert set(seen) == set(LabelOutcome) - {LabelOutcome.INVALID_SETUP}
    assert min(seen.values()) >= 20  # 每一種結局都有足夠的案例
