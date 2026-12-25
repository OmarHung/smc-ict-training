"""規則設定：識別碼、序列化，以及從儲存的內容還原（重現某一次分析所用的定義）。"""

import json
from datetime import UTC, time
from typing import Any

import pytest

from app.modules.smc.config import (
    MAX_AGE_BARS,
    MAX_BAR_COUNT,
    MAX_HISTORY_SIZE,
    MAX_MULTIPLE,
    MAX_OPENS,
    MAX_SESSIONS,
    RULE_VERSION,
    DisplacementConfig,
    FvgConfig,
    LiquidityConfig,
    OpenDefinition,
    PremiumDiscountConfig,
    SessionConfig,
    SessionDefinition,
    SmcConfig,
    StructureConfig,
    SwingConfig,
)
from app.modules.smc.config_io import MAX_DEPTH, config_from_dict

pytestmark = pytest.mark.unit

CUSTOM = SmcConfig(
    swing=SwingConfig(internal_left=3, internal_right=1),
    structure=StructureConfig(choch_reference="protected", min_break_atr=0.25),
    fvg=FvgConfig(mitigation="midpoint", max_age_bars=40),
    liquidity=LiquidityConfig(swing_scopes=("external",), reclaim_window=3),
    session=SessionConfig(
        sessions=(SessionDefinition("tokyo", "Asia/Tokyo", time(9, 0), time(15, 0)),),
        opens=(OpenDefinition("tokyo_open", "Asia/Tokyo", time(9, 0)),),
    ),
    history_size=300,
)


class TestFingerprint:
    def test_same_settings_give_the_same_fingerprint(self) -> None:
        assert SmcConfig().fingerprint() == SmcConfig().fingerprint()

    def test_any_changed_parameter_changes_the_fingerprint(self) -> None:
        changed = SmcConfig(swing=SwingConfig(internal_left=3))

        assert changed.fingerprint() != SmcConfig().fingerprint()

    def test_serialised_settings_carry_the_rule_version(self) -> None:
        payload = SmcConfig().to_dict()

        assert payload["rule_version"] == RULE_VERSION
        json.dumps(payload)  # 可以直接存成 JSON


class TestConfigFromDict:
    @pytest.mark.parametrize("config", [SmcConfig(), CUSTOM], ids=["default", "custom"])
    def test_stored_settings_restore_to_the_same_config(self, config: SmcConfig) -> None:
        stored = json.loads(json.dumps(config.to_dict()))

        restored = config_from_dict(stored)

        assert restored == config
        assert restored.fingerprint() == config.fingerprint()

    def test_partial_settings_override_the_defaults(self) -> None:
        config = config_from_dict({"swing": {"internal_left": 4}, "history_size": 200})

        assert config.swing == SwingConfig(internal_left=4)
        assert config.history_size == 200
        assert config.fvg == FvgConfig()

    def test_empty_settings_give_the_defaults(self) -> None:
        assert config_from_dict({}) == SmcConfig()

    @pytest.mark.parametrize(
        ("payload", "where"),
        [
            ({"swings": {}}, "swings"),
            ({"swing": {"internal_lefts": 3}}, "swing.internal_lefts"),
            ({"session": {"sessions": [{"name": "x", "tz": "UTC"}]}}, "session.sessions[0].tz"),
        ],
    )
    def test_unknown_settings_are_rejected_with_their_location(
        self, payload: dict[str, object], where: str
    ) -> None:
        with pytest.raises(ValueError, match="未知的設定") as error:
            config_from_dict(payload)

        assert where in str(error.value)

    @pytest.mark.parametrize(
        "payload",
        [
            {"swing": {"internal_left": "many"}},
            {"swing": "2/2"},
            {"structure": {"break_confirmation": "touch"}},
            {"liquidity": {"swing_scopes": ["sideways"]}},
            {"fvg": {"max_age_bars": 2.5}},
        ],
    )
    def test_values_of_the_wrong_type_are_rejected(self, payload: dict[str, object]) -> None:
        with pytest.raises(ValueError, match="設定"):
            config_from_dict(payload)

    def test_values_that_break_a_rule_are_rejected(self) -> None:
        with pytest.raises(ValueError, match="Swing 的左右根數"):
            config_from_dict({"swing": {"internal_left": 0}})

    def test_settings_saved_by_another_rule_version_are_not_silently_accepted(self) -> None:
        stored = {**SmcConfig().to_dict(), "rule_version": "0.0.1"}

        with pytest.raises(ValueError, match="規則版本"):
            config_from_dict(stored)

    def test_settings_must_be_a_mapping(self) -> None:
        with pytest.raises(ValueError, match="設定"):
            config_from_dict(["swing"])  # type: ignore[arg-type]


