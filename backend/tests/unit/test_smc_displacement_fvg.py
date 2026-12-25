"""滾動指標、Displacement、FVG 與價格區域生命週期的測試。"""

import pytest

from app.modules.smc.config import DisplacementConfig, FvgConfig
from app.modules.smc.displacement import detect_displacement
from app.modules.smc.fvg import find_fvg
from app.modules.smc.indicators import RollingAtr, RollingMean
from app.modules.smc.types import Direction, EventType, Zone, ZoneKind, ZoneStatus
from app.modules.smc.zones import ZoneBook, ZoneRules
from tests.fixtures.bars import bar_time, close_time, make_bar

pytestmark = pytest.mark.unit


class TestRollingIndicators:
    def test_mean_is_unavailable_until_the_window_is_full(self) -> None:
        mean = RollingMean(3)
        mean.push(1)
        mean.push(2)

        assert mean.value is None

    def test_mean_covers_only_the_most_recent_values(self) -> None:
        mean = RollingMean(3)
        for value in (1, 2, 3, 10):
            mean.push(value)

        assert mean.value == pytest.approx(5.0)

    def test_atr_uses_true_range_including_gaps_from_the_previous_close(self) -> None:
        atr = RollingAtr(2)
        atr.push(make_bar(0, 10, 11, 9, 10))  # TR = 2
        atr.push(make_bar(1, 14, 15, 13, 14))  # 跳空：TR = max(2, |15-10|, |13-10|) = 5

        assert atr.value == pytest.approx(3.5)


class TestDisplacement:
    CONFIG = DisplacementConfig(min_body_atr=1.5, min_body_ratio=0.6)

    def test_large_full_bodied_candle_is_a_displacement(self) -> None:
        bar = make_bar(5, 100, 103.2, 99.9, 103)  # 實體 3、範圍 3.3

        found = detect_displacement(bar, atr=1.0, average_volume=None, config=self.CONFIG)

        assert found is not None
        assert found.direction is Direction.BULLISH
        assert found.body_atr == pytest.approx(3.0)
        assert found.body_ratio == pytest.approx(3 / 3.3)
        assert (found.time, found.confirmed_at) == (bar_time(5), close_time(5))

    def test_bearish_candle_gives_a_bearish_displacement(self) -> None:
        bar = make_bar(0, 103, 103.1, 99.8, 100)

        found = detect_displacement(bar, atr=1.0, average_volume=None, config=self.CONFIG)

        assert found is not None and found.direction is Direction.BEARISH

    def test_body_smaller_than_the_atr_multiple_is_rejected(self) -> None:
        bar = make_bar(0, 100, 101.3, 99.9, 101.2)  # 實體 1.2 < 1.5 × ATR

        assert detect_displacement(bar, 1.0, None, self.CONFIG) is None

    def test_candle_with_long_wicks_is_rejected(self) -> None:
        bar = make_bar(0, 100, 106, 98, 102)  # 實體 2、範圍 8 → 0.25

        assert detect_displacement(bar, 1.0, None, self.CONFIG) is None

    def test_nothing_is_reported_while_the_atr_is_still_warming_up(self) -> None:
        bar = make_bar(0, 100, 103.2, 99.9, 103)

        assert detect_displacement(bar, None, None, self.CONFIG) is None

    def test_close_position_requirement(self) -> None:
        config = DisplacementConfig(min_body_atr=1.5, min_body_ratio=0.6, min_close_position=0.9)
        closes_near_high = make_bar(0, 100, 103.2, 99.9, 103)  # (103-99.9)/3.3 = 0.94
        closes_off_high = make_bar(0, 100, 104, 99.9, 103)  # (103-99.9)/4.1 = 0.76

        assert detect_displacement(closes_near_high, 1.0, None, config) is not None
        assert detect_displacement(closes_off_high, 1.0, None, config) is None

    def test_volume_requirement(self) -> None:
        config = DisplacementConfig(min_body_atr=1.5, min_body_ratio=0.6, min_volume_ratio=2.0)
        bar = make_bar(0, 100, 103.2, 99.9, 103, volume=300)

        confirmed = detect_displacement(bar, 1.0, 100.0, config)

        assert confirmed is not None and confirmed.volume_ratio == pytest.approx(3.0)
        assert detect_displacement(bar, 1.0, 200.0, config) is None  # 只有 1.5 倍
        assert detect_displacement(bar, 1.0, None, config) is None  # 平均量尚無資料，無法確認

    def test_consecutive_candles_requirement(self) -> None:
        config = DisplacementConfig(min_body_atr=1.5, min_body_ratio=0.6, min_consecutive=2)
        bar = make_bar(0, 100, 103.2, 99.9, 103)

        confirmed = detect_displacement(bar, 1.0, None, config, consecutive=2)

        assert confirmed is not None and confirmed.consecutive == 2
        assert detect_displacement(bar, 1.0, None, config, consecutive=1) is None

    def test_relative_momentum_requirement(self) -> None:
        # 實體必須是「之前幾根 K 線平均實體」的 2 倍以上
        config = DisplacementConfig(min_body_atr=1.5, min_body_ratio=0.6, min_relative_body=2.0)
        bar = make_bar(0, 100, 103.2, 99.9, 103)  # 實體 3

        confirmed = detect_displacement(bar, 1.0, None, config, average_body=1.0)

        assert confirmed is not None and confirmed.relative_body == pytest.approx(3.0)
        assert detect_displacement(bar, 1.0, None, config, average_body=2.0) is None  # 只有 1.5 倍
        assert detect_displacement(bar, 1.0, None, config, average_body=None) is None

    def test_relative_body_is_recorded_even_when_it_is_not_required(self) -> None:
        bar = make_bar(0, 100, 103.2, 99.9, 103)

        found = detect_displacement(bar, 1.0, None, self.CONFIG, consecutive=3, average_body=1.5)

        assert found is not None
        assert (found.consecutive, found.relative_body) == (3, pytest.approx(2.0))

    @pytest.mark.parametrize(
        "options", [{"min_consecutive": 0}, {"min_relative_body": 0.0}, {"momentum_period": 0}]
    )
    def test_invalid_options_are_rejected(self, options: dict[str, float]) -> None:
        with pytest.raises(ValueError):
            DisplacementConfig(**options)  # type: ignore[arg-type]


