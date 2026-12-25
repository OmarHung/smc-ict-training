"""資料集的建置（在 worker 內以同步方式進行）。

一次建置 = 一份固定的配方 + 資料庫裡已收盤的市場資料。流程：

1. 還原配方（建立時就完整存下來，之後執行用的就是這一份），確認它與識別碼相符。
2. 每個商品：讀取市場資料 → 偵測 Setup → 擷取成立當下的特徵 → 產生標籤（見 `builder.py`）。
3. 所有商品一起：篩選、依時間切分、計算權重與內容雜湊（見 `assembly.py`）。
4. 寫入 Setup、特徵、標籤，並記下可追溯的資訊：實際使用的資料（範圍、根數、缺漏、雜湊）、
   統計與品質檢查的結果。

執行的流程（同時只有一個執行者、成功才 commit、失敗與中斷如實標記）見 `job_runner.py`。
"""

import logging
import re
import time
import uuid
from collections.abc import Callable, Sequence

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from app.core.jobs import JobStatus
from app.models import DatasetVersion, FeatureDataset, TradingSymbol
from app.modules.datasets.assembly import assemble
from app.modules.datasets.builder import BuildAborted, SymbolBuild, build_symbol
from app.modules.datasets.quality import overall_status, quality_checks
from app.modules.datasets.recipe import DatasetRecipe, current_versions
from app.modules.datasets.recipe_io import recipe_from_dict
from app.modules.datasets.statistics import dataset_statistics
from app.repositories.analysis import closed_candle_count_stmt
from app.repositories.datasets import next_version_number, write_samples
from app.repositories.market_data import find_symbol
from app.services.dataset_source import (
    SourceDataError,
    SymbolSource,
    load_range,
    load_symbol_source,
    source_checks,
    source_data_version,
)
from app.services.job_runner import JobKind, fail_interrupted_jobs, run_job

logger = logging.getLogger(__name__)

INTERRUPTED_MESSAGE = (
    "執行中斷：worker 在資料集建置完成前停止，沒有留下任何內容。請重新執行這次建置"
)
DATASET_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,63}")
MAX_DESCRIPTION_LENGTH = 2000


class DatasetBuildError(Exception):
    """可以直接告訴使用者的建置錯誤（訊息不含內部細節）。"""


class DatasetVersionNotFoundError(LookupError):
    pass


class DatasetAlreadyBuildingError(RuntimeError):
    """同一個資料集版本正由另一個執行者建置中。"""


STOPPED_BY_WORKER_MESSAGE = (
    "資料集建置超過時間上限，已被 worker 停止，沒有留下任何內容。"
    "請縮小時間範圍或減少商品後重新執行"
)

DATASET_JOB = JobKind(
    model=DatasetVersion,
    noun="資料集建置",
    user_error=DatasetBuildError,
    not_found=DatasetVersionNotFoundError,
    already_running=DatasetAlreadyBuildingError,
    interrupted_message=INTERRUPTED_MESSAGE,
)


def create_dataset_version(
    session: Session,
    *,
    name: str,
    description: str | None,
    recipe: DatasetRecipe,
    requested_by: str,
) -> DatasetVersion:
    """建立一個待建置的資料集版本。同名的資料集已經存在時，新增的是它的下一個版本。"""
    if DATASET_NAME.fullmatch(name) is None:
        raise ValueError(
            "資料集名稱只能用英數字、底線、點、連字號（開頭必須是英數字），最多 64 個字元"
        )
    if description is not None and len(description) > MAX_DESCRIPTION_LENGTH:
        raise ValueError(f"說明最多 {MAX_DESCRIPTION_LENGTH} 個字元")
    # 兩個請求同時建立同名的資料集時，後到的那一個會等前一個結束，再接著建立下一個版本
    session.execute(
        pg_insert(FeatureDataset)
        .values(id=uuid.uuid4(), name=name, description=description, created_by=requested_by)
        .on_conflict_do_nothing(index_elements=[FeatureDataset.name])
    )
    dataset = session.scalars(
        select(FeatureDataset).where(FeatureDataset.name == name).with_for_update()
    ).one()
    if description is not None:
        dataset.description = description
    versions = current_versions()
    version = DatasetVersion(
        id=uuid.uuid4(),
        dataset_id=dataset.id,
        version=next_version_number(session, dataset.id),
        status=JobStatus.PENDING.value,
        recipe=recipe.to_dict(),
        recipe_fingerprint=recipe.fingerprint(),
        rule_version=versions["rule"],
        setup_version=versions["setup"],
        feature_version=versions["feature"],
        label_version=versions["label"],
        dataset_version=versions["dataset"],
        exchange=recipe.exchange,
        symbols=list(recipe.symbols),
        range_start=recipe.start,
        range_end=recipe.end,
        setup_count=0,
        sample_count=0,
        attempts=0,
        requested_by=requested_by,
    )
    session.add(version)
    session.flush()
    return version


