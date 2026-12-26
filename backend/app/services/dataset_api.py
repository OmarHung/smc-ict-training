"""Dataset API 的應用層流程（async）。只做查詢、建立與派送建置，不在 API 行程內執行建置。"""

import asyncio
import uuid
from dataclasses import dataclass
from datetime import UTC
from typing import Any

from fastapi import status
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import defer

from app.core.errors import AppError, NotFoundError
from app.core.jobs import JobStatus
from app.models import (
    DatasetVersion,
    DetectedSetupRecord,
    FeatureDataset,
    FeatureRecord,
    LabelRecord,
    TradingSymbol,
)
from app.modules.datasets.recipe import DatasetRecipe
from app.modules.datasets.recipe_io import recipe_from_dict
from app.modules.setups.definition_io import builtin_definitions
from app.repositories.analysis import closed_candle_count_stmt, newest_rows
from app.repositories.datasets import (
    SetupFilter,
    latest_version_for_symbol_stmt,
    sample_columns_stmt,
    samples_stmt,
    setups_stmt,
    versions_stmt,
)
from app.repositories.market_data import symbol_stmt
from app.schemas.dataset import (
    DatasetBuildRequest,
    DatasetStatisticsOut,
    DatasetVersionDetailOut,
    DatasetVersionOut,
    EntryZoneOut,
    ExportFormat,
    LabelOut,
    QualityCheckOut,
    SampleOut,
    SetupDefinitionOut,
    SetupOut,
)
from app.services.audit import record_audit
from app.services.dataset_build import create_dataset_version
from app.services.dataset_export import EXPORT_SELECT, MEDIA_TYPES, batch_table, render
from app.services.dataset_source import load_range, required_timeframes
from app.services.job_dispatch import JobDispatcher, dispatch_all
from app.services.job_runner import reopen_if_stopped
from app.workers.dataset_tasks import BUILD_DATASET_TASK

BUILD_AUDIT_ACTION = "dataset.build.request"
RETRY_AUDIT_ACTION = "dataset.build.retry"
# 404 的 `details.reason`：標的存在，但還沒有任何建好的資料集包含它（與「標的不存在」區分）
NO_COMPLETED_DATASET = {"reason": "NO_COMPLETED_DATASET"}
UNPROCESSABLE = status.HTTP_422_UNPROCESSABLE_CONTENT
TOO_MANY_REQUESTS = status.HTTP_429_TOO_MANY_REQUESTS
# 匯出是在記憶體裡組成一個檔案；超過這個筆數請用 split 或時間範圍分批匯出
MAX_EXPORT_ROWS = 50_000
# 從資料庫一批讀幾筆樣本：每一批轉成精簡的表格之後才讀下一批
EXPORT_BATCH_ROWS = 2_000
# 匯出不需要管理金鑰；同時進行的數量有上限，超過的直接回 429，記憶體用量才有界線。
# 「進行中」算到檔案送完為止：產生好的檔案在客戶端讀完之前都還佔著記憶體
MAX_CONCURRENT_EXPORTS = 2
EXPORT_FILENAME_TIME = "%Y%m%dT%H%M%SZ"
_EXPORT_SLOTS = asyncio.Semaphore(MAX_CONCURRENT_EXPORTS)
JOB_DESCRIPTION = "資料集建置"


@dataclass(frozen=True, slots=True)
class ExportFile:
    filename: str
    media_type: str
    content: bytes


class ExportSlot:
    """一個匯出名額。拿到的人要在檔案送完（或確定送不出去）之後歸還。"""

    __slots__ = ("_held", "_slots")

    def __init__(self, slots: asyncio.Semaphore) -> None:
        self._slots = slots
        self._held = True

    def release(self) -> None:
        """歸還名額。可以重複呼叫，只有第一次有作用。"""
        if self._held:
            self._held = False
            self._slots.release()


@dataclass(frozen=True, slots=True)
class VersionContext:
    """查詢 Setup 時所依據的資料集版本。"""

    version: DatasetVersion
    dataset: FeatureDataset
    symbol: str


