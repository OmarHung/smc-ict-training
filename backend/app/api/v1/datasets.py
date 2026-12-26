"""Dataset API：建立訓練資料集、查詢版本、統計、樣本與匯出。

路徑裡的 `{version_id}` 是「資料集版本」的 id：一個資料集（名稱）可以有多個版本，
每個版本是一次建置，內容建好之後不再更動。
"""

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request, Response, status

from app.api.v1.downloads import DownloadResponse
from app.api.v1.params import AppSettings, Db, OptionalSymbolQuery
from app.core.jobs import JobStatus
from app.core.security import require_admin
from app.core.trading import TradeDirection
from app.modules.datasets.splits import SplitRole
from app.modules.labels.types import LabelOutcome
from app.repositories.datasets import SetupFilter
from app.schemas.common import ApiResponse, SupportedTime, ok
from app.schemas.dataset import (
    DATASET_NAME_PATTERN,
    DatasetBuildRequest,
    DatasetStatisticsOut,
    DatasetVersionDetailOut,
    DatasetVersionOut,
    ExportFormat,
    SampleOut,
)
from app.services import dataset_api
from app.services.job_dispatch import JobDispatcher, get_job_dispatcher

router = APIRouter(prefix="/datasets", tags=["datasets"])

DEFAULT_LIST_LIMIT = 50
MAX_LIST_LIMIT = 200
DEFAULT_SAMPLE_LIMIT = 100
MAX_SAMPLE_LIMIT = 1000
# 一個版本的樣本遠少於這個數字；上限只是讓不合理的值在驗證階段就被拒絕，不會傳到資料庫
MAX_SAMPLE_OFFSET = 10_000_000
DEFINITION_PATTERN = r"^[A-Za-z0-9_-]{1,64}$"

DefinitionQuery = Annotated[
    str | None, Query(pattern=DEFINITION_PATTERN, description="Setup 定義的名稱")
]


@router.post(
    "/build",
    response_model=ApiResponse[DatasetVersionOut],
    status_code=status.HTTP_202_ACCEPTED,
    summary="建立資料集的新版本（背景執行）",
)
async def build_dataset(
    payload: DatasetBuildRequest,
    request: Request,
    db: Db,
    settings: AppSettings,
    actor: Annotated[str, Depends(require_admin)],
    dispatch: Annotated[JobDispatcher, Depends(get_job_dispatcher)],
) -> ApiResponse[DatasetVersionOut]:
    """立即回傳已建立的版本；實際建置在 worker 內進行，進度請查詢 `/datasets/{version_id}`。"""
    version = await dataset_api.request_build(
        db,
        payload,
        default_exchange=settings.default_exchange,
        actor=actor,
        request_ip=request.client.host if request.client else None,
        dispatch=dispatch,
        max_bars=settings.dataset_max_bars,
    )
    return ok(version)


@router.post(
    "/{version_id}/retry",
    response_model=ApiResponse[DatasetVersionOut],
    status_code=status.HTTP_202_ACCEPTED,
    summary="重新執行沒有完成的建置",
)
async def retry_build(
    version_id: uuid.UUID,
    request: Request,
    db: Db,
    actor: Annotated[str, Depends(require_admin)],
    dispatch: Annotated[JobDispatcher, Depends(get_job_dispatcher)],
) -> ApiResponse[DatasetVersionOut]:
    """失敗、卡在等待或執行中的建置可以再交給 worker 一次；已建好的版本不行（409）。"""
    version = await dataset_api.retry_build(
        db,
        version_id,
        actor=actor,
        request_ip=request.client.host if request.client else None,
        dispatch=dispatch,
    )
    return ok(version)


@router.get("", response_model=ApiResponse[list[DatasetVersionOut]], summary="資料集版本清單")
async def list_datasets(
    db: Db,
    name: Annotated[str | None, Query(pattern=DATASET_NAME_PATTERN)] = None,
    version_status: Annotated[JobStatus | None, Query(alias="status")] = None,
    limit: Annotated[int, Query(ge=1, le=MAX_LIST_LIMIT)] = DEFAULT_LIST_LIMIT,
) -> ApiResponse[list[DatasetVersionOut]]:
    versions = await dataset_api.list_versions(
        db, name=name, version_status=version_status, limit=limit
    )
    return ok(versions)


