"""資料集的建置：讀取已收盤 K 線 → 偵測、特徵、標籤、切分 → 寫進資料庫並留下可追溯的資訊。"""

import threading
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from typing import Any

import pytest
from sqlalchemy import create_engine, delete, func, select, text
from sqlalchemy.orm import Session
from sqlalchemy.pool import NullPool

from app.core.config import Settings
from app.core.jobs import JobStatus
from app.database.base import Base
from app.database.locks import uuid_lock_key
from app.models import (
    DatasetVersion,
    DetectedSetupRecord,
    FeatureDataset,
    FeatureRecord,
    FundingRateRecord,
    LabelRecord,
    MarketCandle,
    TradingSymbol,
)
from app.modules.datasets.recipe import DATASET_VERSION, DatasetRecipe
from app.modules.datasets.records import label_record
from app.modules.features.extractor import FEATURE_VERSION
from app.modules.labels.types import LABEL_VERSION
from app.modules.setups.definition import SETUP_VERSION
from app.modules.smc.config import RULE_VERSION
from app.repositories.market_data import find_symbol
from app.services import dataset_build
from app.services.bootstrap import ensure_reference_data
from app.services.dataset_build import (
    DatasetAlreadyBuildingError,
    DatasetBuildError,
    DatasetVersionNotFoundError,
    build_dataset,
    create_dataset_version,
    fail_interrupted_builds,
)
from app.services.job_runner import INTERNAL_ERROR_MESSAGE, reopen
from tests.fixtures.analysis import store_bars
from tests.fixtures.bars import BAR_START, make_bar
from tests.fixtures.dataset_db import (
    BTC,
    ETH,
    H1,
    M5,
    M15,
    RANGE_END,
    RANGE_START,
    make_recipe,
    pipeline_output,
    store_series,
)

pytestmark = pytest.mark.integration

MAX_BARS = 100_000
CONTENT_MODELS: tuple[type[Base], ...] = (DetectedSetupRecord, FeatureRecord, LabelRecord)


@pytest.fixture
def symbols(db_session: Session, settings: Settings) -> dict[str, TradingSymbol]:
    ensure_reference_data(db_session, settings)
    found = {name: find_symbol(db_session, settings.default_exchange, name) for name in (BTC, ETH)}
    assert all(found.values())
    return found  # type: ignore[return-value]


@pytest.fixture
def bitcoin(db_session: Session, symbols: dict[str, TradingSymbol]) -> TradingSymbol:
    """已經存好 5m / 15m / 1H K 線的 BTC。"""
    store_series(db_session, symbols[BTC].id)
    return symbols[BTC]


def new_version(
    session: Session, recipe: DatasetRecipe | None = None, name: str = "test-set"
) -> DatasetVersion:
    return create_dataset_version(
        session,
        name=name,
        description="整合測試",
        recipe=recipe or make_recipe(),
        requested_by="tester",
    )


def execute(session: Session, version: DatasetVersion, **options: Any) -> DatasetVersion:
    return build_dataset(session, version.id, **{"max_bars": MAX_BARS, **options})


def row_counts(session: Session, version: DatasetVersion) -> dict[str, int]:
    return {
        model.__tablename__: session.scalar(
            select(func.count())
            .select_from(model)
            .where(model.dataset_version_id == version.id)  # type: ignore[attr-defined]
        )
        or 0
        for model in CONTENT_MODELS
    }


def check_named(version: DatasetVersion, name: str) -> dict[str, Any]:
    assert version.quality is not None
    (found,) = [item for item in version.quality if item["name"] == name]
    return found


# ---- 建立版本 ----
def test_new_version_starts_as_pending_with_the_full_recipe(db_session: Session) -> None:
    recipe = make_recipe()

    version = new_version(db_session, recipe)

    assert (version.status, version.version, version.attempts) == (JobStatus.PENDING, 1, 0)
    assert version.recipe == recipe.to_dict()
    assert version.recipe_fingerprint == recipe.fingerprint()
    assert (version.exchange, version.symbols) == ("okx", [BTC])
    assert (version.range_start, version.range_end) == (RANGE_START, RANGE_END)