# ---- 輸出格式 ----
def _version_fields(version: DatasetVersion, dataset: FeatureDataset) -> dict[str, Any]:
    return {
        "id": version.id,
        "dataset_id": dataset.id,
        "name": dataset.name,
        "description": dataset.description,
        "version": version.version,
        "status": version.status,
        "exchange": version.exchange,
        "symbols": version.symbols,
        "range_start": version.range_start,
        "range_end": version.range_end,
        "definitions": [item["name"] for item in version.recipe["definitions"]],
        "recipe_fingerprint": version.recipe_fingerprint,
        "versions": {
            "rule": version.rule_version,
            "setup": version.setup_version,
            "feature": version.feature_version,
            "label": version.label_version,
            "dataset": version.dataset_version,
        },
        "setup_count": version.setup_count or 0,
        "sample_count": version.sample_count or 0,
        "quality_status": version.quality_status,
        "source_data_version": version.source_data_version,
        "content_checksum": version.content_checksum,
        "attempts": version.attempts or 0,
        "error_message": version.error_message,
        "requested_by": version.requested_by,
        "created_at": version.created_at,
        "started_at": version.started_at,
        "finished_at": version.finished_at,
    }


def _quality(version: DatasetVersion) -> list[QualityCheckOut] | None:
    if version.quality is None:
        return None
    return [QualityCheckOut(**item) for item in version.quality]


def _label_out(label: LabelRecord | None) -> LabelOut | None:
    if label is None:
        return None
    return LabelOut(
        outcome=label.outcome,
        is_win=label.is_win,
        entry_time=label.entry_time,
        exit_time=label.exit_time,
        exit_price=label.exit_price,
        realized_r=label.realized_r,
        realized_r_net=label.realized_r_net,
        mfe_r=label.mfe_r,
        mae_r=label.mae_r,
        bars_to_entry=label.bars_to_entry,
        bars_held=label.bars_held,
        seconds_to_exit=label.seconds_to_exit,
        label_end_time=label.label_end_time,
        resolution=label.resolution,
        notes=label.notes,
        split=label.split,
        purge_reason=label.purge_reason,
        sample_weight=label.sample_weight,
    )


def _setup_fields(
    setup: DetectedSetupRecord, symbol: str, label: LabelRecord | None
) -> dict[str, Any]:
    return {
        "setup_id": setup.setup_id,
        "dataset_version_id": setup.dataset_version_id,
        "symbol": symbol,
        "timeframe": setup.timeframe,
        "setup_type": setup.model.upper(),
        "model": setup.model,
        "definition": setup.definition,
        "definition_version": setup.definition_version,
        "direction": setup.direction,
        "status": setup.status,
        "detected_at": setup.detected_at,
        "expires_at": setup.expires_at,
        "invalidated_at": setup.invalidated_at,
        "invalidation_reason": setup.invalidation_reason,
        "entry_zone": EntryZoneOut(low=setup.entry_low, high=setup.entry_high),
        "entry_price": setup.entry_price,
        "stop_loss": setup.stop_loss,
        "take_profit": setup.take_profit,
        "reference_price": setup.reference_price,
        "risk_reward": setup.risk_reward,
        "htf_bias": setup.htf_bias,
        "sessions": setup.sessions,
        "trend_regime": setup.trend_regime,
        "volatility_regime": setup.volatility_regime,
        "conditions": setup.conditions,
        "failed_required": setup.failed_required,
        "hit_exclusions": setup.hit_exclusions,
        "optional_met": setup.optional_met,
        "evidence": setup.evidence,
        "label": _label_out(label),
    }


def _sample_out(
    setup: DetectedSetupRecord, symbol: str, label: LabelRecord, features: FeatureRecord
) -> SampleOut:
    return SampleOut(
        **_setup_fields(setup, symbol, label),
        features=features.values,
        feature_version=features.feature_version,
        source_data_version=features.source_data_version,
    )


