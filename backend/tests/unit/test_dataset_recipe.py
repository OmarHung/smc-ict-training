"""資料集的建置配方：嚴格的輸入檢查、完整展開的設定、以及可以重現的識別碼。"""

import json
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

from app.core.timeframes import Timeframe
from app.core.trading import TradeDirection
from app.modules.datasets.recipe import (
    DATASET_VERSION,
    DatasetRecipe,
    SampleFilters,
    SplitSettings,
)
from app.modules.datasets.recipe_io import recipe_from_dict
from app.modules.datasets.regime import Regime, TrendRegime, VolatilityRegime
from app.modules.features.extractor import FEATURE_VERSION
from app.modules.labels.types import LABEL_VERSION
from app.modules.setups.definition import SETUP_VERSION
from app.modules.setups.definition_io import builtin_definitions
from app.modules.smc.config import RULE_VERSION, SmcConfig

pytestmark = pytest.mark.unit

M5, M15, H1, H4 = Timeframe.M5, Timeframe.M15, Timeframe.H1, Timeframe.H4


def payload(**changes: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "exchange": "okx",
        "symbols": ["BTC-USDT-SWAP"],
        "start": "2026-03-01T00:00:00Z",
        "end": "2026-06-01T00:00:00Z",
        "definitions": ["sweep_mss_fvg_15m"],
    }
    return {**base, **changes}


def without(key: str) -> dict[str, Any]:
    data = payload()
    del data[key]
    return data


class TestMinimalRecipe:
    def test_only_the_required_fields_are_needed(self) -> None:
        recipe = recipe_from_dict(payload())

        assert (recipe.exchange, recipe.symbols) == ("okx", ("BTC-USDT-SWAP",))
        assert recipe.start == datetime(2026, 3, 1, tzinfo=UTC)
        assert recipe.end == datetime(2026, 6, 1, tzinfo=UTC)
        assert recipe.warmup_days == 90
        assert recipe.split == SplitSettings()
        assert recipe.filters == SampleFilters()

    def test_builtin_definition_is_resolved_by_name(self) -> None:
        recipe = recipe_from_dict(payload())

        assert recipe.definitions == (builtin_definitions()["sweep_mss_fvg_15m"],)

    def test_every_engine_timeframe_gets_an_explicit_rule_config(self) -> None:
        # 偵測用 15m，HTF Bias 用 1H 與 4H：三個時間框架的規則設定都要明確存下來
        recipe = recipe_from_dict(payload())

        assert dict(recipe.smc_configs) == {M15: SmcConfig(), H1: SmcConfig(), H4: SmcConfig()}

    def test_same_bar_ambiguity_uses_the_next_smaller_timeframe_by_default(self) -> None:
        recipe = recipe_from_dict(
            payload(definitions=["sweep_mss_fvg_15m", "ote_entry_1h", "silver_bullet_5m"])
        )

        assert dict(recipe.label.lower_timeframes) == {
            M5: Timeframe.M1,
            M15: M5,
            H1: M15,
        }

    def test_lower_timeframes_can_be_switched_off(self) -> None:
        recipe = recipe_from_dict(payload(label={"lower_timeframes": {}}))

        assert dict(recipe.label.lower_timeframes) == {}

    def test_start_time_is_normalised_to_utc(self) -> None:
        recipe = recipe_from_dict(payload(start="2026-03-01T08:00:00+08:00"))

        assert recipe.start == datetime(2026, 3, 1, tzinfo=UTC)
        assert recipe.start.utcoffset() == timedelta(0)


class TestTimeframes:
    def test_data_timeframes_cover_detection_bias_regime_and_lower_timeframes(self) -> None:
        recipe = recipe_from_dict(payload(regime={"timeframe": "1D"}))

        assert recipe.engine_timeframes == (M15, H1, H4)
        assert recipe.data_timeframes == (M5, M15, H1, H4, Timeframe.D1)

    def test_warmup_starts_before_the_range(self) -> None:
        recipe = recipe_from_dict(payload(warmup_days=30))

        assert recipe.warmup_start == datetime(2026, 1, 30, tzinfo=UTC)


