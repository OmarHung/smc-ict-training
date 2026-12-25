"""Triple Barrier 標籤：多單與空單必須是同一套規則。

把一組多單案例的價格以 100 為中心鏡射（p → 200 − p，最高與最低互換），方向改成空單，
結果必須完全相同：同樣的結局、同樣的 R、同樣的時間，只有出場價跟著鏡射。
（扣成本後的 R 不在此列：成本與價格成正比，鏡射之後的價格水準不同。）
"""

from dataclasses import dataclass, replace

import pytest

from app.core.timeframes import Timeframe
from app.modules.labels.triple_barrier import generate_label
from app.modules.labels.types import (
    LabelConfig,
    LabelOutcome,
    LabelResult,
    TradeDirection,
    TradePlan,
)
from app.modules.smc.types import Bar
from tests.fixtures.bars import bar_time, make_bar

pytestmark = pytest.mark.unit

Row = tuple[float, float, float, float]
MIRROR_CENTRE = 100.0
LOWER = Timeframe.M5
LOWER_PER_BAR = 3

FILL: Row = (102.0, 103.0, 99.0, 101.0)
QUIET: Row = (101.0, 102.0, 100.5, 101.5)
BOTH: Row = (101.0, 111.0, 94.0, 100.0)


@dataclass(frozen=True, slots=True)
class Case:
    """一個多單案例：15 分鐘 K 線、（選填的）某一根底下的 5 分鐘 K 線、預期的結局。"""

    name: str
    rows: tuple[Row, ...]
    expected: LabelOutcome
    lower_parent: int = 0
    lower_rows: tuple[Row, ...] = ()
    fill_rule: str = "through"
    max_entry_bars: int = 3
    max_holding_bars: int = 4


CASES = [
    Case("target", (FILL, (101.0, 111.0, 100.5, 110.5)), LabelOutcome.TP_FIRST),
    Case("stop", (FILL, (101.0, 102.0, 94.0, 96.0)), LabelOutcome.SL_FIRST),
    Case(
        "time-limit",
        (FILL, (101.0, 104.0, 98.0, 103.0), (103.0, 106.0, 101.0, 105.0)),
        LabelOutcome.TIME_EXPIRED,
        max_holding_bars=2,
    ),
    Case(
        "not-filled",
        ((103.0, 104.0, 101.0, 102.0), (102.0, 105.0, 100.5, 104.0)),
        LabelOutcome.CANCELLED,
        max_entry_bars=2,
    ),
    Case(
        "target-before-entry",
        ((103.0, 104.0, 101.0, 102.0), (102.0, 110.5, 101.5, 109.0)),
        LabelOutcome.CANCELLED,
    ),
    Case("still-open", (FILL, QUIET), LabelOutcome.INCOMPLETE),
    Case(
        "touch-does-not-fill",
        ((102.0, 103.0, 100.0, 101.0),),
        LabelOutcome.CANCELLED,
        max_entry_bars=1,
    ),
    Case(
        "touch-fills",
        ((102.0, 103.0, 100.0, 101.0), (101.0, 111.0, 100.5, 110.5)),
        LabelOutcome.TP_FIRST,
        fill_rule="touch",
    ),
    Case(
        "touching-the-target-is-not-a-win",
        (FILL, (101.0, 110.0, 100.5, 109.0), (109.0, 109.5, 94.0, 96.0)),
        LabelOutcome.SL_FIRST,
    ),
    Case(
        "touching-the-target-wins-under-touch",
        (FILL, (101.0, 110.0, 100.5, 109.0), (109.0, 109.5, 94.0, 96.0)),
        LabelOutcome.TP_FIRST,
        fill_rule="touch",
    ),
    Case("stop-on-entry-bar", ((102.0, 103.0, 94.0, 96.0),), LabelOutcome.SL_FIRST),
    Case(
        "target-on-entry-bar",
        ((104.0, 111.0, 99.0, 103.0), (103.0, 110.5, 102.0, 109.0)),
        LabelOutcome.TP_FIRST,
    ),
    Case("both-sides-no-lower", (FILL, BOTH), LabelOutcome.SL_FIRST),
    Case(
        "both-sides-target-first",
        (FILL, BOTH),
        LabelOutcome.TP_FIRST,
        lower_parent=1,
        lower_rows=(
            (101.0, 111.0, 100.5, 110.5),
            (109.0, 109.5, 94.0, 96.0),
            (96.0, 100.5, 95.5, 100.0),
        ),
    ),
    Case(
        "both-sides-stop-first",
        (FILL, BOTH),
        LabelOutcome.SL_FIRST,
        lower_parent=1,
        lower_rows=(
            (101.0, 102.0, 94.0, 96.0),
            (96.0, 111.0, 95.5, 110.0),
            (110.0, 110.5, 99.0, 100.0),
        ),
    ),
    Case(
        "both-sides-same-lower-bar",
        (FILL, BOTH),
        LabelOutcome.SL_FIRST,
        lower_parent=1,
        lower_rows=(
            (101.0, 111.0, 94.0, 100.0),
            (100.0, 100.5, 99.5, 100.0),
            (100.0, 100.25, 99.75, 100.0),
        ),
    ),
    Case(
        "entry-bar-fill-then-target-then-stop",
        ((102.0, 111.0, 94.0, 96.0),),
        LabelOutcome.TP_FIRST,
        lower_rows=(
            (102.0, 102.5, 99.0, 99.5),
            (99.5, 111.0, 99.25, 110.5),
            (110.5, 110.75, 94.0, 96.0),
        ),
    ),
    Case(
        "entry-bar-target-before-fill",
        ((104.0, 111.0, 99.0, 103.0), (103.0, 104.0, 94.0, 96.0)),
        LabelOutcome.SL_FIRST,
        lower_rows=(
            (104.0, 111.0, 103.5, 110.0),
            (109.0, 109.5, 99.0, 100.0),
            (100.0, 103.5, 99.5, 103.0),
        ),
    ),
    Case("gap-through-stop", (FILL, (93.0, 94.0, 92.0, 93.5)), LabelOutcome.SL_FIRST),
    Case("gap-through-target", (FILL, (112.0, 113.0, 111.0, 112.5)), LabelOutcome.TP_FIRST),
    Case(
        "gap-through-entry",
        ((98.0, 99.0, 97.0, 98.5), (98.5, 111.0, 98.0, 110.0)),
        LabelOutcome.TP_FIRST,
    ),
]


