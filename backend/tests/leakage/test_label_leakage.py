"""資料洩漏（look-ahead）防護：標籤是唯一可以使用未來 K 線的地方，但能用的範圍有明確的界線。

- 計畫成立（`detected_at`）之前的 K 線不可以影響結果。
- 結果一旦決定（`label_end_time`），之後的 K 線不論怎麼改、有沒有，結果都不可以變。
- 所有時間欄位都不早於 `detected_at`；`label_end_time` 不早於 `exit_time`。

這些是「不論走勢與計畫長什麼樣都必須成立」的性質，所以輸入用固定亂數種子的隨機走勢與隨機計畫：
5 分鐘的隨機走勢每 3 根合併成一根 15 分鐘 K 線（標籤用），5 分鐘 K 線本身當作小週期資料。
"""

import random
from dataclasses import dataclass
from datetime import datetime

import pytest

from app.core.timeframes import Timeframe
from app.modules.labels.triple_barrier import generate_label
from app.modules.labels.types import (
    LabelConfig,
    LabelOutcome,
    LabelResolution,
    LabelResult,
    TradeDirection,
    TradePlan,
)
from app.modules.smc.types import Bar
from tests.fixtures.bars import random_walk_bars

pytestmark = pytest.mark.leakage

LOWER_PER_BAR = 3
BAR_COUNT = 400
PLAN_COUNT = 900
LOWER_DATA = ("none", "complete", "with-missing-bars")


def merge(children: list[Bar]) -> Bar:
    return Bar(
        open_time=children[0].open_time,
        close_time=children[-1].close_time,
        open=children[0].open,
        high=max(child.high for child in children),
        low=min(child.low for child in children),
        close=children[-1].close,
        volume=sum(child.volume for child in children),
    )


def _splice(mine: tuple[Bar, ...], theirs: tuple[Bar, ...], keep: "Keep") -> tuple[Bar, ...]:
    pairs = zip(mine, theirs, strict=True)
    return tuple(own if keep(own) else other for own, other in pairs)


@dataclass(frozen=True, slots=True)
class Series:
    """一段行情：15 分鐘 K 線，以及組成它們的 5 分鐘 K 線。"""

    bars: tuple[Bar, ...]
    lower: tuple[Bar, ...]

    @classmethod
    def random(cls, seed: int) -> "Series":
        lower = random_walk_bars(BAR_COUNT * LOWER_PER_BAR, seed=seed, timeframe=Timeframe.M5)
        bars = [
            merge(lower[start : start + LOWER_PER_BAR])
            for start in range(0, len(lower), LOWER_PER_BAR)
        ]
        return cls(tuple(bars), tuple(lower))

    def spliced(self, other: "Series", *, keep: "Keep") -> "Series":
        """`keep` 選中的 K 線留下，其餘換成 `other` 同一個時間的 K 線。"""
        return Series(
            _splice(self.bars, other.bars, keep),
            _splice(self.lower, other.lower, keep),
        )

    def only(self, keep: "Keep") -> "Series":
        return Series(
            tuple(bar for bar in self.bars if keep(bar)),
            tuple(bar for bar in self.lower if keep(bar)),
        )


class Keep:
    """挑選 K 線的條件：開盤時間在某個時刻之前，或不早於某個時刻。"""

    def __init__(self, *, before: datetime | None = None, since: datetime | None = None) -> None:
        self._before, self._since = before, since

    def __call__(self, bar: Bar) -> bool:
        is_early_enough = self._before is None or bar.open_time < self._before
        is_late_enough = self._since is None or bar.open_time >= self._since
        return is_early_enough and is_late_enough


@dataclass(frozen=True, slots=True)
class Request:
    plan: TradePlan
    config: LabelConfig
    lower_data: str
    missing: frozenset[datetime]

    def label(self, series: Series) -> LabelResult:
        lower: list[Bar] | None = None
        if self.lower_data != "none":
            lower = [bar for bar in series.lower if bar.open_time not in self.missing]
        return generate_label(self.plan, series.bars, lower_bars=lower, config=self.config)


def random_request(generator: random.Random, series: Series) -> Request:
    index = generator.randrange(len(series.bars) - 1)
    reference = series.bars[index].close
    sign = generator.choice([1.0, -1.0])
    # 多單的進場價大多低於現價（等價格回來），偶爾高於現價（下一根開盤就跳空成交）；空單相反
    entry = reference - sign * generator.uniform(-0.2, 1.0)
    risk = generator.uniform(0.15, 1.5)
    plan = TradePlan(
        direction=TradeDirection.LONG if sign > 0 else TradeDirection.SHORT,
        entry_price=entry,
        stop_loss=entry - sign * risk,
        take_profit=entry + sign * risk * generator.uniform(0.3, 3.0),
        reference_price=reference,
        detected_at=series.bars[index].close_time,
        max_entry_bars=generator.randint(1, 6),
        max_holding_bars=generator.randint(1, 12),
    )
    config = LabelConfig(
        fill_rule=generator.choice(["touch", "through"]),
        cost_per_side_pct=generator.choice([0.0, 0.05]),
    )
    lower_data = generator.choice(LOWER_DATA)
    missing: frozenset[datetime] = frozenset()
    if lower_data == "with-missing-bars":
        missing = frozenset(bar.open_time for bar in series.lower if generator.random() < 0.1)
    return Request(plan, config, lower_data, missing)