class TestDefinitions:
    def test_inline_definition_is_accepted(self) -> None:
        custom = {**builtin_definitions()["sweep_mss_fvg_15m"].to_dict(), "name": "my_sweep"}

        recipe = recipe_from_dict(payload(definitions=[custom]))

        assert [definition.name for definition in recipe.definitions] == ["my_sweep"]

    def test_unknown_builtin_name_lists_what_is_available(self) -> None:
        with pytest.raises(ValueError, match=r"nope.*sweep_mss_fvg_15m"):
            recipe_from_dict(payload(definitions=["nope"]))

    def test_invalid_inline_definition_says_which_one(self) -> None:
        with pytest.raises(ValueError, match=r"definitions\[1\]"):
            recipe_from_dict(payload(definitions=["sweep_mss_fvg_15m", {"name": "x"}]))

    @pytest.mark.parametrize("definitions", [[], "sweep_mss_fvg_15m", [3], None])
    def test_definitions_must_be_a_non_empty_list_of_names_or_objects(
        self, definitions: Any
    ) -> None:
        with pytest.raises(ValueError, match="definitions"):
            recipe_from_dict(payload(definitions=definitions))

    def test_same_definition_twice_is_rejected(self) -> None:
        with pytest.raises(ValueError, match="重複"):
            recipe_from_dict(payload(definitions=["sweep_mss_fvg_15m", "sweep_mss_fvg_15m"]))

    def test_too_many_definitions_are_rejected_before_they_are_parsed(self) -> None:
        with pytest.raises(ValueError, match="最多"):
            recipe_from_dict(payload(definitions=[{"name": f"d{n}"} for n in range(13)]))

    def test_definition_order_does_not_change_the_recipe(self) -> None:
        one = recipe_from_dict(payload(definitions=["ote_entry_1h", "sweep_mss_fvg_15m"]))
        other = recipe_from_dict(payload(definitions=["sweep_mss_fvg_15m", "ote_entry_1h"]))

        assert one == other


class TestRuleConfigs:
    def test_partial_override_changes_only_that_timeframe(self) -> None:
        recipe = recipe_from_dict(payload(smc_configs={"15m": {"fvg": {"min_size_atr": 0.5}}}))

        assert recipe.smc_configs[M15].fvg.min_size_atr == 0.5
        assert recipe.smc_configs[H1] == SmcConfig()

    def test_override_for_an_unused_timeframe_is_rejected(self) -> None:
        with pytest.raises(ValueError, match="5m"):
            recipe_from_dict(payload(smc_configs={"5m": {}}))

    def test_unknown_timeframe_is_rejected(self) -> None:
        with pytest.raises(ValueError, match="smc_configs"):
            recipe_from_dict(payload(smc_configs={"2H": {}}))

    def test_invalid_rule_config_says_which_timeframe(self) -> None:
        with pytest.raises(ValueError, match=r"smc_configs\.15m"):
            recipe_from_dict(payload(smc_configs={"15m": {"nope": 1}}))

    def test_session_required_by_a_definition_must_exist_in_the_rule_config(self) -> None:
        no_sessions = {"session": {"sessions": []}}

        with pytest.raises(ValueError, match="時段"):
            recipe_from_dict(
                payload(definitions=["silver_bullet_5m"], smc_configs={"5m": no_sessions})
            )


