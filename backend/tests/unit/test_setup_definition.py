"""Setup 定義：由設定檔載入，必要 / 加分 / 排除條件分開管理。"""

from typing import Any

import pytest

from app.core.timeframes import Timeframe
from app.core.trading import TradeDirection
from app.modules.setups.definition import SETUP_VERSION, SetupDefinition
from app.modules.setups.definition_io import builtin_definitions, definition_from_dict

pytestmark = pytest.mark.unit


def minimal(**changes: Any) -> dict[str, Any]:
    """一份最小、合乎規則的定義；測試只覆寫想檢查的欄位。"""
    data: dict[str, Any] = {
        "name": "ob_retest_test",
        "model": "order_block_retest",
        "version": "1.0.0",
        "timeframe": "15m",
    }
    return {**data, **changes}


class TestLoading:
    def test_minimal_definition_uses_documented_defaults(self) -> None:
        definition = definition_from_dict(minimal())

        assert definition.timeframe is Timeframe.M15
        assert definition.directions == (TradeDirection.LONG, TradeDirection.SHORT)
        assert (definition.required, definition.optional, definition.exclusions) == ((), (), ())
        assert definition.entry.level == 0.5
        assert definition.take_profit.mode == "risk_multiple"
        assert definition.invalidation.opposite_break == "mss"

    def test_full_definition_round_trips_through_its_dictionary(self) -> None:
        definition = definition_from_dict(
            minimal(
                bias_timeframes=["4H", "1H"],
                directions=["long"],
                sessions=["london_killzone"],
                required=["htf_bias_aligned", "risk_reward_ok"],
                optional=["in_session", "ob_with_fvg"],
                exclusions=["stop_too_wide"],
                entry={"level": 0.0},
                stop_loss={"buffer_atr": 0.2, "buffer_pct": 0.0},
                take_profit={"mode": "liquidity", "risk_multiple": 3.0},
                invalidation={"opposite_break": "choch"},
                min_risk_reward=2.0,
                max_risk_atr=4.0,
                max_age_bars=30,
            )
        )

        assert definition_from_dict(definition.to_dict()) == definition
        assert definition.bias_timeframes == (Timeframe.H4, Timeframe.H1)

    def test_fingerprint_changes_with_any_parameter_and_with_the_code_version(self) -> None:
        base = definition_from_dict(minimal())
        changed = definition_from_dict(minimal(max_age_bars=21))

        assert base.fingerprint() == definition_from_dict(minimal()).fingerprint()
        assert base.fingerprint() != changed.fingerprint()
        assert base.to_dict()["setup_version"] == SETUP_VERSION


class TestConditionRoles:
    def test_a_condition_cannot_play_two_roles(self) -> None:
        with pytest.raises(ValueError, match="不可同時"):
            definition_from_dict(minimal(required=["ob_with_fvg"], optional=["ob_with_fvg"]))

    def test_condition_unknown_to_the_model_is_rejected(self) -> None:
        with pytest.raises(ValueError, match="不支援的條件"):
            definition_from_dict(minimal(required=["swept_major_liquidity"]))

    def test_session_condition_needs_a_session_list(self) -> None:
        with pytest.raises(ValueError, match="sessions"):
            definition_from_dict(minimal(required=["in_session"]))

    def test_session_list_without_the_condition_would_be_silently_ignored(self) -> None:
        with pytest.raises(ValueError, match="in_session"):
            definition_from_dict(minimal(sessions=["london"]))

    def test_bias_condition_needs_bias_timeframes(self) -> None:
        with pytest.raises(ValueError, match="bias_timeframes"):
            definition_from_dict(minimal(required=["htf_bias_aligned"]))

    @pytest.mark.parametrize(
        ("condition", "threshold"),
        [("stop_too_wide", "max_risk_atr"), ("stop_too_tight", "min_risk_atr")],
    )
    def test_risk_size_condition_and_its_threshold_come_together(
        self, condition: str, threshold: str
    ) -> None:
        with pytest.raises(ValueError, match=threshold):
            definition_from_dict(minimal(exclusions=[condition]))
        with pytest.raises(ValueError, match=condition):
            definition_from_dict(minimal(**{threshold: 2.0}))


class TestValidation:
    @pytest.mark.parametrize(
        ("changes", "message"),
        [
            ({"name": "has space"}, "名稱"),
            ({"model": "no_such_model"}, "未知的 Setup 模型"),
            ({"timeframe": "2H"}, "timeframe"),
            ({"directions": []}, "directions"),
            ({"directions": ["long", "long"]}, "重複"),
            ({"bias_timeframes": ["5m"]}, "不可小於"),
            ({"entry": {"level": 1.5}}, "level"),
            ({"stop_loss": {"buffer_atr": -0.1}}, "buffer"),
            ({"take_profit": {"risk_multiple": 0}}, "risk_multiple"),
            ({"take_profit": {"mode": "structure"}}, "structure"),
            ({"max_age_bars": 0}, "max_age_bars"),
            ({"min_risk_reward": -1}, "min_risk_reward"),
            # 固定 2 倍的停利永遠達不到 3 倍的門檻：這份定義不會有任何有效的 Setup
            (
                {
                    "take_profit": {"risk_multiple": 2.0},
                    "min_risk_reward": 3.0,
                    "required": ["risk_reward_ok"],
                },
                "永遠",
            ),
            ({"unknown_field": 1}, "未知的設定"),
            ({"params": {"no_such_param": 1}}, "未知的設定"),
            ({"max_age_bars": "20"}, "max_age_bars"),
            ({"setup_version": "0.0.1"}, "版本不符"),
        ],
    )
    def test_invalid_definitions_are_rejected(self, changes: dict[str, Any], message: str) -> None:
        with pytest.raises(ValueError, match=message):
            definition_from_dict(minimal(**changes))

    def test_input_must_be_an_object(self) -> None:
        with pytest.raises(ValueError, match="物件"):
            definition_from_dict(["not", "an", "object"])  # type: ignore[arg-type]

    def test_direct_construction_is_validated_too(self) -> None:
        with pytest.raises(ValueError, match="max_age_bars"):
            SetupDefinition(
                name="x", model="order_block_retest", version="1", timeframe=Timeframe.M15,
                max_age_bars=0,
            )  # fmt: skip


class TestBuiltinDefinitions:
    def test_every_first_stage_model_has_a_builtin_definition(self) -> None:
        models = {definition.model for definition in builtin_definitions().values()}

        assert models == {
            "sweep_mss_fvg",
            "order_block_retest",
            "breaker_retest",
            "ote_entry",
            "silver_bullet",
            "judas_swing",
            "displacement_bos",
        }

    def test_builtin_definitions_are_keyed_by_their_unique_names(self) -> None:
        definitions = builtin_definitions()

        assert all(name == definition.name for name, definition in definitions.items())

    def test_builtin_definitions_keep_the_three_condition_roles_apart(self) -> None:
        for definition in builtin_definitions().values():
            assert definition.required, f"{definition.name} 沒有必要條件"
            assert definition.exclusions, f"{definition.name} 沒有排除條件"
