"""比較幾份審查：品質與成本、交易面，分開報告。只讀取已經存下來的紀錄。

交易面用的是交易記憶裡每個 Setup 的淨 R（扣除成本，照計畫下單的假設結果）。只比較每一份審查
都真的分析過、而且有成交的 Setup：被規則擋下的、token 用完沒做的都不算任何一方的判斷。
"""

import uuid
from collections import defaultdict
from collections.abc import Sequence
from datetime import datetime
from typing import Any

from sqlalchemy import case, func, select
from sqlalchemy.orm import Session

from app.core.jobs import JobStatus
from app.models import AgentRun, AgentStepRecord, MemoryEpisode, ReviewSet, ToolCallRow
from app.modules.agents.runner import StepStatus
from app.modules.agents.types import EvidenceSource, Outcome
from app.modules.llm_evaluation.comparison import ReviewedSetup, compare_trading
from app.modules.tool_gateway.types import ToolStatus
from app.services.review_jobs import ReviewSetNotFoundError

MAX_COMPARED = 6
CONDITIONS = (
    "pipeline",
    "disabled_sources",
    "provider",
    "model",
    "effort",
    "prompt_digest",
    "knowledge_digest",
    "tool_version",
)
_SHOWN = ("id", "name", "is_simulated", "knowledge_cutoff", *CONDITIONS)


class ReviewComparisonError(Exception):
    """可以直接告訴使用者：這幾份審查不能放在一起比較。"""


def _load(session: Session, ids: Sequence[uuid.UUID]) -> list[ReviewSet]:
    if len(set(ids)) != len(ids):
        raise ReviewComparisonError("同一份審查不能與自己比較")
    found = {
        item.id: item for item in session.scalars(select(ReviewSet).where(ReviewSet.id.in_(ids)))
    }
    for wanted in ids:
        if wanted not in found:
            raise ReviewSetNotFoundError(f"找不到審查 {wanted}")
    records = [found[wanted] for wanted in ids]
    if any(record.status != JobStatus.SUCCEEDED.value for record in records):
        raise ReviewComparisonError("只能比較已經完成的審查")
    if len({record.spec_fingerprint for record in records}) > 1:
        raise ReviewComparisonError("回測設定不同的審查不能比較：審查的不是同一組 Setup")
    if len({record.source_data_version for record in records}) > 1:
        raise ReviewComparisonError("行情資料的版本不同，不能比較")
    return records


# ---- 品質 ----
def _quality(session: Session, record: ReviewSet) -> dict[str, Any]:
    failed = func.sum(case((AgentStepRecord.status == StepStatus.FAILED.value, 1), else_=0))
    # 只有真的呼叫過 Agent 的分析才有 step
    per_run = (
        select(
            AgentRun.outcome.label("outcome"),
            (failed == 0).label("is_usable"),
            (func.max(AgentStepRecord.attempts) <= 1).label("is_first_pass"),
            func.sum(AgentStepRecord.duration_ms).label("duration_ms"),
        )
        .join(AgentStepRecord, AgentStepRecord.run_id == AgentRun.id)
        .where(AgentRun.review_set_id == record.id)
        .group_by(AgentRun.id)
        .subquery()
    )
    count, usable, first_pass, abstained, duration = session.execute(
        select(
            func.count(),
            func.count().filter(per_run.c.is_usable),
            func.count().filter(per_run.c.is_first_pass),
            func.count().filter(per_run.c.outcome == Outcome.ABSTAIN.value),
            func.avg(per_run.c.duration_ms),
        )
    ).one()
    calls, failures = session.execute(
        select(func.count(), func.count().filter(ToolCallRow.status != ToolStatus.OK.value))
        .join(AgentRun, AgentRun.id == ToolCallRow.run_id)
        .where(AgentRun.review_set_id == record.id)
    ).one()
    return {
        "review_set_id": record.id,
        "analysed_count": count,
        "usable_rate": usable / count if count else None,
        "first_pass_rate": first_pass / count if count else None,
        "abstain_rate": abstained / count if count else None,
        "tool_call_count": calls,
        "tool_failure_rate": failures / calls if calls else None,
        "total_tokens": record.input_tokens
        + record.output_tokens
        + record.cache_read_tokens
        + record.cache_write_tokens,
        "estimated_cost_usd": record.estimated_cost_usd,
        "mean_duration_ms": duration,
    }