def test_version_records_the_version_of_every_module(db_session: Session) -> None:
    version = new_version(db_session)

    assert (
        version.rule_version,
        version.setup_version,
        version.feature_version,
        version.label_version,
        version.dataset_version,
    ) == (RULE_VERSION, SETUP_VERSION, FEATURE_VERSION, LABEL_VERSION, DATASET_VERSION)


def test_same_name_adds_the_next_version_of_the_same_dataset(db_session: Session) -> None:
    first = new_version(db_session, name="alpha")
    second = new_version(db_session, name="alpha")
    other = new_version(db_session, name="beta")

    assert (first.version, second.version, other.version) == (1, 2, 1)
    assert first.dataset_id == second.dataset_id != other.dataset_id


def test_concurrent_requests_for_the_same_name_get_consecutive_versions(
    migrated_database: str,
) -> None:
    """同名的資料集同時被建立：每個請求各自的連線、各自 commit，版本號連續、不重複。

    這個測試需要真的 commit（其他測試都包在會 rollback 的交易裡），結束時自己清掉。
    """
    workers = 8
    name = f"race-{uuid.uuid4().hex[:12]}"
    engine = create_engine(migrated_database, poolclass=NullPool)
    ready = threading.Barrier(workers)

    def create(_: int) -> int:
        with Session(engine) as session:
            ready.wait(timeout=30)
            version = create_dataset_version(
                session, name=name, description=None, recipe=make_recipe(), requested_by="tester"
            )
            session.commit()
            return version.version

    try:
        with ThreadPoolExecutor(max_workers=workers) as pool:
            numbers = list(pool.map(create, range(workers)))
        with Session(engine) as session:
            datasets = session.scalars(
                select(FeatureDataset).where(FeatureDataset.name == name)
            ).all()
    finally:
        with Session(engine) as session:
            session.execute(delete(FeatureDataset).where(FeatureDataset.name == name))
            session.commit()
        engine.dispose()

    assert sorted(numbers) == list(range(1, workers + 1))
    assert len(datasets) == 1


@pytest.mark.parametrize("name", ["", "has space", "-leading", "a" * 65, "路徑/../x"])
def test_dataset_name_must_be_a_simple_identifier(db_session: Session, name: str) -> None:
    with pytest.raises(ValueError, match="名稱"):
        new_version(db_session, name=name)


# ---- 建置的內容 ----
def test_build_stores_setups_features_and_labels(
    db_session: Session, bitcoin: TradingSymbol
) -> None:
    version = execute(db_session, new_version(db_session))

    counts = row_counts(db_session, version)
    assert version.status == JobStatus.SUCCEEDED
    assert (version.attempts, version.error_message) == (1, None)
    assert counts["detected_setups"] == version.setup_count > 50
    assert counts["feature_records"] == counts["labels"] == version.sample_count > 50


def test_stored_content_is_exactly_what_the_pipeline_produced(
    db_session: Session, bitcoin: TradingSymbol
) -> None:
    recipe = make_recipe()
    expected = pipeline_output(db_session, recipe, {BTC: bitcoin.id})

    version = execute(db_session, new_version(db_session, recipe))

    assert version.content_checksum == expected.checksum
    rows = db_session.execute(
        select(DetectedSetupRecord, FeatureRecord, LabelRecord)
        .join(FeatureRecord, FeatureRecord.setup_ref == DetectedSetupRecord.id)
        .join(LabelRecord, LabelRecord.setup_ref == DetectedSetupRecord.id)
        .where(DetectedSetupRecord.dataset_version_id == version.id)
        .order_by(DetectedSetupRecord.detected_at, DetectedSetupRecord.setup_id)
    ).all()
    samples = sorted(
        (item for item in expected.samples if item.is_valid),
        key=lambda item: (item.setup.detected_at, item.setup.setup_id),
    )
    assert len(rows) == len(samples)
    for (setup, features, label), item in zip(rows, samples, strict=True):
        assert item.label is not None
        wanted = label_record(item.label)
        assert setup.setup_id == item.setup.setup_id
        assert (setup.detected_at, setup.direction) == (
            item.setup.detected_at,
            item.setup.direction.value,
        )
        assert setup.entry_price == pytest.approx(item.setup.entry_price, abs=1e-9)
        assert setup.stop_loss == pytest.approx(item.setup.stop_loss, abs=1e-9)
        assert setup.take_profit == pytest.approx(item.setup.take_profit, abs=1e-9)
        assert setup.reference_price == pytest.approx(item.setup.reference_price, abs=1e-9)
        assert setup.sessions == list(item.sample.sessions)
        assert setup.conditions == dict(item.setup.conditions)
        assert features.values == item.sample.features
        assert features.timestamp == item.setup.detected_at
        assert (label.outcome, label.resolution) == (wanted["outcome"], wanted["resolution"])
        assert (label.realized_r, label.mfe_r, label.mae_r) == (
            item.label.realized_r,
            item.label.mfe_r,
            item.label.mae_r,
        )
        assert label.label_end_time == item.label.label_end_time
        assert label.split == (item.role.value if item.role else None)
        assert label.sample_weight == item.weight