class TestFindFvg:
    CONFIG = FvgConfig()

    def test_bullish_gap_between_first_high_and_third_low(self) -> None:
        first = make_bar(0, 9, 10, 8.5, 9.8)
        middle = make_bar(1, 9.8, 12, 9.7, 11.8)
        last = make_bar(2, 11.8, 12.5, 11, 12.2)

        assert find_fvg(first, middle, last, None, self.CONFIG) == (Direction.BULLISH, 11, 10)

    def test_bearish_gap_between_first_low_and_third_high(self) -> None:
        first = make_bar(0, 12, 12.5, 11, 11.2)
        middle = make_bar(1, 11.2, 11.3, 9, 9.2)
        last = make_bar(2, 9.2, 10, 8.5, 8.8)

        assert find_fvg(first, middle, last, None, self.CONFIG) == (Direction.BEARISH, 11, 10)

    def test_overlapping_wicks_leave_no_gap(self) -> None:
        first = make_bar(0, 9, 10, 8.5, 9.8)
        middle = make_bar(1, 9.8, 12, 9.7, 11.8)
        last = make_bar(2, 11.8, 12.5, 10, 12.2)  # 低點 10 剛好碰到第一根高點

        assert find_fvg(first, middle, last, None, self.CONFIG) is None

    def test_minimum_size_filters(self) -> None:
        first = make_bar(0, 9, 10, 8.5, 9.8)
        middle = make_bar(1, 9.8, 12, 9.7, 11.8)
        last = make_bar(2, 11.8, 12.5, 11, 12.2)  # 缺口 1.0；占中間收盤價 8.47%

        assert find_fvg(first, middle, last, 2.0, FvgConfig(min_size_atr=0.4)) is not None
        assert find_fvg(first, middle, last, 2.0, FvgConfig(min_size_atr=0.6)) is None
        assert find_fvg(first, middle, last, None, FvgConfig(min_size_atr=0.4)) is None
        assert find_fvg(first, middle, last, None, FvgConfig(min_size_pct=8.0)) is not None
        assert find_fvg(first, middle, last, None, FvgConfig(min_size_pct=9.0)) is None