class TestStrictInput:
    @pytest.mark.parametrize("key", ["exchange", "symbols", "start", "end", "definitions"])
    def test_required_field_missing(self, key: str) -> None:
        with pytest.raises(ValueError, match=key):
            recipe_from_dict(without(key))

    def test_unknown_field_is_rejected(self) -> None:
        with pytest.raises(ValueError, match="shuffle"):
            recipe_from_dict(payload(shuffle=True))

    def test_unknown_field_inside_a_section_is_rejected(self) -> None:
        with pytest.raises(ValueError, match=r"split\.shuffle"):
            recipe_from_dict(payload(split={"shuffle": True}))

    @pytest.mark.parametrize("value", ["90", 90.0, True, None, -1, 100_000])
    def test_warmup_days_must_be_a_reasonable_integer(self, value: Any) -> None:
        with pytest.raises(ValueError, match="warmup_days"):
            recipe_from_dict(payload(warmup_days=value))

    @pytest.mark.parametrize("value", ["2026-03-01T00:00:00", "yesterday", 20260301, None])
    def test_times_must_be_iso_strings_with_a_timezone(self, value: Any) -> None:
        with pytest.raises(ValueError, match="start"):
            recipe_from_dict(payload(start=value))

    def test_end_must_be_after_start(self) -> None:
        with pytest.raises(ValueError, match="end"):
            recipe_from_dict(payload(end="2026-03-01T00:00:00Z"))

    @pytest.mark.parametrize(
        "changes",
        [
            {"start": "0001-01-01T00:00:00+14:00", "end": "0001-01-02T00:00:00+14:00"},
            {"start": "9999-12-30T00:00:00-12:00", "end": "9999-12-31T00:00:00-12:00"},
            {"start": "1999-12-31T00:00:00Z", "end": "2000-01-05T00:00:00Z"},
            {"start": "2099-12-30T00:00:00Z", "end": "2100-01-02T00:00:00Z"},
        ],
    )
    def test_times_outside_the_supported_years_are_rejected(self, changes: dict[str, str]) -> None:
        """太早或太晚的時間再推算暖機與觀察視窗會超出日期的表示範圍。"""
        with pytest.raises(ValueError, match="2000 年與 2100 年"):
            recipe_from_dict(payload(**changes))

    def test_range_longer_than_the_limit_is_rejected(self) -> None:
        with pytest.raises(ValueError, match="範圍"):
            recipe_from_dict(payload(start="2000-01-01T00:00:00Z"))

    @pytest.mark.parametrize(
        "symbols", [[], ["BTC-USDT-SWAP", "BTC-USDT-SWAP"], ["bad symbol"], [""], "BTC", [1]]
    )
    def test_symbols_must_be_unique_instrument_names(self, symbols: Any) -> None:
        with pytest.raises(ValueError, match="symbols"):
            recipe_from_dict(payload(symbols=symbols))

    def test_too_many_symbols_are_rejected(self) -> None:
        with pytest.raises(ValueError, match="symbols"):
            recipe_from_dict(payload(symbols=[f"S{n}-USDT-SWAP" for n in range(11)]))

    @pytest.mark.parametrize("exchange", ["", "OKX!", "a" * 40, 3])
    def test_exchange_must_be_a_short_identifier(self, exchange: Any) -> None:
        with pytest.raises(ValueError, match="exchange"):
            recipe_from_dict(payload(exchange=exchange))

    def test_recipe_must_be_an_object(self) -> None:
        with pytest.raises(ValueError, match="物件"):
            recipe_from_dict(["okx"])  # type: ignore[arg-type]

    def test_oversized_input_is_rejected(self) -> None:
        with pytest.raises(ValueError, match="過長"):
            recipe_from_dict(payload(exchange="x" * 10_000))

    @pytest.mark.parametrize("depth", [30, 5000])
    @pytest.mark.parametrize("where", ["smc_configs", "definitions", "filters"])
    def test_deeply_nested_input_is_rejected(self, where: str, depth: int) -> None:
        nested: Any = 1
        for _ in range(depth):
            nested = {"a": nested}
        changes = {"smc_configs": {"15m": nested}, "definitions": [nested], "filters": nested}

        with pytest.raises(ValueError, match="巢狀"):
            recipe_from_dict(payload(**{where: changes[where]}))

    def test_text_with_a_nul_character_is_rejected(self) -> None:
        with pytest.raises(ValueError, match="NUL"):
            recipe_from_dict(payload(start="2026-03-01T00:00:00Z\u0000"))

    def test_symbol_order_does_not_change_the_recipe(self) -> None:
        one = recipe_from_dict(payload(symbols=["ETH-USDT-SWAP", "BTC-USDT-SWAP"]))
        other = recipe_from_dict(payload(symbols=["BTC-USDT-SWAP", "ETH-USDT-SWAP"]))

        assert one == other
        assert one.symbols == ("BTC-USDT-SWAP", "ETH-USDT-SWAP")