def test_feature_rows_carry_their_versions(db_session: Session, bitcoin: TradingSymbol) -> None:
    version = execute(db_session, new_version(db_session))

    record = db_session.scalars(
        select(FeatureRecord).where(FeatureRecord.dataset_version_id == version.id).limit(1)
    ).one()
    label = db_session.scalars(
        select(LabelRecord).where(LabelRecord.dataset_version_id == version.id).limit(1)
    ).one()

    assert record.feature_version == FEATURE_VERSION
    assert record.source_data_version == version.source_data_version
    assert (record.symbol_id, record.timeframe) == (bitcoin.id, "15m")
    assert label.label_version == LABEL_VERSION


def test_only_setups_detected_inside_the_range_are_stored(
    db_session: Session, bitcoin: TradingSymbol
) -> None:
    version = execute(db_session, new_version(db_session))

    earliest, latest = db_session.execute(
        select(
            func.min(DetectedSetupRecord.detected_at), func.max(DetectedSetupRecord.detected_at)
        ).where(DetectedSetupRecord.dataset_version_id == version.id)
    ).one()

    assert earliest >= RANGE_START
    assert latest < RANGE_END


def test_labels_never_start_before_their_setup(db_session: Session, bitcoin: TradingSymbol) -> None:
    version = execute(db_session, new_version(db_session))

    early = db_session.scalar(
        select(func.count())
        .select_from(LabelRecord)
        .join(DetectedSetupRecord, DetectedSetupRecord.id == LabelRecord.setup_ref)
        .where(
            LabelRecord.dataset_version_id == version.id,
            LabelRecord.entry_time <= DetectedSetupRecord.detected_at,
        )
    )

    assert early == 0


# ---- 可追溯的資訊 ----
def test_version_records_which_data_was_used(db_session: Session, bitcoin: TradingSymbol) -> None:
    version = execute(db_session, new_version(db_session))

    assert version.source_data is not None
    used = version.source_data["symbols"][BTC]["series"]
    # 讀取的範圍從暖機起點到「範圍結尾 + 等待成交與持有的時間」
    assert version.source_data["load_start"] == BAR_START.isoformat()
    assert set(used) == {"5m", "15m", "1H"}
    assert used["15m"]["first_bar_time"] == BAR_START.isoformat()
    assert used["15m"]["missing_bars"] == 0
    assert len(used["15m"]["checksum"]) == 64
    assert used["5m"]["bars"] == 3 * used["15m"]["bars"]
    assert version.source_data_version is not None and len(version.source_data_version) == 64
    assert version.source_data["symbols"][BTC]["funding_rates"]["count"] == 0


def test_warmup_bars_are_processed_but_yield_no_setups(
    db_session: Session, bitcoin: TradingSymbol
) -> None:
    version = execute(db_session, new_version(db_session))

    assert version.source_data is not None
    processed = version.source_data["bars_processed"][BTC]
    in_range = (RANGE_END - RANGE_START) // M15.delta
    assert processed["15m"] > in_range
    assert set(processed) == {"15m", "1H"}  # 5m 只用來判斷先後，不進規則引擎


def test_same_recipe_and_data_give_the_same_checksums(
    db_session: Session, bitcoin: TradingSymbol
) -> None:
    first = execute(db_session, new_version(db_session))
    second = execute(db_session, new_version(db_session))

    assert second.version == 2
    assert second.content_checksum == first.content_checksum
    assert second.source_data_version == first.source_data_version
    assert second.recipe_fingerprint == first.recipe_fingerprint
    assert second.statistics == first.statistics