@pytest.fixture(scope="module")
def series() -> Series:
    return Series.random(seed=31)


@pytest.fixture(scope="module")
def other_series() -> Series:
    """同樣的時間、完全不同的價格：用來替換「不應該被看到」的 K 線。"""
    return Series.random(seed=32)


@pytest.fixture(scope="module")
def requests(series: Series) -> list[Request]:
    generator = random.Random(20261226)
    return [random_request(generator, series) for _ in range(PLAN_COUNT)]


@pytest.fixture(scope="module")
def labelled(series: Series, requests: list[Request]) -> list[tuple[Request, LabelResult]]:
    return [(request, request.label(series)) for request in requests]


class TestFutureBarsCannotChangeADecidedLabel:
    def test_changing_the_bars_after_the_label_end_time_changes_nothing(
        self,
        series: Series,
        other_series: Series,
        labelled: list[tuple[Request, LabelResult]],
    ) -> None:
        checked = 0

        for request, result in labelled:
            if result.label_end_time is None:
                continue
            changed = series.spliced(other_series, keep=Keep(before=result.label_end_time))
            assert request.label(changed) == result
            checked += changed.bars != series.bars  # 未來確實被換掉了

        assert checked > PLAN_COUNT // 2

    def test_removing_the_bars_after_the_label_end_time_changes_nothing(
        self, series: Series, labelled: list[tuple[Request, LabelResult]]
    ) -> None:
        for request, result in labelled:
            if result.label_end_time is None:
                continue
            truncated = series.only(Keep(before=result.label_end_time))
            assert request.label(truncated) == result

    def test_label_is_not_decided_before_its_end_time(
        self, series: Series, labelled: list[tuple[Request, LabelResult]]
    ) -> None:
        # label_end_time 不可以寫得比實際需要的晚：少了最後那一根，結果就還不知道
        for request, result in labelled:
            if result.label_end_time is None:
                continue
            last_open = max(
                bar.open_time for bar in series.bars if bar.open_time < result.label_end_time
            )
            too_short = series.only(Keep(before=last_open))
            assert request.label(too_short).outcome is LabelOutcome.INCOMPLETE


class TestPastBarsCannotChangeTheLabel:
    def test_changing_the_bars_before_the_detection_time_changes_nothing(
        self,
        series: Series,
        other_series: Series,
        labelled: list[tuple[Request, LabelResult]],
    ) -> None:
        for request, result in labelled:
            changed = series.spliced(other_series, keep=Keep(since=request.plan.detected_at))
            assert changed.bars != series.bars
            assert request.label(changed) == result

    def test_removing_the_bars_before_the_detection_time_changes_nothing(
        self, series: Series, labelled: list[tuple[Request, LabelResult]]
    ) -> None:
        for request, result in labelled:
            assert request.label(series.only(Keep(since=request.plan.detected_at))) == result


class TestTimeFields:
    def test_no_time_field_is_earlier_than_the_detection_time(
        self, labelled: list[tuple[Request, LabelResult]]
    ) -> None:
        for request, result in labelled:
            moments = (result.entry_time, result.exit_time, result.label_end_time)
            for moment in moments:
                assert moment is None or moment > request.plan.detected_at

    def test_label_end_time_is_not_earlier_than_the_exit(
        self, labelled: list[tuple[Request, LabelResult]]
    ) -> None:
        for _, result in labelled:
            if result.exit_time is None:
                continue
            assert result.entry_time is not None and result.label_end_time is not None
            assert result.entry_time <= result.exit_time <= result.label_end_time
            assert result.seconds_to_exit is not None and result.seconds_to_exit >= 0

    def test_only_undecided_labels_have_no_end_time(
        self, labelled: list[tuple[Request, LabelResult]]
    ) -> None:
        for _, result in labelled:
            is_undecided = result.outcome is LabelOutcome.INCOMPLETE
            assert (result.label_end_time is None) == is_undecided


class TestTheRandomPlansExerciseEveryPath:
    """上面的性質只有在每一種結局、每一種判定依據都真的出現過時才有意義。"""

    def test_every_outcome_and_resolution_appears(
        self, labelled: list[tuple[Request, LabelResult]]
    ) -> None:
        outcomes = {result.outcome for _, result in labelled}
        resolutions = {result.resolution for _, result in labelled}

        assert outcomes == set(LabelOutcome) - {LabelOutcome.INVALID_SETUP}
        assert resolutions == set(LabelResolution) - {LabelResolution.INVALID_PLAN}

    def test_lower_timeframe_data_is_used_and_also_rejected(
        self, labelled: list[tuple[Request, LabelResult]]
    ) -> None:
        notes = [note for _, result in labelled for note in result.notes]

        assert any("沒有小週期資料" in note for note in notes)
        assert any("沒有完整涵蓋" in note for note in notes)
        assert any("跳空" in note for note in notes)
