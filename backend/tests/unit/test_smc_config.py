"""規則設定：識別碼、序列化，以及從儲存的內容還原（重現某一次分析所用的定義）。"""

import json
from datetime import time

import pytest

from app.modules.smc.config import (
    MAX_OPENS,
    MAX_SESSIONS,
    RULE_VERSION,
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
from app.modules.smc.config_io import config_from_dict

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
