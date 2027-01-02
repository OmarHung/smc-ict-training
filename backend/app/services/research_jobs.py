"""研究工作：登記實驗與開封，以及各種錯誤。API 與 worker 共用。"""

import uuid
from collections.abc import Sequence
from dataclasses import asdict
from typing import Any

from sqlalchemy import case, func, select, text
from sqlalchemy.orm import Session

from app.core.jobs import JobStatus
from app.core.timeframes import Timeframe
from app.models import ResearchExperiment, ResearchHoldoutRun
from app.modules.pattern_study.scoring import ROUNDS, StudySettings
from app.modules.research.catalog import (
    DEVELOPMENT,
    HOLDOUT,
    POLICY,
    RESULT_VERSION,
    DataWindow,
)
from app.modules.research.conditions import Variant, digest
from app.modules.research.evaluation import Verdict
from app.modules.research.prior import REGISTERED_BEFORE, total_trials
from app.modules.smc.config import RULE_VERSION
from app.services.job_runner import JobKind, fail_interrupted_jobs

RUN_EXPERIMENT_TASK = "research.experiment"
RUN_HOLDOUT_TASK = "research.holdout"
_LOCK_KEY = 0x7265736561726368
"""登記時的交易鎖（"research" 的 ASCII）：檢查額度與寫入之間不可以插進另一個登記。"""


class ResearchJobError(Exception):
    """可以直接告訴使用者的研究錯誤（訊息不含內部細節）。"""


class ResearchNotFoundError(LookupError):
    pass


class ResearchAlreadyRunningError(RuntimeError):
    """同一個研究工作正由另一個執行者執行中。"""


class DuplicateExperimentError(ResearchJobError):
    pass


class TrialBudgetError(ResearchJobError):
    pass


class HoldoutUsedError(ResearchJobError):
    pass


def _kind(model: Any, noun: str) -> JobKind[Any]:
    return JobKind(
        model=model,
        noun=noun,
        user_error=ResearchJobError,
        not_found=ResearchNotFoundError,
        already_running=ResearchAlreadyRunningError,
        interrupted_message="執行中斷：worker 在完成前停止。登記的內容沒有改變，請重試",
    )


EXPERIMENT_JOB: JobKind[ResearchExperiment] = _kind(ResearchExperiment, "研究實驗")
HOLDOUT_JOB: JobKind[ResearchHoldoutRun] = _kind(ResearchHoldoutRun, "封存資料驗收")


def current_standards() -> dict[str, Any]:
    """會影響結果的規則版本與標準，不含用哪一份資料。"""
    return {
        "rule_version": RULE_VERSION,
        "policy": asdict(POLICY),
        "scoring": {**asdict(StudySettings()), "rounds": ROUNDS},
    }


def current_plan(window: DataWindow) -> dict[str, Any]:
    """會影響結果的所有版本與標準。"""
    return {
        "catalog_version": RESULT_VERSION,
        **current_standards(),
        "data": {
            "key": window.key,
            "start": window.start.isoformat(),
            "end": window.end.isoformat(),
            "digests": dict(window.digests),
        },
    }


def used_trials(session: Session) -> int:
    """這份開發資料總共試過幾組條件，不論成敗；包含登記系統之外做過的。"""
    is_early = ResearchExperiment.created_at < REGISTERED_BEFORE
    count = ResearchExperiment.trial_count
    stmt = select(
        func.coalesce(func.sum(case((is_early, count), else_=0)), 0),
        func.coalesce(func.sum(case((is_early, 0), else_=count)), 0),
    ).where(ResearchExperiment.data_key == DEVELOPMENT.key)
    before, after = session.execute(stmt).one()
    return total_trials(before=int(before), after=int(after))


def lock_registry(session: Session) -> None:
    session.execute(text("SELECT pg_advisory_xact_lock(:key)"), {"key": _LOCK_KEY})