class TestLabelSection:
    def test_label_settings_are_applied(self) -> None:
        recipe = recipe_from_dict(
            payload(label={"fill_rule": "touch", "cost_per_side_pct": 0.1, "max_holding_bars": 48})
        )

        assert recipe.label.fill_rule == "touch"
        assert (recipe.label.cost_per_side_pct, recipe.label.max_holding_bars) == (0.1, 48)

    def test_lower_timeframe_for_a_timeframe_without_setups_is_rejected(self) -> None:
        with pytest.raises(ValueError, match="1H"):
            recipe_from_dict(payload(label={"lower_timeframes": {"1H": "15m"}}))

    def test_lower_timeframe_must_be_smaller(self) -> None:
        with pytest.raises(ValueError, match="label"):
            recipe_from_dict(payload(label={"lower_timeframes": {"15m": "1H"}}))

    @pytest.mark.parametrize(
        "label", [{"cost_per_side_pct": -1}, {"max_holding_bars": 0}, {"fill_rule": "market"}]
    )
    def test_invalid_label_settings_are_rejected(self, label: dict[str, Any]) -> None:
        with pytest.raises(ValueError, match="label"):
            recipe_from_dict(payload(label=label))


class TestSplitSection:
    def test_shares_and_embargo_are_applied(self) -> None:
        recipe = recipe_from_dict(
            payload(split={"train": 0.6, "validation": 0.2, "test": 0.2, "embargo_hours": 12})
        )

        assert (recipe.split.train, recipe.split.validation, recipe.split.test) == (0.6, 0.2, 0.2)
        assert recipe.split.embargo == timedelta(hours=12)

    def test_default_split_is_chronological_with_a_one_day_embargo(self) -> None:
        split = SplitSettings()

        assert (split.train, split.validation, split.test) == (0.7, 0.15, 0.15)
        assert split.embargo == timedelta(hours=24)
        assert split.walk_forward_folds == 0

    @pytest.mark.parametrize(
        "split",
        [
            {"train": 0.5},
            {"train": 0.0, "validation": 0.5, "test": 0.5},
            {"train": 0.85, "validation": 0.15, "test": 0.0},
            {"train": 1e-12, "validation": 0.5, "test": 0.5},
            {"train": 0.5, "validation": 0.5, "test": 1e-12},
            {"train": 0.6, "validation": 0.001, "test": 0.399},
            {"train": 0.9, "validation": -0.05, "test": 0.15},
            {"embargo_hours": -1},
            {"embargo_hours": 100_000},
            {"walk_forward_folds": -1},
            {"walk_forward_folds": 1000},
            {"walk_forward_min_train": 0.0},
            {"walk_forward_min_train": 1.0},
            {"walk_forward_mode": "random"},
        ],
    )
    def test_invalid_split_settings_are_rejected(self, split: dict[str, Any]) -> None:
        with pytest.raises(ValueError, match="split"):
            recipe_from_dict(payload(split=split))

    def test_validation_share_may_be_zero(self) -> None:
        recipe = recipe_from_dict(payload(split={"train": 0.8, "validation": 0, "test": 0.2}))

        assert recipe.split.validation == 0


