"""監控的判斷：不經過資料庫。"""

from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from pydantic import SecretStr, ValidationError

from app.core.config import Settings
from app.core.timeframes import Timeframe
from app.modules.monitoring.accounts import AccountState, account_findings, observation_finding
from app.modules.monitoring.market_feed import feed_findings, gap_finding, missing_opens
from app.modules.monitoring.performance import drawdown_finding, result_finding
from app.modules.paper_trading.horizon import SymbolFeed

pytestmark = pytest.mark.unit
NOW = datetime(2026, 12, 27, 12, 0, tzinfo=UTC)
SILENCE = timedelta(minutes=15)


def account(**changes: Any) -> AccountState:
    values: dict[str, Any] = {
        "account_id": "a1",
        "name": "forward",
        "status": "running",
        "stop_reason": None,
        "created_at": NOW - timedelta(days=2),
        "last_tick_at": NOW - timedelta(minutes=1),
        "stopped_at": None,
        "consecutive_failures": 0,
        "error_message": None,
        **changes,
    }
    return AccountState(**values)


def codes(state: AccountState) -> list[str]:
    return [item.code for item in account_findings(state, now=NOW, max_silence=SILENCE)]


class TestAccounts:
    def test_healthy_account_has_no_findings(self) -> None:
        assert codes(account()) == []
        assert codes(account(last_tick_at=NOW - SILENCE, consecutive_failures=2)) == []

    def test_silent_and_failing_accounts_are_reported(self) -> None:
        late = NOW - timedelta(minutes=16)
        assert codes(account(last_tick_at=late)) == ["account_stalled"]
        assert codes(account(last_tick_at=None, created_at=late)) == ["account_stalled"]
        assert codes(account(consecutive_failures=3, status="stopping")) == ["account_failing"]

    @pytest.mark.parametrize(
        ("status", "reason", "expected"),
        [
            ("failed", None, ["account_failed"]),
            ("stopped", "depleted", ["account_depleted"]),
            ("stopped", "expired", ["account_expired"]),
            ("stopped", "requested", []),
        ],
    )
    def test_only_accounts_that_ended_by_themselves(
        self, status: str, reason: str | None, expected: list[str]
    ) -> None:
        state = account(status=status, stop_reason=reason, stopped_at=NOW - timedelta(days=1))
        assert codes(state) == expected

    def test_an_old_ending_is_no_longer_news(self) -> None:
        state = account(status="failed", stopped_at=NOW - timedelta(days=8))
        assert codes(state) == []

    def test_failed_observation(self) -> None:
        def found(age: timedelta) -> object:
            return observation_finding("o1", "watch", error=None, failed_at=NOW - age, now=NOW)

        assert found(timedelta(days=1)) is not None
        assert found(timedelta(days=8)) is None


class TestMarketFeed:
    def feed(self, last: datetime | None, funding: tuple[datetime, ...] = ()) -> SymbolFeed:
        return SymbolFeed("BTC", {Timeframe.H4: last}, funding)

    def test_waits_for_the_next_close_plus_the_grace(self) -> None:
        # 08:00 收盤之後，下一根要到 12:00 才收盤
        last = NOW - timedelta(hours=4)
        assert feed_findings(self.feed(last), now=NOW + timedelta(minutes=15)) == []
        late = feed_findings(self.feed(last), now=NOW + timedelta(minutes=16))
        assert [(item.code, item.subject_id) for item in late] == [("feed_late", "BTC 4H")]

    def test_funding_has_its_own_schedule(self) -> None:
        funding = tuple(NOW - timedelta(hours=hours) for hours in (24, 16, 8))
        feed = self.feed(NOW, funding)
        assert feed_findings(feed, now=NOW + timedelta(hours=1)) == []
        late = feed_findings(feed, now=NOW + timedelta(hours=1, minutes=1))
        assert [item.subject_id for item in late] == ["BTC 資金費率"]

    def test_a_series_without_any_candle(self) -> None:
        assert [item.code for item in feed_findings(self.feed(None), now=NOW)] == ["feed_missing"]

    def test_gaps_are_only_between_known_candles(self) -> None:
        step = timedelta(hours=4)
        opens = [NOW, NOW + step, NOW + 4 * step]
        missing = missing_opens(opens, step)
        assert missing == [NOW + 2 * step, NOW + 3 * step]
        assert missing_opens([], step) == missing_opens([NOW], step) == []
        found = gap_finding("BTC", Timeframe.H4, missing)
        assert found is not None and "少了 2 根" in found.message
        assert gap_finding("BTC", Timeframe.H4, []) is None


def result_code(results: list[float]) -> str | None:
    found = result_finding("a1", "forward", results, review_trades=40)
    return found.code if found else None


class TestPerformance:
    def test_too_few_trades_never_lead_to_a_conclusion(self) -> None:
        assert result_code([]) is None
        assert result_code([-1.0] * 19) is None

    def test_early_warning_needs_more_than_bad_luck(self) -> None:
        assert result_code([-1.0] * 20) == "losing_early"
        # 9 勝 11 敗：平均是負的，但很可能只是運氣
        assert result_code([1.0] * 9 + [-1.0] * 11) is None

    def test_the_review_looks_only_at_the_agreed_trades(self) -> None:
        winning, losing = [1.0, 1.0, -1.0, 0.0] * 10, [-1.0, -1.0, 1.0, 0.0] * 10
        assert result_code(winning) is None
        assert result_code(losing) == "review_failed"
        # 之後的交易不會改變結論
        assert result_code(winning + [-1.0] * 30) is None
        assert result_code(losing + [1.0] * 30) == "review_failed"
        assert result_code([1.0, -1.0] * 20) == "review_failed"  # 打平不算通過

    @pytest.mark.parametrize(
        ("risk", "limit", "expected"),
        [
            ({"drawdown_pct": 9.9}, 20.0, None),
            ({"drawdown_pct": 10.0}, 20.0, "drawdown_high"),
            ({"drawdown_pct": 50.0}, None, None),
            ({"drawdown_pct": 1.0, "halted_at": "2026-12-01"}, 20.0, "trading_halted"),
            ({}, 20.0, None),
        ],
    )
    def test_drawdown_uses_the_limit_of_the_strategy(
        self, risk: dict[str, Any], limit: float | None, expected: str | None
    ) -> None:
        found = drawdown_finding("a1", "forward", risk, limit_pct=limit)
        assert (found.code if found else None) == expected


def test_webhook_must_be_https_and_blank_means_disabled() -> None:
    def build(url: str) -> Settings:
        return Settings(_env_file=None, alert_webhook_url=url)  # type: ignore[call-arg, arg-type]

    assert build(" ").alert_webhook_url is None
    assert build("https://example.com/x").alert_webhook_url == SecretStr("https://example.com/x")
    with pytest.raises(ValidationError, match="https") as caught:
        build("http://example.com/secret")
    assert "secret" not in str(caught.value)