class TestInputLimits:
    """設定可以由 API 傳入，所以在建立設定的當下就檢查，而不是等到引擎執行時才出錯。"""

    @pytest.mark.parametrize("name", ["", "a" * 33, "new york", "asia/tokyo", "倫敦"])
    def test_session_and_open_names_must_be_short_identifiers(self, name: str) -> None:
        with pytest.raises(ValueError, match="名稱"):
            SessionDefinition(name, "UTC", time(1, 0), time(2, 0))
        with pytest.raises(ValueError, match="名稱"):
            OpenDefinition(name, "UTC", time(0, 0))

    @pytest.mark.parametrize("timezone", ["Mars/Olympus", "", "../etc/passwd", "America"])
    def test_unknown_timezone_is_rejected_when_the_config_is_built(self, timezone: str) -> None:
        builders = (
            lambda: SessionDefinition("x", timezone, time(1, 0), time(2, 0)),
            lambda: OpenDefinition("x", timezone, time(0, 0)),
            lambda: LiquidityConfig(period_timezone=timezone),
            lambda: PremiumDiscountConfig(timezone=timezone),
        )
        for build in builders:
            with pytest.raises(ValueError, match="時區"):
                build()

    def test_number_of_sessions_and_opens_is_limited(self) -> None:
        sessions = tuple(
            SessionDefinition(f"s{index}", "UTC", time(1, 0), time(2, 0))
            for index in range(MAX_SESSIONS + 1)
        )
        opens = tuple(
            OpenDefinition(f"o{index}", "UTC", time(0, 0)) for index in range(MAX_OPENS + 1)
        )

        with pytest.raises(ValueError, match="最多"):
            SessionConfig(sessions=sessions)
        with pytest.raises(ValueError, match="最多"):
            SessionConfig(opens=opens)

    def test_longest_allowed_name_is_accepted(self) -> None:
        assert SessionDefinition("a" * 32, "UTC", time(1, 0), time(2, 0)).name == "a" * 32


def session_payload(**overrides: object) -> dict[str, object]:
    session = {"name": "x", "timezone": "UTC", "start": "09:00:00", "end": "10:00:00"}
    return {"session": {"sessions": [{**session, **overrides}]}}


class TestStrictValues:
    """設定來自系統外部：不接受「看起來可以轉換」的值，也不接受之後才會出錯的值。"""

    @pytest.mark.parametrize(
        "payload",
        [
            {"displacement": {"min_body_atr": float("inf")}},
            {"displacement": {"min_body_atr": "inf"}},
            {"displacement": {"min_volume_ratio": float("nan")}},
            {"displacement": {"min_volume_ratio": "nan"}},
            {"structure": {"min_break_atr": "Infinity"}},
            {"fvg": {"min_size_atr": 1e999}},
            {"premium_discount": {"ote_min": float("nan")}},
            {"liquidity": {"equal_tolerance_atr": float("-inf")}},
        ],
    )
    def test_non_finite_numbers_are_rejected(self, payload: dict[str, object]) -> None:
        with pytest.raises(ValueError, match="設定"):
            config_from_dict(payload)

    def test_non_finite_numbers_are_rejected_when_the_config_is_built_directly(self) -> None:
        with pytest.raises(ValueError, match="有限"):
            DisplacementConfig(min_volume_ratio=float("nan"))
        with pytest.raises(ValueError, match="有限"):
            StructureConfig(min_break_atr=float("inf"))

    @pytest.mark.parametrize(
        "payload",
        [
            {"swing": {"internal_left": True}},
            {"swing": {"internal_left": "3"}},
            {"swing": {"internal_left": 2.0}},
            {"structure": {"require_displacement": 1}},
            {"structure": {"require_displacement": "yes"}},
            {"displacement": {"min_body_atr": "1.5"}},
            {"displacement": {"min_body_atr": True}},
            {"history_size": "500"},
        ],
    )
    def test_values_are_not_converted_from_another_type(self, payload: dict[str, object]) -> None:
        with pytest.raises(ValueError, match="設定"):
            config_from_dict(payload)

    def test_whole_number_is_accepted_where_a_decimal_is_expected(self) -> None:
        config = config_from_dict({"displacement": {"min_body_atr": 2}})

        assert config.displacement.min_body_atr == 2.0

    @pytest.mark.parametrize(
        "payload",
        [
            {"history_size": 10**30},
            {"history_size": 10**12},
            {"swing": {"internal_left": 10**30}},
            {"swing": {"external_right": 10**6}},
            {"displacement": {"atr_period": 10**9}},
            {"displacement": {"min_consecutive": 10**9}},
            {"structure": {"mss_sweep_lookback": 10**9}},
            {"fvg": {"max_age_bars": 10**12}},
            {"order_block": {"max_lookback": 10**9}},
            {"liquidity": {"reclaim_window": 10**9}},
            {"liquidity": {"sweep_mss_window": 10**9}},
            {"displacement": {"min_body_atr": 1e12}},
            {"displacement": {"min_volume_ratio": 1e12}},
            {"structure": {"min_break_atr": 1e12}},
            {"structure": {"min_break_pct": 500}},
            {"fvg": {"min_size_pct": 500}},
            {"liquidity": {"equal_tolerance_atr": 1e12}},
        ],
    )
    def test_values_far_outside_any_sensible_range_are_rejected(
        self, payload: dict[str, object]
    ) -> None:
        with pytest.raises(ValueError, match="設定"):
            config_from_dict(payload)

    @pytest.mark.parametrize("value", ["00:00:00+08:00", "09:30:00Z", 0, 3600, "soon"])
    def test_session_times_must_be_plain_local_times(self, value: object) -> None:
        with pytest.raises(ValueError, match="設定"):
            config_from_dict(session_payload(start=value))
        with pytest.raises(ValueError, match="設定"):
            config_from_dict(
                {"session": {"opens": [{"name": "o", "timezone": "UTC", "time": value}]}}
            )

    def test_times_carrying_their_own_timezone_are_rejected_when_built_directly(self) -> None:
        aware = time(9, 0, tzinfo=UTC)

        with pytest.raises(ValueError, match="時區"):
            SessionDefinition("x", "Asia/Tokyo", aware, time(10, 0))
        with pytest.raises(ValueError, match="時區"):
            SessionDefinition("x", "Asia/Tokyo", time(9, 0), aware)
        with pytest.raises(ValueError, match="時區"):
            OpenDefinition("x", "Asia/Tokyo", aware)

    def test_largest_allowed_values_are_accepted(self) -> None:
        config = config_from_dict(
            {
                "history_size": MAX_HISTORY_SIZE,
                "swing": {"external_left": MAX_BAR_COUNT},
                "displacement": {"min_body_atr": MAX_MULTIPLE},
                "fvg": {"max_age_bars": MAX_AGE_BARS, "min_size_pct": 100},
            }
        )

        assert config.history_size == MAX_HISTORY_SIZE