# ---- 交易 ----
def _reviewed_setups(session: Session, records: Sequence[ReviewSet]) -> list[ReviewedSetup]:
    stmt = (
        select(
            AgentRun.review_set_id,
            AgentRun.setup_id,
            AgentRun.outcome,
            MemoryEpisode.decision_at,
            MemoryEpisode.net_r,
        )
        .join(MemoryEpisode, MemoryEpisode.agent_run_id == AgentRun.id)
        .where(
            AgentRun.review_set_id.in_([record.id for record in records]),
            MemoryEpisode.net_r.is_not(None),
        )
    )
    by_setup: dict[str, dict[uuid.UUID, tuple[bool, datetime, float]]] = defaultdict(dict)
    for review_set_id, setup_id, outcome, decided_at, net_r in session.execute(stmt):
        is_approved = outcome == Outcome.APPROVE.value
        by_setup[setup_id][review_set_id] = (is_approved, decided_at, net_r)
    found: list[ReviewedSetup] = []
    for setup_id, by_review in by_setup.items():
        if len(by_review) < len(records):
            continue
        _, decided_at, net_r = by_review[records[0].id]
        approvals = tuple(by_review[record.id][0] for record in records)
        found.append(ReviewedSetup(setup_id, decided_at, net_r, approvals))
    return found


def _cutoff(records: Sequence[ReviewSet]) -> datetime | None:
    """每一個模型都沒看過的行情從哪裡開始；有任何一份沒宣告就不知道。"""
    declared = [record.knowledge_cutoff for record in records if record.knowledge_cutoff]
    return max(declared) if len(declared) == len(records) else None


def _differing(records: Sequence[ReviewSet]) -> list[str]:
    found = [name for name in CONDITIONS if len({str(getattr(item, name)) for item in records}) > 1]
    # 關掉知識庫，版本當然不同：是同一項差異。只比較開著的那幾份
    enabled = {
        item.knowledge_digest
        for item in records
        if EvidenceSource.KNOWLEDGE.value not in item.disabled_sources
    }
    return [name for name in found if name != "knowledge_digest" or len(enabled) > 1]


def _notes(records: Sequence[ReviewSet], differing: Sequence[str]) -> list[str]:
    notes = ["交易結果是照計畫下單的假設結果，不含帳戶層級的限制；要看完整的影響請跑回測"]
    if any(record.is_simulated for record in records):
        notes.append("含有離線 provider（寫死的規則），不是 LLM；不能當作 LLM 能力的證據")
    elif _cutoff(records) is None:
        notes.append("有審查沒有宣告模型的知識截止日，無法分辨哪些行情是模型看過的，不下結論")
    if len(differing) > 1:
        notes.append("這幾份審查有不只一項條件不同，差別不能歸因到其中一項")
    if not differing:
        notes.append("條件完全相同：差別只反映 LLM 每次回答的變動")
    with_memory = [
        item for item in records if EvidenceSource.MEMORY.value not in item.disabled_sources
    ]
    if len(with_memory) > 1:
        notes.append("開著記憶的審查看到的是各自建立時已有的案例，內容可能不同")
    notes.append("比較的組合越多，越容易剛好出現一個看起來有差的結果；區間沒有為此調整")
    return notes


def compare_review_sets(session: Session, ids: Sequence[uuid.UUID]) -> dict[str, Any]:
    records = _load(session, ids)
    differing = _differing(records)
    setups = _reviewed_setups(session, records)
    cutoff = _cutoff(records)
    unseen = [item for item in setups if cutoff is not None and item.decided_at > cutoff]
    is_llm = not any(record.is_simulated for record in records)
    return {
        "spec_fingerprint": records[0].spec_fingerprint,
        "conditions": [{name: getattr(item, name) for name in _SHOWN} for item in records],
        "differing_conditions": differing,
        "quality": [_quality(session, record) for record in records],
        "trading": {
            "after_cutoff": compare_trading(unseen, is_evidence=is_llm),
            "all": compare_trading(setups, is_evidence=False),
        },
        "notes": _notes(records, differing),
    }