class TestFilters:
    def test_filters_are_applied(self) -> None:
        recipe = recipe_from_dict(
            payload(
                filters={
                    "directions": ["long"],
                    "sessions": ["london_killzone"],
                    "trends": ["bull_trend", "sideway"],
                    "volatilities": ["high_volatility"],
                }
            )
        )

        assert recipe.filters.directions == (TradeDirection.LONG,)
        assert recipe.filters.sessions == ("london_killzone",)
        assert recipe.filters.trends == (TrendRegime.BULL, TrendRegime.SIDEWAY)
        assert recipe.filters.volatilities == (VolatilityRegime.HIGH,)

    def test_order_of_the_filter_values_does_not_change_the_recipe(self) -> None:
        one = recipe_from_dict(
            payload(
                filters={
                    "directions": ["short", "long"],
                    "sessions": ["new_york_am", "london"],
                    "trends": ["sideway", "bull_trend"],
                    "volatilities": ["normal_volatility", "high_volatility"],
                }
            )
        )
        other = recipe_from_dict(
            payload(
                filters={
                    "directions": ["long", "short"],
                    "sessions": ["london", "new_york_am"],
                    "trends": ["bull_trend", "sideway"],
                    "volatilities": ["high_volatility", "normal_volatility"],
                }
            )
        )

        assert one == other
        assert one.fingerprint() == other.fingerprint()
        assert one.filters.sessions == ("london", "new_york_am")

    def test_unknown_session_is_rejected(self) -> None:
        with pytest.raises(ValueError, match="tokyo_lunch"):
            recipe_from_dict(payload(filters={"sessions": ["tokyo_lunch"]}))

    @pytest.mark.parametrize(
        "filters",
        [
            {"directions": ["long", "long"]},
            {"directions": ["up"]},
            {"trends": ["bull"]},
            {"sessions": "asia"},
        ],
    )
    def test_invalid_filters_are_rejected(self, filters: dict[str, Any]) -> None:
        with pytest.raises(ValueError, match="filters"):
            recipe_from_dict(payload(filters=filters))


def regime(
    trend: TrendRegime | None = TrendRegime.BULL,
    volatility: VolatilityRegime | None = VolatilityRegime.NORMAL,
) -> Regime:
    return Regime(trend, volatility, None, None)


class TestFilterDecision:
    def test_no_filter_accepts_everything(self) -> None:
        assert SampleFilters().accepts(TradeDirection.SHORT, (), regime(None, None))

    def test_direction_must_be_listed(self) -> None:
        filters = SampleFilters(directions=(TradeDirection.LONG,))

        assert filters.accepts(TradeDirection.LONG, (), regime())
        assert not filters.accepts(TradeDirection.SHORT, (), regime())

    def test_any_active_session_is_enough(self) -> None:
        filters = SampleFilters(sessions=("london", "new_york_am"))

        assert filters.accepts(TradeDirection.LONG, ("london", "london_killzone"), regime())
        assert not filters.accepts(TradeDirection.LONG, ("asia",), regime())
        assert not filters.accepts(TradeDirection.LONG, (), regime())

    def test_unknown_regime_does_not_pass_a_regime_filter(self) -> None:
        trends = SampleFilters(trends=(TrendRegime.BULL,))
        volatilities = SampleFilters(volatilities=(VolatilityRegime.HIGH,))

        assert trends.accepts(TradeDirection.LONG, (), regime(TrendRegime.BULL))
        assert not trends.accepts(TradeDirection.LONG, (), regime(None))
        assert not trends.accepts(TradeDirection.LONG, (), regime(TrendRegime.BEAR))
        assert not volatilities.accepts(TradeDirection.LONG, (), regime(volatility=None))

    def test_all_filters_must_pass(self) -> None:
        filters = SampleFilters(directions=(TradeDirection.LONG,), trends=(TrendRegime.BEAR,))

        assert not filters.accepts(TradeDirection.LONG, (), regime(TrendRegime.BULL))