# ---- 建立 ----
def _parse_recipe(request: DatasetBuildRequest, default_exchange: str) -> DatasetRecipe:
    try:
        return recipe_from_dict({"exchange": default_exchange, **request.recipe})
    except ValueError as exc:
        raise AppError("VALIDATION_ERROR", str(exc), status_code=UNPROCESSABLE) from exc


async def _require_symbol(db: AsyncSession, exchange_code: str, symbol: str) -> TradingSymbol:
    found = await db.scalar(symbol_stmt(exchange_code, symbol))
    if found is None:
        raise NotFoundError(f"找不到標的 {symbol}（交易所 {exchange_code}）")
    return found


def _no_candles(message: str) -> AppError:
    return AppError("NO_CANDLES", message, status_code=UNPROCESSABLE)


async def _require_source(db: AsyncSession, recipe: DatasetRecipe, max_bars: int) -> None:
    """建立之前先確認做得起來：標的存在、需要的 K 線有資料、總量不超過上限。

    worker 執行時還會再檢查一次（資料可能在這之間改變）；這裡只是讓明顯做不起來的請求立刻得到答案。
    """
    load_start, load_end = load_range(recipe)
    required = required_timeframes(recipe)
    total = 0
    for name in recipe.symbols:
        symbol = await _require_symbol(db, recipe.exchange, name)
        for timeframe in recipe.data_timeframes:
            stmt = closed_candle_count_stmt(symbol.id, timeframe, load_start, load_end)
            count = await db.scalar(stmt) or 0
            if count == 0 and timeframe in required:
                raise _no_candles(
                    f"{name} {timeframe.value} 沒有已收盤的 K 線（需要 {load_start.date()} "
                    f"到 {load_end.date()} 的資料），請先同步市場資料"
                )
            total += count
        for timeframe in recipe.trigger_timeframes:
            stmt = closed_candle_count_stmt(symbol.id, timeframe, recipe.start, recipe.end)
            if not await db.scalar(stmt):
                raise _no_candles(
                    f"{name} {timeframe.value} 在指定的範圍內沒有已收盤的 K 線，請先同步市場資料"
                )
    if total > max_bars:
        raise AppError(
            "TOO_MANY_BARS",
            f"這次建置需要讀取 {total} 根 K 線，超過上限 {max_bars} 根；"
            "請縮小時間範圍、減少商品或 Setup 定義",
            status_code=UNPROCESSABLE,
        )


async def request_build(
    db: AsyncSession,
    request: DatasetBuildRequest,
    *,
    default_exchange: str,
    actor: str,
    request_ip: str | None,
    dispatch: JobDispatcher,
    max_bars: int,
) -> DatasetVersionOut:
    """驗證 → 建立資料集版本並寫入稽核紀錄（同一個交易）→ 派送給 worker。"""
    recipe = _parse_recipe(request, default_exchange)
    await _require_source(db, recipe, max_bars)
    try:
        version = await db.run_sync(
            lambda session: create_dataset_version(
                session,
                name=request.name,
                description=request.description,
                recipe=recipe,
                requested_by=actor,
            )
        )
    except ValueError as exc:
        raise AppError("VALIDATION_ERROR", str(exc), status_code=UNPROCESSABLE) from exc
    dataset = await db.get_one(FeatureDataset, version.dataset_id)
    record_audit(
        db,
        actor=actor,
        action=BUILD_AUDIT_ACTION,
        target_type="dataset_version",
        target_id=str(version.id),
        request_ip=request_ip,
        detail={
            "name": dataset.name,
            "version": version.version,
            "exchange": recipe.exchange,
            "symbols": list(recipe.symbols),
            "start": recipe.start.isoformat(),
            "end": recipe.end.isoformat(),
            "definitions": [definition.name for definition in recipe.definitions],
            "recipe_fingerprint": version.recipe_fingerprint,
        },
    )
    await db.commit()  # worker 必須看得到版本紀錄才能派送

    await dispatch_all(db, [version], BUILD_DATASET_TASK, dispatch, description=JOB_DESCRIPTION)
    return DatasetVersionOut(**_version_fields(version, dataset))