def build_dataset(
    session: Session,
    version_id: uuid.UUID,
    *,
    max_bars: int,
    time_limit_seconds: float | None = None,
    stop_errors: tuple[type[Exception], ...] = (),
) -> DatasetVersion:
    """建置資料集版本。失敗時把狀態與錯誤訊息寫回，再把例外往上拋。

    已經結束的版本（建好或失敗）不會因為又收到一則訊息就重跑；失敗的版本要先由使用者
    要求重試（改回 pending）才會再執行。
    `stop_errors`：執行環境用來表示「時間到了」的例外（例如 Celery 的軟性時間上限）。
    建置自己的時間檢查只在逐根處理與產生標籤時進行；卡在其他地方（例如等資料庫）而被
    執行環境停下來時，同樣留下清楚的失敗訊息，而不是停在 running。
    """

    def execute(version: DatasetVersion, started: float) -> None:
        try:
            _execute(session, version, max_bars, started, time_limit_seconds)
        except stop_errors as exc:
            raise DatasetBuildError(STOPPED_BY_WORKER_MESSAGE) from exc

    return run_job(session, DATASET_JOB, version_id, execute)


def fail_interrupted_builds(session: Session) -> list[uuid.UUID]:
    """把「狀態是 running、卻沒有任何執行者」的建置標成失敗；回傳被標記的版本。"""
    return fail_interrupted_jobs(session, DATASET_JOB)


def _restore_recipe(version: DatasetVersion) -> DatasetRecipe:
    try:
        recipe = recipe_from_dict(version.recipe)
    except ValueError as exc:
        raise DatasetBuildError(f"這個版本儲存的配方無法使用：{exc}") from exc
    if recipe.fingerprint() != version.recipe_fingerprint:
        # 配方在建立之後被改過或損毀：內容就不再是這個識別碼所代表的那一種建置方式
        raise DatasetBuildError("這個版本儲存的配方與它的識別碼不符，無法確定原本的建置方式")
    return recipe


def _check_deadline(started: float, limit: float | None) -> None:
    if limit is not None and time.monotonic() - started >= limit:
        raise DatasetBuildError(
            f"資料集建置超過時間上限（{limit:g} 秒）已停止，沒有留下任何內容。"
            "請縮小時間範圍或減少商品後重新執行"
        )


def _require_symbols(session: Session, recipe: DatasetRecipe) -> list[TradingSymbol]:
    symbols: list[TradingSymbol] = []
    for name in recipe.symbols:
        found = find_symbol(session, recipe.exchange, name)
        if found is None:
            raise DatasetBuildError(f"找不到標的 {name}（交易所 {recipe.exchange}）")
        symbols.append(found)
    return symbols


def _require_bar_budget(
    session: Session, recipe: DatasetRecipe, symbols: Sequence[TradingSymbol], max_bars: int
) -> None:
    start, end = load_range(recipe)
    total = sum(
        session.scalar(closed_candle_count_stmt(symbol.id, timeframe, start, end)) or 0
        for symbol in symbols
        for timeframe in recipe.data_timeframes
    )
    if total > max_bars:
        raise DatasetBuildError(
            f"這次建置需要讀取 {total} 根 K 線，超過上限 {max_bars} 根；"
            "請縮小時間範圍、減少商品或 Setup 定義"
        )


def _build_symbol(
    recipe: DatasetRecipe, source: SymbolSource, check: Callable[[], None]
) -> SymbolBuild:
    def tick() -> None:
        try:
            check()
        except DatasetBuildError as exc:
            raise BuildAborted(str(exc)) from exc

    try:
        return build_symbol(
            source.symbol,
            source.series,
            definitions=recipe.definitions,
            configs=recipe.smc_configs,
            regime=recipe.regime,
            label=recipe.label,
            start=recipe.start,
            end=recipe.end,
            funding=source.funding,
            tick=tick,
        )
    except BuildAborted as exc:
        raise DatasetBuildError(str(exc)) from exc


def _execute(
    session: Session,
    version: DatasetVersion,
    max_bars: int,
    started: float,
    time_limit_seconds: float | None,
) -> None:
    def check() -> None:
        _check_deadline(started, time_limit_seconds)

    recipe = _restore_recipe(version)
    symbols = _require_symbols(session, recipe)
    _require_bar_budget(session, recipe, symbols, max_bars)

    sources: list[SymbolSource] = []
    builds: list[SymbolBuild] = []
    for symbol in symbols:
        check()
        try:
            source = load_symbol_source(session, recipe, symbol)
        except SourceDataError as exc:
            raise DatasetBuildError(str(exc)) from exc
        sources.append(source)
        builds.append(_build_symbol(recipe, source, check))
    check()

    try:
        dataset = assemble(recipe, builds)
    except ValueError as exc:
        raise DatasetBuildError(f"資料集的內容有問題：{exc}") from exc
    data_version = source_data_version(sources)
    symbol_ids = {symbol.symbol: symbol.id for symbol in symbols}
    write_samples(session, version.id, dataset.samples, symbol_ids, data_version)

    checks = (*quality_checks(dataset), *source_checks(recipe, sources))
    version.source_data = {
        "load_start": load_range(recipe)[0].isoformat(),
        "load_end": load_range(recipe)[1].isoformat(),
        "bars_processed": {
            build.symbol: {
                timeframe.value: count for timeframe, count in build.bars_processed.items()
            }
            for build in builds
        },
        "symbols": {source.symbol: source.to_dict() for source in sources},
    }
    version.source_data_version = data_version
    version.content_checksum = dataset.checksum
    version.setup_count = len(dataset.samples)
    version.sample_count = sum(item.is_valid for item in dataset.samples)
    version.statistics = dataset_statistics(dataset, recipe)
    version.quality = [item.to_dict() for item in checks]
    version.quality_status = overall_status(checks)
    logger.info(
        "資料集內容 version=%s setups=%d samples=%d quality=%s checksum=%s",
        version.id,
        version.setup_count,
        version.sample_count,
        version.quality_status,
        dataset.checksum[:16],
    )