def test_checksums_change_when_the_candles_differ(
    db_session: Session, symbols: dict[str, TradingSymbol]
) -> None:
    store_series(db_session, symbols[BTC].id, seed=11)
    first = execute(db_session, new_version(db_session))
    # 已收盤的 K 線不會被覆寫，所以先刪掉再寫入：同樣的時間、不同的價格
    db_session.execute(delete(MarketCandle).where(MarketCandle.symbol_id == symbols[BTC].id))
    store_series(db_session, symbols[BTC].id, seed=12)

    second = execute(db_session, new_version(db_session))

    assert second.source_data_version != first.source_data_version
    assert second.content_checksum != first.content_checksum
    assert second.recipe_fingerprint == first.recipe_fingerprint


def test_unclosed_candles_are_never_used(db_session: Session, bitcoin: TradingSymbol) -> None:
    first = execute(db_session, new_version(db_session))
    # 資料結尾之後一根還沒收盤、價格離譜的 K 線
    forming = make_bar(1200, 100.0, 500.0, 1.0, 250.0, timeframe=M15)
    store_bars(db_session, bitcoin.id, [forming], timeframe=M15, is_closed=False)

    second = execute(db_session, new_version(db_session))

    assert second.source_data_version == first.source_data_version
    assert second.content_checksum == first.content_checksum


def test_two_symbols_are_split_together_by_time(
    db_session: Session, symbols: dict[str, TradingSymbol]
) -> None:
    store_series(db_session, symbols[BTC].id, seed=11)
    store_series(db_session, symbols[ETH].id, seed=12)
    recipe = make_recipe((BTC, ETH))

    version = execute(db_session, new_version(db_session, recipe))

    rows = db_session.execute(
        select(LabelRecord.split, DetectedSetupRecord.symbol_id, DetectedSetupRecord.detected_at)
        .join(DetectedSetupRecord, DetectedSetupRecord.id == LabelRecord.setup_ref)
        .where(LabelRecord.dataset_version_id == version.id)
    ).all()
    by_split: dict[str, list[Any]] = {}
    for split, symbol_id, detected_at in rows:
        by_split.setdefault(split, []).append((detected_at, symbol_id))
    assert {symbol_id for _, symbol_id in by_split["train"]} == {symbols[BTC].id, symbols[ETH].id}
    assert max(by_split["train"])[0] <= min(by_split["validation"])[0]
    assert max(by_split["validation"])[0] <= min(by_split["test"])[0]
    assert (
        version.content_checksum
        == pipeline_output(
            db_session, recipe, {name: row.id for name, row in symbols.items()}
        ).checksum
    )


# ---- 統計與品質檢查 ----
def test_statistics_and_quality_are_stored(db_session: Session, bitcoin: TradingSymbol) -> None:
    version = execute(db_session, new_version(db_session))

    assert version.statistics is not None
    assert version.statistics["setups"]["total"] == version.setup_count
    assert version.statistics["samples"]["overall"]["samples"] == version.sample_count
    assert version.statistics["splits"]["available"] is True
    assert version.statistics["features"]["definition_specific"]  # 六個模型各有自己的條件特徵
    assert check_named(version, "feature_schema")["status"] == "pass"
    assert check_named(version, "split")["status"] == "pass"
    assert check_named(version, "split_leakage")["status"] == "pass"
    assert check_named(version, "source_gaps")["status"] == "pass"
    assert check_named(version, "source_coverage")["status"] == "pass"
    assert check_named(version, "lower_timeframe_data")["status"] == "pass"
    # 測試資料沒有資金費率：如實提醒，整體結果是 warn
    assert check_named(version, "funding_data")["status"] == "warn"
    assert version.quality_status == "warn"


def test_funding_rates_known_at_detection_become_a_feature(
    db_session: Session, bitcoin: TradingSymbol
) -> None:
    db_session.add_all(
        FundingRateRecord(
            symbol_id=bitcoin.id,
            funding_time=BAR_START + timedelta(hours=8 * index),
            funding_rate=0.0001 * (index % 5 + 1),
            source="test",
        )
        for index in range(40)
    )
    db_session.flush()

    version = execute(db_session, new_version(db_session))

    values = db_session.scalars(
        select(FeatureRecord.values).where(FeatureRecord.dataset_version_id == version.id)
    ).all()
    assert all(row["funding_rate"] is not None for row in values)
    assert check_named(version, "funding_data")["status"] == "pass"
    assert version.source_data is not None
    assert version.source_data["symbols"][BTC]["funding_rates"]["count"] == 33  # 到範圍結尾為止