async def retry_build(
    db: AsyncSession,
    version_id: uuid.UUID,
    *,
    actor: str,
    request_ip: str | None,
    dispatch: JobDispatcher,
) -> DatasetVersionOut:
    """把沒有完成的建置再交給 worker 一次。

    - failed：改回 pending、清掉錯誤訊息，再派送。
    - running 但沒有執行者（worker 在中途停止、還沒重啟）：同樣改回 pending 再派送，
      worker 重啟時才不會先把它標成失敗、讓這次重試落空。
    - pending，或真的還在建置中：只重新派送，狀態交給 worker 決定（同一個版本同時只會有
      一個執行者；還在建置中的話，這次派送會被略過）。
      多送的訊息不會造成重複執行：worker 只執行還沒結束的版本。
    - succeeded：內容已經存在，不會重建；要換配方或資料，請建立新的版本。
    """
    row = (
        await db.execute(
            versions_stmt()
            .where(DatasetVersion.id == version_id)
            .with_for_update(of=DatasetVersion)
        )
    ).first()
    if row is None:
        raise NotFoundError(f"找不到資料集版本 {version_id}")
    version, dataset = row
    previous_status = version.status
    if previous_status == JobStatus.SUCCEEDED.value:
        raise AppError(
            "DATASET_ALREADY_BUILT",
            f"資料集版本 {version_id} 已經建好，內容不會重建；"
            "要換配方或使用更新的資料，請建立新的版本",
            status_code=status.HTTP_409_CONFLICT,
        )
    audit_detail = await reopen_if_stopped(db, version)
    record_audit(
        db,
        actor=actor,
        action=RETRY_AUDIT_ACTION,
        target_type="dataset_version",
        target_id=str(version.id),
        request_ip=request_ip,
        detail=audit_detail,
    )
    await db.commit()

    await dispatch_all(db, [version], BUILD_DATASET_TASK, dispatch, description=JOB_DESCRIPTION)
    return DatasetVersionOut(**_version_fields(version, dataset))


# ---- 版本 ----
async def list_versions(
    db: AsyncSession, *, name: str | None, version_status: JobStatus | None, limit: int
) -> list[DatasetVersionOut]:
    # 清單不需要統計、資料來源與品質檢查的完整內容
    stmt = (
        versions_stmt()
        .options(
            defer(DatasetVersion.statistics),
            defer(DatasetVersion.source_data),
            defer(DatasetVersion.quality),
        )
        .limit(limit)
    )
    if name:
        stmt = stmt.where(FeatureDataset.name == name)
    if version_status:
        stmt = stmt.where(DatasetVersion.status == version_status.value)
    rows = await db.execute(stmt)
    return [DatasetVersionOut(**_version_fields(version, dataset)) for version, dataset in rows]


async def _require_version(
    db: AsyncSession, version_id: uuid.UUID
) -> tuple[DatasetVersion, FeatureDataset]:
    row = (await db.execute(versions_stmt().where(DatasetVersion.id == version_id))).first()
    if row is None:
        raise NotFoundError(f"找不到資料集版本 {version_id}")
    return row[0], row[1]


async def _require_built(
    db: AsyncSession, version_id: uuid.UUID
) -> tuple[DatasetVersion, FeatureDataset]:
    version, dataset = await _require_version(db, version_id)
    if version.status != JobStatus.SUCCEEDED.value:
        raise AppError(
            "DATASET_NOT_READY",
            f"資料集版本 {version_id} 的狀態是 {version.status}，還沒有可用的內容",
            status_code=status.HTTP_409_CONFLICT,
        )
    return version, dataset


async def get_version(db: AsyncSession, version_id: uuid.UUID) -> DatasetVersionDetailOut:
    version, dataset = await _require_version(db, version_id)
    return DatasetVersionDetailOut(
        **_version_fields(version, dataset),
        recipe=version.recipe,
        source_data=version.source_data,
        quality=_quality(version),
    )