class TestOversizedInput:
    def test_too_many_sessions_are_rejected_before_each_one_is_validated(self) -> None:
        broken = {"name": "x", "timezone": "Mars/Olympus", "start": "soon", "end": "later"}

        with pytest.raises(ValueError, match="最多") as error:
            config_from_dict({"session": {"sessions": [broken] * (MAX_SESSIONS + 1)}})

        assert "Mars" not in str(error.value)

    def test_too_many_opens_are_rejected_before_each_one_is_validated(self) -> None:
        broken = {"name": "x", "timezone": "Mars/Olympus", "time": "soon"}

        with pytest.raises(ValueError, match="最多"):
            config_from_dict({"session": {"opens": [broken] * (MAX_OPENS + 1)}})

    def test_error_messages_do_not_repeat_a_huge_value(self) -> None:
        huge = "a" * 100_000

        with pytest.raises(ValueError, match="過長") as error:
            config_from_dict(session_payload(name=huge))
        with pytest.raises(ValueError) as unknown_key:
            config_from_dict({huge: 1})

        assert len(str(error.value)) < 500
        assert len(str(unknown_key.value)) < 500

    @pytest.mark.parametrize("depth", [MAX_DEPTH + 1, 5000])
    def test_deeply_nested_input_is_rejected_without_exhausting_the_stack(self, depth: int) -> None:
        nested: Any = 1
        for _ in range(depth):
            nested = {"a": nested}

        with pytest.raises(ValueError, match="巢狀") as error:
            config_from_dict({"swing": nested})

        assert len(str(error.value)) < 500

    def test_nesting_up_to_the_limit_is_left_to_the_later_checks(self) -> None:
        nested: Any = 1
        for _ in range(MAX_DEPTH - 1):
            nested = [nested]

        with pytest.raises(ValueError, match="未知的設定"):
            config_from_dict({"nope": nested})

    @pytest.mark.parametrize(
        "payload",
        [
            {"session": {"sessions": [{"name": "lon\u0000don"}]}},
            {"swing\u0000": {}},
        ],
    )
    def test_text_with_a_nul_character_is_rejected(self, payload: dict[str, Any]) -> None:
        """PostgreSQL 的 JSONB 不能存 NUL；設定會連同結果一起儲存，所以在這裡就拒絕。"""
        with pytest.raises(ValueError, match="NUL"):
            config_from_dict(payload)


class TestNegativeZero:
    """-0.0 存進 JSONB 再讀回來會變成 0.0；兩者是同一個值，識別碼必須相同。"""

    def test_negative_zero_has_the_same_fingerprint_as_zero(self) -> None:
        negative = SmcConfig(structure=StructureConfig(min_break_atr=-0.0))

        assert negative.fingerprint() == SmcConfig().fingerprint()
        assert json.dumps(negative.to_dict()) == json.dumps(SmcConfig().to_dict())
