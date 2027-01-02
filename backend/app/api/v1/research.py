"""策略研究 API：登記型態條件的實驗、看結果，以及打開封存資料做最後的驗收。

這裡的任何結果都不會改變規則、策略或模擬交易；要不要採用由人決定。
"""

import uuid
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query, Request, status

from app.api.v1.params import AppSettings, Db
from app.core.security import require_admin
from app.schemas.common import ApiResponse, ok
from app.schemas.research import (
    ExperimentOut,
    ExperimentRequest,
    HoldoutRequest,
    HoldoutRunOut,
    ProposalDetailOut,
    ProposalOut,
    ProposalRequest,
    ProposalReviewRequest,
    ResearchCatalogOut,
)
from app.services import research_api, research_proposal_api
from app.services.job_dispatch import JobDispatcher, get_job_dispatcher
from app.services.research_proposals import REGISTERED, REJECTED

router = APIRouter(prefix="/research", tags=["research"])

DEFAULT_LIMIT = 50
MAX_LIMIT = 200
Admin = Annotated[str, Depends(require_admin)]
Dispatch = Annotated[JobDispatcher, Depends(get_job_dispatcher)]


def _ip(request: Request) -> str | None:
    return request.client.host if request.client else None


@router.get(
    "/catalog",
    response_model=ApiResponse[ResearchCatalogOut],
    summary="可以研究的型態、條件與檢驗標準",
)
async def get_catalog(db: Db) -> ApiResponse[ResearchCatalogOut]:
    return ok(await research_api.get_catalog(db))


@router.post(
    "/experiments",
    response_model=ApiResponse[ExperimentOut],
    status_code=status.HTTP_202_ACCEPTED,
    summary="登記實驗（背景執行）",
)
async def create_experiment(
    payload: ExperimentRequest, request: Request, db: Db, actor: Admin, dispatch: Dispatch
) -> ApiResponse[ExperimentOut]:
    """登記之後不能修改。相同的實驗或超過嘗試次數的上限時回 409。"""
    created = await research_api.create_experiment(
        db, payload, actor=actor, request_ip=_ip(request), dispatch=dispatch
    )
    return ok(created)


@router.get(
    "/experiments",
    response_model=ApiResponse[list[ExperimentOut]],
    summary="實驗清單（含沒通過的）",
)
async def list_experiments(
    db: Db, limit: Annotated[int, Query(ge=1, le=MAX_LIMIT)] = DEFAULT_LIMIT
) -> ApiResponse[list[ExperimentOut]]:
    return ok(await research_api.list_experiments(db, limit=limit))


@router.get(
    "/experiments/{experiment_id}",
    response_model=ApiResponse[ExperimentOut],
    summary="一個實驗的登記內容與結果",
)
async def get_experiment(experiment_id: uuid.UUID, db: Db) -> ApiResponse[ExperimentOut]:
    return ok(await research_api.get_experiment(db, experiment_id))


@router.post(
    "/experiments/{experiment_id}/retry",
    response_model=ApiResponse[ExperimentOut],
    status_code=status.HTTP_202_ACCEPTED,
    summary="重跑沒有完成的實驗",
)
async def retry_experiment(
    experiment_id: uuid.UUID, request: Request, db: Db, actor: Admin, dispatch: Dispatch
) -> ApiResponse[ExperimentOut]:
    record = await research_api.retry_experiment(
        db, experiment_id, actor=actor, request_ip=_ip(request), dispatch=dispatch
    )
    return ok(record)


@router.get(
    "/holdout",
    response_model=ApiResponse[HoldoutRunOut | None],
    summary="封存資料的驗收結果；還沒有打開時是 null",
)
async def get_holdout(db: Db) -> ApiResponse[HoldoutRunOut | None]:
    return ok(await research_api.get_holdout(db))


@router.post(
    "/holdout",
    response_model=ApiResponse[HoldoutRunOut],
    status_code=status.HTTP_202_ACCEPTED,
    summary="打開封存資料做最後的驗收（只能一次）",
)
async def request_holdout(
    payload: HoldoutRequest, request: Request, db: Db, actor: Admin, dispatch: Dispatch
) -> ApiResponse[HoldoutRunOut]:
    record = await research_api.request_holdout(
        db, payload, actor=actor, request_ip=_ip(request), dispatch=dispatch
    )
    return ok(record)


@router.post(
    "/holdout/retry",
    response_model=ApiResponse[HoldoutRunOut],
    status_code=status.HTTP_202_ACCEPTED,
    summary="重跑沒有完成的驗收",
)
async def retry_holdout(
    request: Request, db: Db, actor: Admin, dispatch: Dispatch
) -> ApiResponse[HoldoutRunOut]:
    record = await research_api.retry_holdout(
        db, actor=actor, request_ip=_ip(request), dispatch=dispatch
    )
    return ok(record)


# ---- LLM 提出的草案 ----
@router.post(
    "/proposals",
    response_model=ApiResponse[ProposalOut],
    status_code=status.HTTP_202_ACCEPTED,
    summary="請本機的 LLM 提出一份研究草案（背景執行）",
)
async def request_proposal(
    payload: ProposalRequest,
    request: Request,
    db: Db,
    settings: AppSettings,
    actor: Admin,
    dispatch: Dispatch,
) -> ApiResponse[ProposalOut]:
    """只接受本機模型，不會呼叫付費 API。一次只寫一份。"""
    created = await research_proposal_api.request_proposal(
        db, payload, settings=settings, actor=actor, request_ip=_ip(request), dispatch=dispatch
    )
    return ok(created)


@router.get(
    "/proposals",
    response_model=ApiResponse[list[ProposalOut]],
    summary="草案清單（含被擋下與退回的）",
)
async def list_proposals(
    db: Db, limit: Annotated[int, Query(ge=1, le=MAX_LIMIT)] = DEFAULT_LIMIT
) -> ApiResponse[list[ProposalOut]]:
    return ok(await research_proposal_api.list_proposals(db, limit=limit))


@router.get(
    "/proposals/{proposal_id}",
    response_model=ApiResponse[ProposalDetailOut],
    summary="一份草案與 LLM 的對話紀錄",
)
async def get_proposal(proposal_id: uuid.UUID, db: Db) -> ApiResponse[ProposalDetailOut]:
    return ok(await research_proposal_api.get_proposal(db, proposal_id))


@router.post(
    "/proposals/{proposal_id}/{action}",
    response_model=ApiResponse[ProposalOut],
    summary="登記（只登記，不執行）或退回草案",
)
async def review_proposal(
    proposal_id: uuid.UUID,
    action: Literal["register", "reject"],
    payload: ProposalReviewRequest,
    request: Request,
    db: Db,
    actor: Admin,
) -> ApiResponse[ProposalOut]:
    """登記之後內容固定，等新的行情累積夠了才檢驗；不會派送任何工作。"""
    record = await research_proposal_api.review(
        db,
        proposal_id,
        to=REGISTERED if action == "register" else REJECTED,
        note=payload.note,
        actor=actor,
        request_ip=_ip(request),
    )
    return ok(record)