def book(**rules: object) -> ZoneBook:
    fvg_rules = ZoneRules(flips_to=ZoneKind.INVERSE_FVG, **rules)  # type: ignore[arg-type]
    return ZoneBook({ZoneKind.FVG: fvg_rules, ZoneKind.INVERSE_FVG: ZoneRules()})


def add_bullish(zones: ZoneBook, top: float = 11, bottom: float = 10) -> Zone:
    """在第 2 根 K 線收盤時建立的多方區域 [bottom, top]。"""
    event = zones.add(
        ZoneKind.FVG, Direction.BULLISH, top, bottom, time=bar_time(1), created_at=close_time(2)
    )
    assert isinstance(event.subject, Zone)
    return event.subject


class TestZoneLifecycle:
    def test_new_zone_is_active_and_untouched(self) -> None:
        zone = add_bullish(book())

        assert (zone.status, zone.fill_ratio) == (ZoneStatus.ACTIVE, 0.0)
        assert (zone.midpoint, zone.size) == (10.5, 1)

    def test_price_staying_above_a_bullish_zone_does_not_touch_it(self) -> None:
        zones = book()
        add_bullish(zones)

        events = zones.update(make_bar(3, 12, 12.5, 11.2, 12.3))

        assert events == []
        assert zones.get(1).status is ZoneStatus.ACTIVE

    def test_price_entering_the_zone_mitigates_it_and_records_the_depth(self) -> None:
        zones = book()
        add_bullish(zones)

        events = zones.update(make_bar(3, 12, 12.2, 10.6, 11.5))

        assert [event.type for event in events] == [EventType.ZONE_MITIGATED]
        zone = zones.get(1)
        assert zone.status is ZoneStatus.MITIGATED
        assert zone.fill_ratio == pytest.approx(0.4)
        assert zone.mitigated_at == close_time(3)

    @pytest.mark.parametrize(
        ("mode", "low", "mitigated"),
        [
            ("touch", 11.0, True),
            ("midpoint", 10.6, False),
            ("midpoint", 10.5, True),
            ("full", 10.2, False),
            ("full", 10.0, True),
        ],
    )
    def test_mitigation_depth_is_configurable(self, mode: str, low: float, mitigated: bool) -> None:
        zones = book(mitigation=mode)
        add_bullish(zones)

        zones.update(make_bar(3, 12, 12.2, low, 11.5))

        assert (zones.get(1).status is ZoneStatus.MITIGATED) is mitigated

    def test_fill_ratio_only_increases(self) -> None:
        zones = book()
        add_bullish(zones)

        zones.update(make_bar(3, 12, 12.2, 10.3, 11.5))  # 深入 0.7
        zones.update(make_bar(4, 11.5, 12, 10.8, 11.8))  # 只深入 0.2

        assert zones.get(1).fill_ratio == pytest.approx(0.7)

    def test_mitigation_is_reported_only_once(self) -> None:
        zones = book()
        add_bullish(zones)
        zones.update(make_bar(3, 12, 12.2, 10.6, 11.5))

        events = zones.update(make_bar(4, 11.5, 12, 10.4, 11.8))

        assert events == []
        assert zones.get(1).mitigated_at == close_time(3)

    def test_close_beyond_the_far_edge_invalidates_and_flips_the_zone(self) -> None:
        zones = book()
        add_bullish(zones)

        events = zones.update(make_bar(3, 11.5, 11.6, 9.5, 9.8))

        assert [event.type for event in events] == [
            EventType.ZONE_MITIGATED,
            EventType.ZONE_INVALIDATED,
            EventType.ZONE_CREATED,
        ]
        original, inverse = zones.zones()
        assert original.status is ZoneStatus.INVALIDATED
        assert original.invalidated_at == close_time(3)
        assert original.fill_ratio == 1.0
        assert (inverse.kind, inverse.direction) == (ZoneKind.INVERSE_FVG, Direction.BEARISH)
        assert (inverse.top, inverse.bottom, inverse.origin_zone_id) == (11, 10, 1)
        assert inverse.created_at == close_time(3)

    def test_wick_through_the_zone_does_not_invalidate_in_close_mode(self) -> None:
        zones = book(invalidation="close")
        add_bullish(zones)

        zones.update(make_bar(3, 11.5, 11.6, 9.5, 10.4))  # 影線到 9.5，收盤 10.4 仍在區域內

        assert zones.get(1).status is ZoneStatus.MITIGATED

    def test_wick_through_the_zone_invalidates_in_wick_mode(self) -> None:
        zones = book(invalidation="wick")
        add_bullish(zones)

        zones.update(make_bar(3, 11.5, 11.6, 9.5, 10.4))

        assert zones.get(1).status is ZoneStatus.INVALIDATED

    def test_zone_is_not_affected_by_the_bar_that_created_it(self) -> None:
        zones = book()
        add_bullish(zones)  # 第 2 根收盤時建立

        events = zones.update(make_bar(2, 11.8, 12.5, 9, 9.5))

        assert events == []
        assert zones.get(1).status is ZoneStatus.ACTIVE

    def test_invalidated_zone_is_no_longer_updated(self) -> None:
        zones = book()
        add_bullish(zones)
        zones.update(make_bar(3, 11.5, 11.6, 9.5, 9.8))

        zones.update(make_bar(4, 9.8, 9.9, 9, 9.2))

        assert zones.get(1).invalidated_at == close_time(3)
        assert [zone.id for zone in zones.open_zones()] == [2]

    def test_inverse_zone_acts_as_resistance_and_does_not_flip_again(self) -> None:
        zones = book()
        add_bullish(zones)
        zones.update(make_bar(3, 11.5, 11.6, 9.5, 9.8))  # 失效 → 產生空方的 Inverse FVG

        mitigated = zones.update(make_bar(4, 9.8, 10.4, 9.6, 10.2))  # 反彈進入
        invalidated = zones.update(make_bar(5, 10.2, 11.6, 10.1, 11.4))  # 收盤站上 11

        assert [event.type for event in mitigated] == [EventType.ZONE_MITIGATED]
        assert [event.type for event in invalidated] == [EventType.ZONE_INVALIDATED]
        assert len(zones.zones()) == 2

    def test_bearish_zone_mirrors_the_bullish_rules(self) -> None:
        zones = book()
        zones.add(
            ZoneKind.FVG, Direction.BEARISH, 11, 10, time=bar_time(1), created_at=close_time(2)
        )

        untouched = zones.update(make_bar(3, 9, 9.8, 8.5, 9.5))
        mitigated = zones.update(make_bar(4, 9.5, 10.25, 9.4, 10))
        invalidated = zones.update(make_bar(5, 10, 11.5, 9.9, 11.2))

        assert untouched == []
        assert [event.type for event in mitigated] == [EventType.ZONE_MITIGATED]
        assert zones.zones()[0].fill_ratio == 1.0
        assert EventType.ZONE_INVALIDATED in [event.type for event in invalidated]

    def test_only_zones_within_reach_of_price_are_examined(self) -> None:
        zones = book()
        for level in range(10, 60, 10):
            add_bullish(zones, top=level + 1, bottom=level)

        events = zones.update(make_bar(3, 32, 32.5, 30.5, 31.5))  # 只碰到 [30,31]、[40,41]、[50,51]

        mitigated = sorted(e.subject.bottom for e in events if e.type is EventType.ZONE_MITIGATED)
        assert mitigated == [30, 40, 50]

    def test_zone_with_inverted_bounds_is_rejected(self) -> None:
        with pytest.raises(ValueError):
            book().add(
                ZoneKind.FVG, Direction.BULLISH, 10, 11, time=bar_time(1), created_at=close_time(2)
            )