def register_experiment(
    session: Session,
    *,
    name: str,
    hypothesis: str,
    pattern: str,
    timeframe: Timeframe,
    variants: Sequence[Variant],
    requested_by: str,
) -> ResearchExperiment:
    """登記之後內容不會再改。變的只有名稱與說明的話，仍然是同一個實驗。"""
    lock_registry(session)
    content = [[condition.as_dict() for condition in variant] for variant in variants]
    plan = current_plan(DEVELOPMENT)
    fingerprint = digest(
        {
            "pattern": pattern,
            "timeframe": timeframe.value,
            "variants": sorted(content, key=digest),
            "plan": plan,
        }
    )
    stmt = select(ResearchExperiment.name).where(ResearchExperiment.digest == fingerprint)
    existing = session.scalar(stmt)
    if existing is not None:
        raise DuplicateExperimentError(f"相同的實驗已經登記過：{existing}")
    left = POLICY.max_trials - used_trials(session)
    if len(content) > left:
        raise TrialBudgetError(
            f"這份資料最多試 {POLICY.max_trials} 組條件，只剩 {max(left, 0)} 組。"
            "試得越多，碰巧看起來有效的就越多；要繼續研究需要新的資料"
        )
    record = ResearchExperiment(
        id=uuid.uuid4(),
        name=name,
        hypothesis=hypothesis,
        pattern=pattern,
        timeframe=timeframe.value,
        variants=content,
        trial_count=len(content),
        plan=plan,
        digest=fingerprint,
        data_key=DEVELOPMENT.key,
        status=JobStatus.PENDING.value,
        attempts=0,
        requested_by=requested_by,
    )
    session.add(record)
    session.flush()
    return record


def _candidates_of(record: ResearchExperiment) -> list[dict[str, Any]]:
    if record.plan != current_plan(DEVELOPMENT):
        raise ResearchJobError(f"實驗 {record.name} 用的是舊版的規則或標準，不能送驗")
    return [
        {
            "experiment_id": str(record.id),
            "experiment_name": record.name,
            "pattern": record.pattern,
            "timeframe": record.timeframe,
            "conditions": conditions,
        }
        for conditions, result in zip(record.variants, record.results or [], strict=True)
        if result["verdict"] == Verdict.CANDIDATE.value
    ]


def open_holdout(
    session: Session, experiment_ids: Sequence[uuid.UUID], *, requested_by: str
) -> ResearchHoldoutRun:
    """打開封存資料，把這些實驗裡通過的條件一次驗完。只能做一次。"""
    lock_registry(session)
    stmt = select(ResearchHoldoutRun.id).where(ResearchHoldoutRun.data_key == HOLDOUT.key)
    if session.scalar(stmt) is not None:
        raise HoldoutUsedError("這份封存資料已經打開過，不能再用來驗收")
    records = {
        record.id: record
        for record in session.scalars(
            select(ResearchExperiment).where(ResearchExperiment.id.in_(experiment_ids))
        )
    }
    candidates: list[dict[str, Any]] = []
    for experiment_id in dict.fromkeys(experiment_ids):
        record = records.get(experiment_id)
        if record is None:
            raise ResearchJobError(f"找不到實驗 {experiment_id}")
        if record.status != JobStatus.SUCCEEDED.value:
            raise ResearchJobError(f"實驗 {record.name} 還沒有完成")
        found = _candidates_of(record)
        if not found:
            raise ResearchJobError(f"實驗 {record.name} 沒有通過的條件，不能送驗")
        candidates.extend(found)
    run = ResearchHoldoutRun(
        id=uuid.uuid4(),
        data_key=HOLDOUT.key,
        candidates=candidates,
        plan=current_plan(HOLDOUT),
        status=JobStatus.PENDING.value,
        attempts=0,
        requested_by=requested_by,
    )
    session.add(run)
    session.flush()
    return run


def fail_interrupted_research(session: Session) -> list[uuid.UUID]:
    return [
        job_id
        for kind in (EXPERIMENT_JOB, HOLDOUT_JOB)
        for job_id in fail_interrupted_jobs(session, kind)
    ]
