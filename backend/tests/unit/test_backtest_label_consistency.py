"""回測與資料集標籤用的是同一套判定規則：用 Setup 所在的時間框架撮合、不計成本時，
回測的每一筆結果必須與標籤完全相同（有沒有成交、哪一根成交、怎麼出場、出場價、幾 R）。

模型是用標籤訓練的；如果回測對同一個 Setup 的結果與標籤不同，模型學到的東西與回測量到的東西
就不是同一件事。這裡用固定種子的隨機走勢與隨機計畫檢查，兩種成交規則、兩個方向都涵蓋。
"""

import random
from collections import Counter

import pytest

from app.modules.backtesting.simulator import SimulationResult, SymbolMarket, simulate
from app.modules.backtesting.types import ExitReason, OrderOutcome
from app.modules.labels.triple_barrier import generate_label
from app.modules.labels.types import (
    LabelConfig,
    LabelOutcome,
    LabelResolution,
    LabelResult,
    TradePlan,
)
from tests.fixtures.backtests import BTC, CONTRACT, make_spec, only_trade, random_signal
from tests.fixtures.bars import random_walk_bars

pytestmark = pytest.mark.unit

SCENARIOS = 400
BAR_COUNT = 80
EXIT_REASONS = {
    LabelOutcome.TP_FIRST: ExitReason.TAKE_PROFIT,
    LabelOutcome.SL_FIRST: ExitReason.STOP_LOSS,
    LabelOutcome.TIME_EXPIRED: ExitReason.TIME_LIMIT,
}
ORDER_OUTCOMES = {
    LabelResolution.NOT_FILLED: OrderOutcome.EXPIRED,
    LabelResolution.TARGET_BEFORE_ENTRY: OrderOutcome.TARGET_BEFORE_ENTRY,
}


def assert_same(label: LabelResult, result: SimulationResult) -> None:
    if label.outcome is LabelOutcome.CANCELLED:
        assert result.trades == ()
        assert result.orders == {ORDER_OUTCOMES[label.resolution].value: 1}
        return
    trade = only_trade(result)
    assert trade.exit_reason is EXIT_REASONS[label.outcome]
    assert trade.entry_time == label.entry_time
    assert trade.exit_time == label.exit_time
    assert trade.exit_price == pytest.approx(label.exit_price)
    assert trade.r_gross == pytest.approx(label.realized_r)
    assert trade.net_pnl == pytest.approx(trade.gross_pnl)


@pytest.mark.parametrize("fill_rule", ["through", "touch"])
def test_backtest_on_the_setup_timeframe_reproduces_the_dataset_label(fill_rule: str) -> None:
    seen: Counter[str] = Counter()
    for seed in range(SCENARIOS):
        generator = random.Random(seed)
        bars = random_walk_bars(BAR_COUNT, seed=seed)
        holding = generator.choice((2, 6, 20))
        signal = random_signal(generator, bars, generator.randint(2, 40))
        setup = signal.setup
        plan = TradePlan(
            direction=setup.direction,
            entry_price=setup.entry_price,
            stop_loss=setup.stop_loss,
            take_profit=setup.take_profit,
            reference_price=setup.reference_price,
            detected_at=setup.detected_at,
            max_entry_bars=(setup.expires_at - setup.detected_at) // setup.timeframe.delta,
            max_holding_bars=holding,
        )
        spec = make_spec(
            execution={"fill_rule": fill_rule, "max_holding_bars": holding},
            decision={"min_risk_reward": 0.1},
        )

        label = generate_label(plan, bars, config=LabelConfig(fill_rule=fill_rule))  # type: ignore[arg-type]
        result = simulate(spec, {BTC: SymbolMarket(CONTRACT, bars)}, [signal])

        assert result.signals == 1, seed
        assert_same(label, result)
        seen[f"{setup.direction.value}:{label.outcome.value}:{label.resolution.value}"] += 1

    # 每一種結果、兩個方向都要出現過，這個檢查才有意義
    outcomes = {key.split(":", 1)[1].split(":")[0] for key in seen}
    assert outcomes == {"tp_first", "sl_first", "time_expired", "cancelled"}
    resolutions = {key.rsplit(":", 1)[1] for key in seen}
    assert {"not_filled", "target_before_entry", "conservative_same_bar"} <= resolutions
    assert {key.split(":")[0] for key in seen} == {"long", "short"}