class TestReproducibility:
    def test_stored_form_is_plain_json(self) -> None:
        stored = recipe_from_dict(payload()).to_dict()

        assert json.loads(json.dumps(stored)) == stored

    def test_stored_form_restores_the_same_recipe(self) -> None:
        recipe = recipe_from_dict(
            payload(
                symbols=["ETH-USDT-SWAP", "BTC-USDT-SWAP"],
                definitions=["sweep_mss_fvg_15m", "ote_entry_1h"],
                smc_configs={"15m": {"fvg": {"min_size_atr": 0.5}}},
                label={"cost_per_side_pct": 0.1},
                split={"embargo_hours": 6, "walk_forward_folds": 4},
                regime={"trend_period": 20},
                filters={"directions": ["long"], "sessions": ["asia"]},
            )
        )

        restored = recipe_from_dict(recipe.to_dict())

        assert restored == recipe
        assert restored.fingerprint() == recipe.fingerprint()

    def test_stored_form_holds_the_full_definitions_not_their_names(self) -> None:
        stored = recipe_from_dict(payload()).to_dict()

        assert stored["definitions"] == [builtin_definitions()["sweep_mss_fvg_15m"].to_dict()]
        assert stored["smc_configs"]["4H"] == SmcConfig().to_dict()

    def test_stored_form_records_every_version_that_shapes_the_result(self) -> None:
        stored = recipe_from_dict(payload()).to_dict()

        assert stored["versions"] == {
            "rule": RULE_VERSION,
            "setup": SETUP_VERSION,
            "feature": FEATURE_VERSION,
            "label": LABEL_VERSION,
            "dataset": DATASET_VERSION,
        }

    @pytest.mark.parametrize("name", ["rule", "setup", "feature", "label", "dataset"])
    def test_recipe_from_another_version_is_rejected(self, name: str) -> None:
        stored = recipe_from_dict(payload()).to_dict()
        stored["versions"] = {**stored["versions"], name: "0.0.1"}

        with pytest.raises(ValueError, match="版本"):
            recipe_from_dict(stored)

    def test_same_input_gives_the_same_fingerprint(self) -> None:
        assert (
            recipe_from_dict(payload()).fingerprint() == recipe_from_dict(payload()).fingerprint()
        )

    @pytest.mark.parametrize(
        "changes",
        [
            {"symbols": ["ETH-USDT-SWAP"]},
            {"end": "2026-06-02T00:00:00Z"},
            {"warmup_days": 60},
            {"definitions": ["ote_entry_1h"]},
            {"smc_configs": {"4H": {"swing": {"internal_left": 3}}}},
            {"label": {"cost_per_side_pct": 0.05}},
            {"label": {"lower_timeframes": {}}},
            {"split": {"embargo_hours": 0}},
            {"regime": {"trend_threshold": 0.4}},
            {"filters": {"directions": ["short"]}},
        ],
    )
    def test_any_change_gives_a_different_fingerprint(self, changes: dict[str, Any]) -> None:
        assert (
            recipe_from_dict(payload(**changes)).fingerprint()
            != recipe_from_dict(payload()).fingerprint()
        )

    def test_recipe_cannot_be_modified(self) -> None:
        recipe = recipe_from_dict(payload())

        with pytest.raises(AttributeError):
            recipe.warmup_days = 1  # type: ignore[misc]
        with pytest.raises(TypeError):
            recipe.smc_configs[M15] = SmcConfig()  # type: ignore[index]

    def test_recipe_built_in_code_is_checked_the_same_way(self) -> None:
        definition = builtin_definitions()["sweep_mss_fvg_15m"]

        with pytest.raises(ValueError, match="end"):
            DatasetRecipe(
                exchange="okx",
                symbols=("BTC-USDT-SWAP",),
                start=datetime(2026, 3, 1, tzinfo=UTC),
                end=datetime(2026, 3, 1, tzinfo=UTC),
                definitions=(definition,),
            )