@router.get(
    "/{version_id}",
    response_model=ApiResponse[DatasetVersionDetailOut],
    summary="單一版本的狀態、完整配方、使用的資料與品質檢查",
)
async def get_dataset(version_id: uuid.UUID, db: Db) -> ApiResponse[DatasetVersionDetailOut]:
    return ok(await dataset_api.get_version(db, version_id))


@router.get(
    "/{version_id}/statistics",
    response_model=ApiResponse[DatasetStatisticsOut],
    summary="樣本與標籤的分布、切分、類別比例、特徵缺值與品質檢查",
)
async def get_statistics(version_id: uuid.UUID, db: Db) -> ApiResponse[DatasetStatisticsOut]:
    return ok(await dataset_api.get_statistics(db, version_id))


@router.get(
    "/{version_id}/samples",
    response_model=ApiResponse[list[SampleOut]],
    summary="樣本：Setup、成立當下的特徵與標籤",
)
async def list_samples(
    version_id: uuid.UUID,
    db: Db,
    symbol: OptionalSymbolQuery = None,
    definition: DefinitionQuery = None,
    direction: TradeDirection | None = None,
    split: SplitRole | None = None,
    outcome: LabelOutcome | None = None,
    start: Annotated[
        SupportedTime | None, Query(description="成立時間不早於這個時刻（需含時區）")
    ] = None,
    end: Annotated[
        SupportedTime | None, Query(description="成立時間早於這個時刻（需含時區）")
    ] = None,
    limit: Annotated[int, Query(ge=1, le=MAX_SAMPLE_LIMIT)] = DEFAULT_SAMPLE_LIMIT,
    offset: Annotated[int, Query(ge=0, le=MAX_SAMPLE_OFFSET)] = 0,
) -> ApiResponse[list[SampleOut]]:
    filters = SetupFilter(
        symbol=symbol,
        definition=definition,
        direction=direction.value if direction else None,
        split=split.value if split else None,
        outcome=outcome.value if outcome else None,
        start=start,
        end=end,
    )
    samples, total = await dataset_api.list_samples(
        db, version_id, filters, limit=limit, offset=offset
    )
    return ok(samples, meta={"total": total, "limit": limit, "offset": offset})


@router.get(
    "/{version_id}/export",
    summary="把樣本匯出成 CSV 或 Parquet",
    response_class=Response,
    responses={200: {"content": {"text/csv": {}, "application/vnd.apache.parquet": {}}}},
)
async def export_dataset(
    version_id: uuid.UUID,
    db: Db,
    file_format: Annotated[ExportFormat, Query(alias="format")] = ExportFormat.CSV,
    split: Annotated[SplitRole | None, Query(description="只匯出這一段；省略時匯出全部")] = None,
    start: Annotated[
        SupportedTime | None, Query(description="成立時間不早於這個時刻（需含時區）")
    ] = None,
    end: Annotated[
        SupportedTime | None, Query(description="成立時間早於這個時刻（需含時區）")
    ] = None,
) -> Response:
    """一筆樣本一列；`feature_` 開頭的是特徵，`label_` 開頭的是結果（未來資訊）。

    欄位固定是這個版本的完整特徵清單，不隨匯出的範圍而變：用 `split` 或 `start` / `end`
    分批匯出的檔案可以直接接在一起。
    """
    filters = SetupFilter(split=split.value if split else None, start=start, end=end)
    exported, slot = await dataset_api.export_dataset(
        db, version_id, file_format=file_format, filters=filters
    )
    # 匯出的名額握到檔案送完才歸還
    return DownloadResponse(
        exported.content,
        media_type=exported.media_type,
        filename=exported.filename,
        on_finished=slot.release,
    )
