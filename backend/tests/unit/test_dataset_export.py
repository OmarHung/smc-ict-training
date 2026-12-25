"""樣本匯出的表格：欄位固定、一筆樣本一列，分批組表之後再合成一個檔案。"""

import io
import json
from datetime import UTC, datetime
from typing import Any

import polars as pl
import pytest

from app.schemas.dataset import ExportFormat
from app.services.dataset_export import (
    BASE_COLUMNS,
    FEATURE_PREFIX,
    LABEL_COLUMNS,
    LABEL_PREFIX,
    batch_table,
    render,
)

pytestmark = pytest.mark.unit

FEATURES = ["atr", "cond_after_sweep", "is_long"]
DETECTED = datetime(2026, 3, 4, 10, 15, tzinfo=UTC)


def row(setup_id: str = "abc", *, features: dict[str, Any] | None = None, **changes: Any) -> tuple:
    """資料庫回傳的一列：基本欄位、標籤欄位，最後是特徵的 JSON 文字。"""
    base = {
        "setup_id": setup_id,
        "symbol": "BTC-USDT-SWAP",
        "timeframe": "15m",
        "definition": "sweep_mss_fvg_15m",
        "model": "sweep_mss_fvg",
        "direction": "long",
        "detected_at": DETECTED,
        "entry_price": 100.0,
        "stop_loss": 95.0,
        "take_profit": 110.0,
        "reference_price": 102.0,
        "risk_reward": 2.0,
        "htf_bias": None,
        "sessions": json.dumps(["london", "london_killzone"]),
        "trend_regime": "bull_trend",
        "volatility_regime": None,
        "split": "train",
        "sample_weight": 0.75,
    }
    label = {
        "outcome": "tp_first",
        "is_win": True,
        "entry_time": DETECTED,
        "exit_time": DETECTED,
        "exit_price": 110.0,
        "realized_r": 2.0,
        "realized_r_net": 1.9,
        "mfe_r": 2.0,
        "mae_r": 0.2,
        "bars_to_entry": 1,
        "bars_held": 3,
        "end_time": DETECTED,
        "resolution": "bar",
    }
    assert list(base) == list(BASE_COLUMNS) and list(label) == list(LABEL_COLUMNS)
    values = {**base, **label, **changes}
    stored = {"atr": 1.5, "is_long": 1.0} if features is None else features
    return (*values.values(), json.dumps(stored))


class TestBatchTable:
    def test_columns_are_base_then_every_feature_then_labels(self) -> None:
        frame = batch_table([row()], FEATURES)

        assert frame.columns == [
            *BASE_COLUMNS,
            *(f"{FEATURE_PREFIX}{name}" for name in FEATURES),
            *(f"{LABEL_PREFIX}{name}" for name in LABEL_COLUMNS),
        ]

    def test_feature_the_sample_does_not_have_is_null_not_zero(self) -> None:
        frame = batch_table([row()], FEATURES)

        assert frame.row(0, named=True)["feature_cond_after_sweep"] is None
        assert frame.row(0, named=True)["feature_atr"] == 1.5

    def test_columns_do_not_depend_on_which_samples_are_in_the_batch(self) -> None:
        with_condition = batch_table([row(features={"cond_after_sweep": 1.0})], FEATURES)
        without = batch_table([row(features={"atr": 2.0})], FEATURES)

        assert with_condition.schema == without.schema

    def test_no_rows_still_gives_every_column_with_its_type(self) -> None:
        frame = batch_table([], FEATURES)

        assert frame.height == 0
        assert frame.schema == batch_table([row()], FEATURES).schema
        assert frame.schema["feature_atr"] == pl.Float64
        assert frame.schema["detected_at"] == pl.Datetime("us", "UTC")

    def test_sessions_are_joined_into_one_cell(self) -> None:
        frame = batch_table([row()], FEATURES)

        assert frame["sessions"].to_list() == ["london;london_killzone"]

    def test_missing_values_stay_missing(self) -> None:
        frame = batch_table(
            [row(is_win=None, exit_price=None, entry_time=None, sample_weight=None)], FEATURES
        )
        only = frame.row(0, named=True)

        assert (only["label_is_win"], only["label_exit_price"], only["sample_weight"]) == (
            None,
            None,
            None,
        )
        assert only["label_entry_time"] is None


class TestRender:
    def frames(self) -> list[pl.DataFrame]:
        return [batch_table([row("a"), row("b")], FEATURES), batch_table([row("c")], FEATURES)]

    def test_batches_become_one_parquet_file_in_order(self) -> None:
        content = render(self.frames(), FEATURES, ExportFormat.PARQUET)

        frame = pl.read_parquet(io.BytesIO(content))
        assert frame["setup_id"].to_list() == ["a", "b", "c"]
        assert frame.schema["feature_atr"] == pl.Float64

    def test_csv_has_one_header_and_utc_times(self) -> None:
        content = render(self.frames(), FEATURES, ExportFormat.CSV).decode()

        lines = content.strip().splitlines()
        assert len(lines) == 4
        assert lines[0].startswith("setup_id,symbol,")
        assert "2026-03-04T10:15:00Z" in lines[1]

    @pytest.mark.parametrize("file_format", list(ExportFormat))
    def test_export_without_rows_is_a_valid_file_with_every_column(
        self, file_format: ExportFormat
    ) -> None:
        content = render([], FEATURES, file_format)

        if file_format is ExportFormat.PARQUET:
            frame = pl.read_parquet(io.BytesIO(content))
        else:
            frame = pl.read_csv(io.BytesIO(content))
        assert frame.height == 0
        assert "feature_cond_after_sweep" in frame.columns
        assert "label_outcome" in frame.columns
