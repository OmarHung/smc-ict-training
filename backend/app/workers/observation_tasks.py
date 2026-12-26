"""旁觀模擬交易的 Celery 工作：由排程定期觸發，依序檢查每一份進行中的旁觀。

與模擬交易的處理（`paper_tasks`）完全分開：這裡出錯或 LLM 很慢，都不會影響帳戶。
"""

import logging
from typing import Any

from sqlalchemy.orm import Session

from app.adapters.llm.registry import create_llm_provider
from app.core.config import get_settings
from app.database.session import get_session_factory
from app.modules.llm.provider import LLMProvider
from app.services.observation_run import ObservationOptions, observe
from app.services.observations import OBSERVE_ALL_TASK, observing_stmt
from app.workers.celery_app import celery_app
from app.workers.review_tasks import (
    HARD_LIMIT_GRACE_SECONDS,
    SOFT_LIMIT_GRACE_SECONDS,
    token_prices,
)

logger = logging.getLogger(__name__)


def _observe_all(session: Session) -> dict[str, str]:
    settings = get_settings()
    options = ObservationOptions(max_bars=settings.backtest_max_bars, prices=token_prices(settings))

    def provider() -> LLMProvider:
        return create_llm_provider(settings)

    results: dict[str, str] = {}
    for observation_id in session.scalars(observing_stmt()).all():
        results[str(observation_id)] = observe(
            session, observation_id, provider_for=provider, options=options
        )
    return results


@celery_app.task(
    name=OBSERVE_ALL_TASK,
    soft_time_limit=get_settings().review_time_limit_seconds + SOFT_LIMIT_GRACE_SECONDS,
    time_limit=get_settings().review_time_limit_seconds + HARD_LIMIT_GRACE_SECONDS,
)
def observe_all_task() -> dict[str, Any]:
    """沒有新的 Setup 時只查一次資料庫，不讀行情也不呼叫 LLM。"""
    session = get_session_factory()()
    try:
        return {"results": _observe_all(session)}
    finally:
        session.close()
