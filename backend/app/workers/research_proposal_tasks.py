"""研究草案的 Celery 工作：請本機 LLM 寫一份草案。"""

import logging
import uuid
from typing import Any

from celery.exceptions import SoftTimeLimitExceeded
from celery.signals import worker_ready

from app.adapters.llm.registry import create_llm_provider
from app.core.config import Settings, get_settings
from app.database.session import get_session_factory
from app.models import ResearchProposal
from app.modules.agents.research import MAX_ATTEMPTS, SECONDS_PER_CALL
from app.modules.llm.provider import LLMNotConfiguredError
from app.services.job_runner import run_job
from app.services.research_proposals import (
    LOCAL_PROVIDERS,
    PROPOSAL_JOB,
    RUN_PROPOSAL_TASK,
    ProposalAlreadyRunningError,
    ProposalError,
    fail_interrupted_proposals,
    run_proposal,
)
from app.workers.celery_app import celery_app

logger = logging.getLogger(__name__)
# 每次呼叫自己有時間上限；真的卡住才由這兩個上限接手
SOFT_LIMIT_SECONDS = int(MAX_ATTEMPTS * SECONDS_PER_CALL) + 60
HARD_LIMIT_SECONDS = SOFT_LIMIT_SECONDS + 60


def _run(session: Any, proposal_id: uuid.UUID, settings: Settings) -> ResearchProposal:
    try:
        if settings.llm_provider not in LOCAL_PROVIDERS:
            raise LLMNotConfiguredError("研究草案只能用本機模型，不呼叫付費 API")
        provider = create_llm_provider(settings)
    except LLMNotConfiguredError as exc:
        message = str(exc)

        def refuse(record: ResearchProposal, started: float) -> None:
            raise ProposalError(message)

        return run_job(session, PROPOSAL_JOB, proposal_id, refuse)
    return run_proposal(
        session, proposal_id, provider=provider, stop_errors=(SoftTimeLimitExceeded,)
    )


@celery_app.task(
    name=RUN_PROPOSAL_TASK, soft_time_limit=SOFT_LIMIT_SECONDS, time_limit=HARD_LIMIT_SECONDS
)
def run_proposal_task(proposal_id: str) -> dict[str, Any]:
    session = get_session_factory()()
    try:
        record = _run(session, uuid.UUID(proposal_id), get_settings())
        return {"id": proposal_id, "status": record.status}
    except ProposalAlreadyRunningError:
        logger.warning("研究草案 %s 已在執行中，略過這次投遞", proposal_id)
        return {"id": proposal_id, "status": "skipped"}
    except ProposalError as exc:
        return {"id": proposal_id, "status": "failed", "error": str(exc)}
    finally:
        session.close()


def recover_interrupted_proposals() -> None:
    """worker 啟動時：把上次跑到一半就中斷的草案標成失敗。"""
    try:
        session = get_session_factory()()
    except Exception:
        logger.exception("無法檢查中斷的研究草案：建立資料庫連線失敗")
        return
    try:
        fail_interrupted_proposals(session)
    except Exception:
        logger.exception("檢查中斷的研究草案時發生錯誤")
    finally:
        session.close()


@worker_ready.connect
def _on_worker_ready(**_: Any) -> None:
    recover_interrupted_proposals()