async def get_statistics(db: AsyncSession, version_id: uuid.UUID) -> DatasetStatisticsOut:
    version, _ = await _require_built(db, version_id)
    return DatasetStatisticsOut(
        dataset_version_id=version.id,
        statistics=version.statistics or {},
        quality=_quality(version) or [],
        quality_status=version.quality_status or "fail",
    )


# ---- 樣本 ----
async def _count(db: AsyncSession, stmt: Any) -> int:
    return await db.scalar(select(func.count()).select_from(stmt.order_by(None).subquery())) or 0


async def list_samples(
    db: AsyncSession, version_id: uuid.UUID, filters: SetupFilter, *, limit: int, offset: int
) -> tuple[list[SampleOut], int]:
    """（這一頁的樣本, 符合條件的總筆數）。樣本依成立時間由舊到新排列。"""
    version, _ = await _require_built(db, version_id)
    stmt = samples_stmt(version.id, filters)
    total = await _count(db, stmt)
    rows = await db.execute(stmt.limit(limit).offset(offset))
    return [_sample_out(*row) for row in rows], total


def _export_filename(
    dataset: FeatureDataset, version: DatasetVersion, filters: SetupFilter, extension: str
) -> str:
    parts = [f"{dataset.name}-v{version.version}"]
    if filters.split:
        parts.append(filters.split)
    if filters.start is not None:
        parts.append(f"from-{filters.start.astimezone(UTC).strftime(EXPORT_FILENAME_TIME)}")
    if filters.end is not None:
        parts.append(f"to-{filters.end.astimezone(UTC).strftime(EXPORT_FILENAME_TIME)}")
    return f"{'-'.join(parts)}.{extension}"


def _feature_names(version: DatasetVersion) -> list[str]:
    """這個版本的完整特徵清單（建置時記在統計裡）：匯出的特徵欄位固定是這些。"""
    return list(((version.statistics or {}).get("features") or {}).get("names") or [])


async def _export(
    db: AsyncSession, version_id: uuid.UUID, file_format: ExportFormat, filters: SetupFilter
) -> ExportFile:
    version, dataset = await _require_built(db, version_id)
    stmt = sample_columns_stmt(version.id, filters, EXPORT_SELECT)
    total = await _count(db, stmt)
    if total > MAX_EXPORT_ROWS:
        raise AppError(
            "EXPORT_TOO_LARGE",
            f"要匯出的樣本有 {total} 筆，超過單次匯出的上限 {MAX_EXPORT_ROWS} 筆；"
            "請用 split 或 start / end（成立時間的範圍）分批匯出，各批的欄位相同，可以直接接起來",
            status_code=UNPROCESSABLE,
        )
    feature_names = _feature_names(version)
    frames = []
    result = await db.stream(stmt.execution_options(yield_per=EXPORT_BATCH_ROWS))
    async for rows in result.partitions(EXPORT_BATCH_ROWS):
        # 解析 JSON 與組表是純 CPU 的工作，放到執行緒裡做，不擋住其他請求
        frames.append(await asyncio.to_thread(batch_table, rows, feature_names))
    content = await asyncio.to_thread(render, frames, feature_names, file_format)
    return ExportFile(
        filename=_export_filename(dataset, version, filters, file_format.value),
        media_type=MEDIA_TYPES[file_format],
        content=content,
    )


async def _take_export_slot() -> ExportSlot:
    slots = _EXPORT_SLOTS
    if slots.locked():
        raise AppError(
            "EXPORT_BUSY",
            f"已經有 {MAX_CONCURRENT_EXPORTS} 個匯出正在進行，請稍後再試",
            status_code=TOO_MANY_REQUESTS,
        )
    await slots.acquire()  # 上面確認過有空位，這裡不會等待
    return ExportSlot(slots)


