"""規則引擎的領域型別：K 線轉換，以及由生命週期時間重建任一時刻的狀態。"""

from datetime import timedelta

import pytest

from app.core.timeframes import Timeframe
from app.modules.market_data.types import Candle
from app.modules.smc.types import (
    Direction,
    LiquidityKind,
    LiquidityLevel,
    LiquiditySide,
    LiquidityStatus,
    UnclosedBarError,
    Zone,
    ZoneKind,
    ZoneStatus,
    bar_from_candle,
)
from tests.fixtures.bars import bar_time, close_time

pytestmark = pytest.mark.unit

ONE_SECOND = timedelta(seconds=1)


def candle(*, is_closed: bool) -> Candle:
    return Candle(bar_time(0), 100.0, 101.0, 99.0, 100.5, 12.0, is_closed)


class TestBarFromCandle:
    def test_closed_candle_becomes_a_bar_with_its_close_time(self) -> None:
        bar = bar_from_candle(candle(is_closed=True), Timeframe.M15)

        assert (bar.open_time, bar.close_time) == (bar_time(0), close_time(0))
        assert (bar.open, bar.high, bar.low, bar.close, bar.volume) == (
            100.0,
            101.0,
            99.0,
            100.5,
            12.0,
        )

    def test_unclosed_candle_is_rejected(self) -> None:
        with pytest.raises(UnclosedBarError, match="尚未收盤"):
            bar_from_candle(candle(is_closed=False), Timeframe.M15)


class TestZoneStatusAt:
    ZONE = Zone(
        id=1,
        kind=ZoneKind.FVG,
        direction=Direction.BULLISH,
        top=105.0,
        bottom=103.0,
        time=bar_time(1),
        created_at=close_time(2),
        status=ZoneStatus.INVALIDATED,
        fill_ratio=1.0,
        mitigated_at=close_time(5),
        invalidated_at=close_time(9),
    )

    @pytest.mark.parametrize(
        ("moment", "expected"),
        [
            (close_time(2) - ONE_SECOND, None),
            (close_time(2), ZoneStatus.ACTIVE),
            (close_time(5) - ONE_SECOND, ZoneStatus.ACTIVE),
            (close_time(5), ZoneStatus.MITIGATED),
            (close_time(9) - ONE_SECOND, ZoneStatus.MITIGATED),
            (close_time(9), ZoneStatus.INVALIDATED),
            (close_time(50), ZoneStatus.INVALIDATED),
        ],
    )
    def test_status_follows_the_lifecycle_timestamps(
        self, moment: object, expected: ZoneStatus | None
    ) -> None:
        assert self.ZONE.status_at(moment) is expected  # type: ignore[arg-type]

    def test_zone_invalidated_without_ever_being_mitigated(self) -> None:
        zone = Zone(
            id=2,
            kind=ZoneKind.ORDER_BLOCK,
            direction=Direction.BEARISH,
            top=105.0,
            bottom=103.0,
            time=bar_time(1),
            created_at=close_time(2),
            status=ZoneStatus.INVALIDATED,
            invalidated_at=close_time(4),
        )

        assert zone.status_at(close_time(3)) is ZoneStatus.ACTIVE
        assert zone.status_at(close_time(4)) is ZoneStatus.INVALIDATED


class TestLiquidityStatusAt:
    LEVEL = LiquidityLevel(
        id=1,
        side=LiquiditySide.BUY_SIDE,
        kind=LiquidityKind.SWING,
        price=110.0,
        time=bar_time(1),
        created_at=close_time(3),
        status=LiquidityStatus.SWEPT,
        raided_at=close_time(6),
        swept_at=close_time(8),
    )

    @pytest.mark.parametrize(
        ("moment", "expected"),
        [
            (close_time(3) - ONE_SECOND, None),
            (close_time(3), LiquidityStatus.INTACT),
            (close_time(6) - ONE_SECOND, LiquidityStatus.INTACT),
            (close_time(6), LiquidityStatus.RAIDED),
            (close_time(8) - ONE_SECOND, LiquidityStatus.RAIDED),
            (close_time(8), LiquidityStatus.SWEPT),
        ],
    )
    def test_status_follows_the_lifecycle_timestamps(
        self, moment: object, expected: LiquidityStatus | None
    ) -> None:
        assert self.LEVEL.status_at(moment) is expected  # type: ignore[arg-type]


class TestZoneExtras:
    def test_expired_zone_status_as_of(self) -> None:
        zone = Zone(
            id=3,
            kind=ZoneKind.FVG,
            direction=Direction.BULLISH,
            top=105.0,
            bottom=103.0,
            time=bar_time(1),
            created_at=close_time(2),
            status=ZoneStatus.EXPIRED,
            mitigated_at=close_time(4),
            expired_at=close_time(7),
        )

        assert zone.status_at(close_time(3)) is ZoneStatus.ACTIVE
        assert zone.status_at(close_time(5)) is ZoneStatus.MITIGATED
        assert zone.status_at(close_time(7)) is ZoneStatus.EXPIRED

    @pytest.mark.parametrize(
        ("direction", "expected"), [(Direction.BULLISH, 103.0), (Direction.BEARISH, 105.0)]
    )
    def test_invalidation_price_is_the_far_edge(
        self, direction: Direction, expected: float
    ) -> None:
        zone = Zone(
            id=4,
            kind=ZoneKind.ORDER_BLOCK,
            direction=direction,
            top=105.0,
            bottom=103.0,
            time=bar_time(1),
            created_at=close_time(2),
        )

        assert zone.invalidation_price == expected