class TestFullFill:
    def test_complete_fill_is_recorded_separately_from_the_first_touch(self) -> None:
        zones = book()
        add_bullish(zones)  # [10, 11]

        zones.update(make_bar(3, 12, 12.2, 10.6, 11.5))  # 進入區域 40%
        zones.update(make_bar(4, 11.5, 11.6, 10.0, 10.8))  # 低點到達下緣，但收盤仍在區域內

        zone = zones.get(1)
        assert (zone.mitigated_at, zone.filled_at) == (close_time(3), close_time(4))
        assert (zone.fill_ratio, zone.status) == (1.0, ZoneStatus.MITIGATED)

    def test_partial_fill_has_no_fill_time(self) -> None:
        zones = book()
        add_bullish(zones)

        zones.update(make_bar(3, 12, 12.2, 10.6, 11.5))

        assert zones.get(1).filled_at is None

    def test_fill_time_is_kept_when_price_goes_through_again(self) -> None:
        zones = book()
        add_bullish(zones)
        zones.update(make_bar(3, 12, 12.2, 10.0, 11.5))

        zones.update(make_bar(4, 11.5, 11.6, 10.0, 10.8))

        assert zones.get(1).filled_at == close_time(3)


class TestZoneExpiry:
    """有效期：建立之後經過 `max_age_bars` 根 K 線仍未失效的區域，不再視為有效。"""

    ABOVE = (12.0, 12.5, 11.2, 12.3)  # 整根都在區域上方

    def expiring(self, max_age_bars: int | None) -> ZoneBook:
        rules = ZoneRules(flips_to=ZoneKind.INVERSE_FVG, max_age_bars=max_age_bars)
        return ZoneBook({ZoneKind.FVG: rules, ZoneKind.INVERSE_FVG: ZoneRules()})

    def test_zone_expires_when_its_validity_period_is_over(self) -> None:
        zones = self.expiring(2)
        add_bullish(zones)  # 第 2 根收盤時建立：第 3、4 根仍有效

        third = zones.update(make_bar(3, *self.ABOVE))
        fourth = zones.update(make_bar(4, *self.ABOVE))

        assert third == []
        assert [event.type for event in fourth] == [EventType.ZONE_EXPIRED]
        zone = zones.get(1)
        assert (zone.status, zone.expired_at) == (ZoneStatus.EXPIRED, close_time(4))
        assert zones.open_zones() == []

    def test_touch_on_the_last_valid_bar_still_counts(self) -> None:
        zones = self.expiring(2)
        add_bullish(zones)
        zones.update(make_bar(3, *self.ABOVE))

        events = zones.update(make_bar(4, 12, 12.2, 10.6, 11.5))

        assert [event.type for event in events] == [
            EventType.ZONE_MITIGATED,
            EventType.ZONE_EXPIRED,
        ]
        assert zones.get(1).mitigated_at == close_time(4)

    def test_expired_zone_is_no_longer_updated_and_never_flips(self) -> None:
        zones = self.expiring(1)
        add_bullish(zones)
        zones.update(make_bar(3, *self.ABOVE))  # 到期

        events = zones.update(make_bar(4, 11.5, 11.6, 9.0, 9.2))  # 收盤跌破區域

        assert events == []
        assert [zone.kind for zone in zones.zones()] == [ZoneKind.FVG]
        assert zones.get(1).fill_ratio == 0.0

    def test_invalidated_zone_does_not_expire_afterwards(self) -> None:
        zones = self.expiring(2)
        add_bullish(zones)
        zones.update(make_bar(3, 11.5, 11.6, 9.0, 9.2))  # 失效並反轉

        events = zones.update(make_bar(4, 9.2, 9.5, 9.0, 9.3))

        assert EventType.ZONE_EXPIRED not in [event.type for event in events]
        assert zones.get(1).status is ZoneStatus.INVALIDATED

    def test_zones_never_expire_without_a_validity_period(self) -> None:
        zones = self.expiring(None)
        add_bullish(zones)

        events = [zones.update(make_bar(index, *self.ABOVE)) for index in range(3, 60)]

        assert all(found == [] for found in events)
        assert zones.get(1).status is ZoneStatus.ACTIVE

    def test_validity_period_must_be_positive(self) -> None:
        with pytest.raises(ValueError, match="max_age_bars"):
            FvgConfig(max_age_bars=0)