def test_missing_lower_timeframe_falls_back_to_conservative_labels(
    db_session: Session, symbols: dict[str, TradingSymbol]
) -> None:
    store_series(db_session, symbols[BTC].id, skip=(M5,))

    version = execute(db_session, new_version(db_session))

    resolutions = set(
        db_session.scalars(
            select(LabelRecord.resolution).where(LabelRecord.dataset_version_id == version.id)
        )
    )
    assert version.status == JobStatus.SUCCEEDED
    assert "lower_timeframe" not in resolutions
    assert check_named(version, "lower_timeframe_data")["status"] == "warn"
    assert version.source_data is not None
    assert version.source_data["symbols"][BTC]["series"]["5m"]["bars"] == 0


def test_missing_candles_are_reported(db_session: Session, bitcoin: TradingSymbol) -> None:
    hole_start = BAR_START + timedelta(days=5)
    db_session.execute(
        delete(MarketCandle).where(
            MarketCandle.symbol_id == bitcoin.id,
            MarketCandle.timeframe == "15m",
            MarketCandle.open_time >= hole_start,
            MarketCandle.open_time < hole_start + 6 * M15.delta,
        )
    )

    version = execute(db_session, new_version(db_session))

    assert version.source_data is not None
    assert version.source_data["symbols"][BTC]["series"]["15m"]["missing_bars"] == 6
    found = check_named(version, "source_gaps")
    assert found["status"] == "warn"
    assert "缺 6 根" in found["detail"]


def test_data_that_starts_late_or_ends_early_is_reported(
    db_session: Session, bitcoin: TradingSymbol
) -> None:
    recipe = make_recipe(warmup_days=30, end=BAR_START + timedelta(days=20))

    version = execute(db_session, new_version(db_session, recipe))

    found = check_named(version, "source_coverage")
    assert found["status"] == "warn"
    assert "暖機資料不足" in found["detail"]
    assert "資料只到" in found["detail"]


# ---- 失敗 ----
def test_build_without_any_candle_fails_with_a_clear_message(
    db_session: Session, symbols: dict[str, TradingSymbol]
) -> None:
    version = new_version(db_session)

    with pytest.raises(DatasetBuildError, match="沒有已收盤的 K 線"):
        execute(db_session, version)

    assert version.status == JobStatus.FAILED
    assert "沒有已收盤的 K 線" in (version.error_message or "")
    assert version.finished_at is not None
    assert sum(row_counts(db_session, version).values()) == 0


def test_range_without_candles_fails_even_if_warmup_data_exists(
    db_session: Session, bitcoin: TradingSymbol
) -> None:
    recipe = make_recipe(
        start=BAR_START + timedelta(days=13), end=BAR_START + timedelta(days=14), warmup_days=5
    )

    with pytest.raises(DatasetBuildError, match="指定的範圍"):
        execute(db_session, new_version(db_session, recipe))


def test_missing_bias_timeframe_fails(
    db_session: Session, symbols: dict[str, TradingSymbol]
) -> None:
    store_series(db_session, symbols[BTC].id, skip=(H1,))

    with pytest.raises(DatasetBuildError, match="1H"):
        execute(db_session, new_version(db_session))


def test_symbol_that_does_not_exist_fails(db_session: Session, bitcoin: TradingSymbol) -> None:
    version = new_version(db_session, make_recipe(("SOL-USDT-SWAP",)))

    with pytest.raises(DatasetBuildError, match="找不到標的 SOL-USDT-SWAP"):
        execute(db_session, version)


def test_build_over_the_bar_limit_fails_before_reading(
    db_session: Session, bitcoin: TradingSymbol
) -> None:
    version = new_version(db_session)

    with pytest.raises(DatasetBuildError, match="超過上限 100 根"):
        execute(db_session, version, max_bars=100)

    assert version.status == JobStatus.FAILED


def test_build_that_exceeds_the_time_limit_leaves_nothing(
    db_session: Session, bitcoin: TradingSymbol
) -> None:
    version = new_version(db_session)

    with pytest.raises(DatasetBuildError, match="時間上限"):
        execute(db_session, version, time_limit_seconds=0)

    assert version.status == JobStatus.FAILED
    assert "時間上限" in (version.error_message or "")
    assert sum(row_counts(db_session, version).values()) == 0