async def export_dataset(
    db: AsyncSession, version_id: uuid.UUID, *, file_format: ExportFormat, filters: SetupFilter
) -> tuple[ExportFile, ExportSlot]:
    """把樣本匯出成檔案。`filters` 只使用 `split`、`start`、`end`。

    回傳檔案與它佔用的匯出名額。檔案在送完之前都還在記憶體裡，所以名額由呼叫端在
    **送完之後**歸還（`ExportSlot.release`）；產生檔案失敗時這裡會自己歸還。
    """
    if filters.start is not None and filters.end is not None and filters.end <= filters.start:
        raise AppError("VALIDATION_ERROR", "end 必須晚於 start", status_code=UNPROCESSABLE)
    slot = await _take_export_slot()
    try:
        return await _export(db, version_id, file_format, filters), slot
    except BaseException:
        slot.release()
        raise


# ---- Setup（/analysis/setups）----
async def resolve_version(
    db: AsyncSession, *, exchange_code: str, symbol: str, version_id: uuid.UUID | None
) -> VersionContext:
    """決定要讀哪一個資料集版本：指定的那一個，或最新建好、而且包含這個標的的版本。"""
    # 配方裡的交易所代碼一律是小寫；查詢參數不分大小寫（與其他端點一致）
    exchange_code = exchange_code.lower()
    await _require_symbol(db, exchange_code, symbol)
    if version_id is None:
        latest = await db.scalar(latest_version_for_symbol_stmt(exchange_code, symbol))
        if latest is None:
            raise NotFoundError(
                f"還沒有建好的資料集包含 {symbol}，請先以 POST /datasets/build 建立",
                details=NO_COMPLETED_DATASET,
            )
        dataset = await db.get_one(FeatureDataset, latest.dataset_id)
        return VersionContext(latest, dataset, symbol)

    version, dataset = await _require_built(db, version_id)
    if version.exchange != exchange_code or symbol not in version.symbols:
        raise NotFoundError(f"資料集版本 {version_id} 不包含 {symbol}（交易所 {exchange_code}）")
    return VersionContext(version, dataset, symbol)


async def list_setups(
    db: AsyncSession, context: VersionContext, filters: SetupFilter, *, limit: int
) -> tuple[list[SetupOut], bool]:
    """（由舊到新的最新 `limit` 筆 Setup, 是否還有更舊的沒有回傳）。"""
    stmt = (
        setups_stmt(context.version.id, filters)
        .order_by(None)
        .order_by(DetectedSetupRecord.detected_at.desc(), DetectedSetupRecord.id.desc())
        .limit(limit + 1)
    )
    rows, truncated = newest_rows((await db.execute(stmt)).all(), limit)
    return [SetupOut(**_setup_fields(*row)) for row in rows], truncated


def setups_meta(context: VersionContext, *, truncated: bool) -> dict[str, Any]:
    """`truncated`：有更舊的 Setup 因為 `limit` 沒有回傳（回傳的是最新的幾筆）。"""
    version = context.version
    return {
        "dataset_version_id": version.id,
        "dataset": context.dataset.name,
        "dataset_version": version.version,
        "symbol": context.symbol,
        "exchange": version.exchange,
        "rule_version": version.rule_version,
        "setup_version": version.setup_version,
        "label_version": version.label_version,
        "recipe_fingerprint": version.recipe_fingerprint,
        "range_start": version.range_start,
        "range_end": version.range_end,
        "truncated": truncated,
    }


def list_setup_definitions() -> list[SetupDefinitionOut]:
    """隨程式提供的 Setup 定義，依名稱排序。"""
    definitions = builtin_definitions()
    return [
        SetupDefinitionOut(
            name=definition.name,
            model=definition.model,
            version=definition.version,
            timeframe=definition.timeframe.value,
            description=definition.description,
            setup_version=definition.to_dict()["setup_version"],
            fingerprint=definition.fingerprint(),
            definition=definition.to_dict(),
        )
        for definition in (definitions[name] for name in sorted(definitions))
    ]
