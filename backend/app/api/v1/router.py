"""v1 API 的路由彙整。各階段新增的 router 都在這裡註冊。"""

from fastapi import APIRouter

from app.api.v1 import (
    agents,
    analysis,
    backtests,
    datasets,
    evaluations,
    knowledge,
    market,
    memory,
    models,
    monitoring,
    observations,
    paper_trading,
    research,
    system,
    training,
)

api_router = APIRouter()
api_router.include_router(system.router)
api_router.include_router(market.router)
api_router.include_router(analysis.router)
api_router.include_router(datasets.router)
api_router.include_router(training.router)
api_router.include_router(models.router)
api_router.include_router(backtests.router)
api_router.include_router(paper_trading.router)
api_router.include_router(knowledge.router)
api_router.include_router(agents.router)
api_router.include_router(evaluations.router)
api_router.include_router(observations.router)
api_router.include_router(memory.router)
api_router.include_router(monitoring.router)
api_router.include_router(research.router)