def test_build_that_runs_out_of_time_midway_leaves_nothing(
    db_session: Session, bitcoin: TradingSymbol, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls: list[float | None] = []

    def deadline_after_the_first_check(started: float, limit: float | None) -> None:
        calls.append(limit)
        if len(calls) > 1:  # 第一次是讀資料之前；之後的都發生在逐根處理 K 線的途中
            raise DatasetBuildError("資料集建置超過時間上限（5 秒）已停止")

    monkeypatch.setattr(dataset_build, "_check_deadline", deadline_after_the_first_check)
    version = new_version(db_session)

    with pytest.raises(DatasetBuildError, match="時間上限"):
        execute(db_session, version, time_limit_seconds=5)

    assert calls == [5, 5]
    assert version.status == JobStatus.FAILED
    assert "時間上限" in (version.error_message or "")
    assert sum(row_counts(db_session, version).values()) == 0


def test_build_stopped_by_the_worker_fails_with_a_clear_message_and_leaves_nothing(
    db_session: Session, bitcoin: TradingSymbol, monkeypatch: pytest.MonkeyPatch
) -> None:
    class WorkerSaysStop(Exception):
        """執行環境用來表示「時間到了」的例外（例如 Celery 的 SoftTimeLimitExceeded）。"""

    def stopped_while_summarising(*_: object) -> dict[str, Any]:
        raise WorkerSaysStop

    # 統計在寫入樣本之後才計算：被停下來時已經有內容送進資料庫
    monkeypatch.setattr(dataset_build, "dataset_statistics", stopped_while_summarising)
    version = new_version(db_session)

    with pytest.raises(DatasetBuildError, match="時間上限"):
        execute(db_session, version, stop_errors=(WorkerSaysStop,))

    assert version.status == JobStatus.FAILED
    assert "時間上限" in (version.error_message or "")
    assert sum(row_counts(db_session, version).values()) == 0


def test_inconsistent_content_is_reported_as_a_build_failure(
    db_session: Session, bitcoin: TradingSymbol, monkeypatch: pytest.MonkeyPatch
) -> None:
    def broken_assemble(*_: object) -> None:
        raise ValueError("Setup 編號重複：abc")

    monkeypatch.setattr(dataset_build, "assemble", broken_assemble)
    version = new_version(db_session)

    with pytest.raises(DatasetBuildError, match="資料集的內容有問題：Setup 編號重複"):
        execute(db_session, version)

    assert version.status == JobStatus.FAILED


def test_unexpected_error_leaves_no_partial_content_and_hides_internal_details(
    db_session: Session, bitcoin: TradingSymbol, monkeypatch: pytest.MonkeyPatch
) -> None:
    def failing_statistics(*_: object) -> dict[str, Any]:
        raise RuntimeError("secret internal detail")

    # 統計在寫入樣本之後才計算：失敗時已經有內容送進資料庫
    monkeypatch.setattr(dataset_build, "dataset_statistics", failing_statistics)
    version = new_version(db_session)

    with pytest.raises(RuntimeError):
        execute(db_session, version)

    assert version.status == JobStatus.FAILED
    assert version.error_message == f"RuntimeError：{INTERNAL_ERROR_MESSAGE}"
    assert "secret" not in (version.error_message or "")
    assert sum(row_counts(db_session, version).values()) == 0
    assert version.content_checksum is None


def test_recipe_stored_for_another_module_version_is_refused(
    db_session: Session, bitcoin: TradingSymbol
) -> None:
    version = new_version(db_session)
    version.recipe = {**version.recipe, "versions": {**version.recipe["versions"], "label": "0.1"}}
    db_session.flush()

    with pytest.raises(DatasetBuildError, match="版本不符"):
        execute(db_session, version)


def test_recipe_that_no_longer_matches_its_fingerprint_is_refused(
    db_session: Session, bitcoin: TradingSymbol
) -> None:
    version = new_version(db_session)
    version.recipe = {**version.recipe, "warmup_days": 1}
    db_session.flush()

    with pytest.raises(DatasetBuildError, match="識別碼不符"):
        execute(db_session, version)


# ---- 重新執行、同時執行、中斷 ----
def test_finished_build_is_not_executed_again(db_session: Session, bitcoin: TradingSymbol) -> None:
    version = execute(db_session, new_version(db_session))
    finished_at = version.finished_at

    again = execute(db_session, version)

    assert (again.attempts, again.finished_at) == (1, finished_at)


def test_failed_build_can_be_retried_after_the_data_arrives(
    db_session: Session, symbols: dict[str, TradingSymbol]
) -> None:
    version = new_version(db_session)
    with pytest.raises(DatasetBuildError):
        execute(db_session, version)
    store_series(db_session, symbols[BTC].id)
    reopen(version)
    db_session.flush()

    execute(db_session, version)

    assert (version.status, version.attempts, version.error_message) == (
        JobStatus.SUCCEEDED,
        2,
        None,
    )
    assert version.setup_count > 0


def test_failed_build_is_not_executed_again_by_another_message(
    db_session: Session, symbols: dict[str, TradingSymbol]
) -> None:
    """同一個版本的訊息多送了幾則（重複按 retry、佇列重新投遞）：失敗的建置不會因此重跑。"""
    version = new_version(db_session)
    with pytest.raises(DatasetBuildError):
        execute(db_session, version)
    failure = (version.error_message, version.finished_at)
    store_series(db_session, symbols[BTC].id)

    again = execute(db_session, version)

    assert (again.status, again.attempts) == (JobStatus.FAILED, 1)
    assert (again.error_message, again.finished_at) == failure


def test_build_in_progress_elsewhere_is_not_started_twice(
    db_session: Session, bitcoin: TradingSymbol
) -> None:
    version = new_version(db_session)
    worker = db_session.get_bind().engine.connect()
    try:
        worker.execute(text("SELECT pg_advisory_lock(:key)"), {"key": uuid_lock_key(version.id)})

        with pytest.raises(DatasetAlreadyBuildingError):
            execute(db_session, version)
    finally:
        worker.close()

    assert (version.status, version.attempts) == (JobStatus.PENDING, 0)


def test_unknown_version_is_reported(db_session: Session) -> None:
    with pytest.raises(DatasetVersionNotFoundError):
        build_dataset(db_session, uuid.uuid4(), max_bars=MAX_BARS)


def test_build_left_running_by_a_dead_worker_is_marked_failed(db_session: Session) -> None:
    version = new_version(db_session)
    untouched = new_version(db_session)
    version.status = JobStatus.RUNNING.value
    db_session.flush()

    marked = fail_interrupted_builds(db_session)

    assert marked == [version.id]
    assert version.status == JobStatus.FAILED
    assert "中斷" in (version.error_message or "")
    assert untouched.status == JobStatus.PENDING


def test_build_that_is_still_being_executed_is_left_alone(db_session: Session) -> None:
    version = new_version(db_session)
    version.status = JobStatus.RUNNING.value
    db_session.flush()
    worker = db_session.get_bind().engine.connect()
    try:
        worker.execute(text("SELECT pg_advisory_lock(:key)"), {"key": uuid_lock_key(version.id)})

        marked = fail_interrupted_builds(db_session)
    finally:
        worker.close()

    assert marked == []
    assert version.status == JobStatus.RUNNING


def test_interrupted_build_can_be_executed_again(
    db_session: Session, bitcoin: TradingSymbol
) -> None:
    version = new_version(db_session)
    version.status = JobStatus.RUNNING.value
    version.attempts = 1
    db_session.flush()
    fail_interrupted_builds(db_session)
    reopen(version)
    db_session.flush()

    execute(db_session, version)

    assert (version.status, version.attempts, version.error_message) == (
        JobStatus.SUCCEEDED,
        2,
        None,
    )


# ---- 刪除 ----
def test_deleting_a_dataset_removes_its_versions_and_content(
    db_session: Session, bitcoin: TradingSymbol
) -> None:
    version = execute(db_session, new_version(db_session))
    dataset = db_session.get(FeatureDataset, version.dataset_id)
    assert dataset is not None and sum(row_counts(db_session, version).values()) > 0

    db_session.delete(dataset)
    db_session.flush()

    assert sum(row_counts(db_session, version).values()) == 0
    assert db_session.scalar(select(func.count()).select_from(DatasetVersion)) == 0
