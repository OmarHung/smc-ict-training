"""Model API：登錄的模型、評估報告、每筆 Setup 的預測，以及啟用與停用。

啟用與停用是高風險操作：需要管理金鑰、留下稽核紀錄，而且啟用前一定會檢查門檻。
"""

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request

from app.api.v1.params import Db
from app.core.security import require_admin
from app.modules.training.spec import TrainingTask
from app.schemas.common import ApiResponse, ok
from app.schemas.training import (
    MODEL_NAME_PATTERN,
    ModelDetailOut,
    ModelMetricsOut,
    ModelOut,
    PredictionOut,
    PredictionSplit,
)
from app.services import model_api

router = APIRouter(prefix="/models", tags=["models"])

DEFAULT_LIST_LIMIT = 50
MAX_LIST_LIMIT = 200
DEFAULT_PREDICTION_LIMIT = 100
MAX_PREDICTION_LIMIT = 1000
# 一個模型的預測遠少於這個數字；上限只是讓不合理的值在驗證階段就被拒絕
MAX_PREDICTION_OFFSET = 10_000_000


@router.get("", response_model=ApiResponse[list[ModelOut]], summary="模型清單（最新的在前）")
async def list_models(
    db: Db,
    task: TrainingTask | None = None,
    name: Annotated[str | None, Query(pattern=MODEL_NAME_PATTERN)] = None,
    dataset_version_id: uuid.UUID | None = None,
    is_active: Annotated[bool | None, Query(description="只列出使用中（或未使用）的模型")] = None,
    limit: Annotated[int, Query(ge=1, le=MAX_LIST_LIMIT)] = DEFAULT_LIST_LIMIT,
) -> ApiResponse[list[ModelOut]]:
    """每個模型附上測試集上的幾個數字（`headline`），可以直接比較不同版本。"""
    models = await model_api.list_models(
        db,
        task=task,
        name=name,
        dataset_version_id=dataset_version_id,
        is_active=is_active,
        limit=limit,
    )
    return ok(models)


@router.get(
    "/{model_id}",
    response_model=ApiResponse[ModelDetailOut],
    summary="單一模型：設定、來源、模型解釋、啟用門檻的檢查結果",
)
async def get_model(model_id: uuid.UUID, db: Db) -> ApiResponse[ModelDetailOut]:
    return ok(await model_api.get_model(db, model_id))


@router.get(
    "/{model_id}/metrics",
    response_model=ApiResponse[ModelMetricsOut],
    summary="評估報告：各段的指標、與基準的比較、校準、排序結果與結論",
)
async def get_metrics(model_id: uuid.UUID, db: Db) -> ApiResponse[ModelMetricsOut]:
    return ok(await model_api.get_metrics(db, model_id))


@router.get(
    "/{model_id}/predictions",
    response_model=ApiResponse[list[PredictionOut]],
    summary="模型對資料集裡每筆 Setup 的預測（分數高的在前）",
)
async def list_predictions(
    model_id: uuid.UUID,
    db: Db,
    split: Annotated[
        PredictionSplit | None, Query(description="只看這一段；只有 test 是模型沒看過的資料")
    ] = None,
    limit: Annotated[int, Query(ge=1, le=MAX_PREDICTION_LIMIT)] = DEFAULT_PREDICTION_LIMIT,
    offset: Annotated[int, Query(ge=0, le=MAX_PREDICTION_OFFSET)] = 0,
) -> ApiResponse[list[PredictionOut]]:
    predictions, total = await model_api.list_predictions(
        db, model_id, split=split.value if split else None, limit=limit, offset=offset
    )
    return ok(predictions, meta={"total": total, "limit": limit, "offset": offset})


@router.post(
    "/{model_id}/activate",
    response_model=ApiResponse[ModelDetailOut],
    summary="把模型設為使用中（必須通過啟用的檢查）",
)
async def activate_model(
    model_id: uuid.UUID,
    request: Request,
    db: Db,
    actor: Annotated[str, Depends(require_admin)],
) -> ApiResponse[ModelDetailOut]:
    """沒有通過檢查時回 409，`details.checks` 列出每一項的結果；沒有略過檢查的選項。

    同一種模型（分類 / Expected R）原本使用中的那一個會同時停用。
    """
    model = await model_api.activate_model(
        db, model_id, actor=actor, request_ip=request.client.host if request.client else None
    )
    return ok(model)


@router.post(
    "/{model_id}/deactivate",
    response_model=ApiResponse[ModelDetailOut],
    summary="停用使用中的模型",
)
async def deactivate_model(
    model_id: uuid.UUID,
    request: Request,
    db: Db,
    actor: Annotated[str, Depends(require_admin)],
) -> ApiResponse[ModelDetailOut]:
    model = await model_api.deactivate_model(
        db, model_id, actor=actor, request_ip=request.client.host if request.client else None
    )
    return ok(model)