def mirror(price: float) -> float:
    return 2 * MIRROR_CENTRE - price


def mirror_row(row: Row) -> Row:
    open_, high, low, close = row
    return (mirror(open_), mirror(low), mirror(high), mirror(close))


def bars_of(rows: tuple[Row, ...], *, timeframe: Timeframe, first: int = 0) -> list[Bar]:
    return [make_bar(first + offset, *row, timeframe=timeframe) for offset, row in enumerate(rows)]


def label(case: Case, direction: TradeDirection) -> LabelResult:
    is_long = direction is TradeDirection.LONG
    place = (lambda price: price) if is_long else mirror
    rows = case.rows if is_long else tuple(mirror_row(row) for row in case.rows)
    lower_rows = case.lower_rows if is_long else tuple(mirror_row(row) for row in case.lower_rows)
    plan = TradePlan(
        direction=direction,
        entry_price=place(100.0),
        stop_loss=place(95.0),
        take_profit=place(110.0),
        reference_price=place(102.0),
        detected_at=bar_time(0),
        max_entry_bars=case.max_entry_bars,
        max_holding_bars=case.max_holding_bars,
    )
    lower = bars_of(lower_rows, timeframe=LOWER, first=case.lower_parent * LOWER_PER_BAR)
    return generate_label(
        plan,
        bars_of(rows, timeframe=Timeframe.M15),
        lower_bars=lower or None,
        config=LabelConfig(fill_rule=case.fill_rule),  # type: ignore[arg-type]
    )


@pytest.mark.parametrize("case", CASES, ids=lambda case: case.name)
def test_mirrored_short_gets_the_same_label_as_the_long(case: Case) -> None:
    long_result = label(case, TradeDirection.LONG)

    short_result = label(case, TradeDirection.SHORT)

    assert long_result.outcome is case.expected
    mirrored_exit = None if long_result.exit_price is None else mirror(long_result.exit_price)
    assert short_result == replace(long_result, exit_price=mirrored_exit)


def test_the_cases_cover_every_outcome_a_valid_plan_can_have() -> None:
    covered = {case.expected for case in CASES}

    assert covered == set(LabelOutcome) - {LabelOutcome.INVALID_SETUP}
