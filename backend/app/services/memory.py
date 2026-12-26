"""交易記憶的寫入與載入。

案例由程式從既有的紀錄產生，只新增、不修改；原始紀錄不會被改動。同步函式，由呼叫端 commit。

- LLM 審查：每一個由 Agent 審查過、而且結果已經確定的 Setup 記一筆，不論結論是核准還是拒絕。
  結果是「假設照計畫下單」的標籤。規則階段就被擋下、沒有問過 Agent 的不記。
- 模擬交易：每一個已經出場的部位記一筆。重複執行不會多記。
"""

import uuid
from collections import defaultdict
from collections.abc import Iterable
from datetime import datetime
from typing import Any

from sqlalchemy import and_, or_, select
from sqlalchemy.orm import Session

from app.core.jsonable import json_safe
from app.models import (
    AgentRun,
    MemoryEpisode,
    MemoryReflection,
    ReviewSet,
    StrategyVersion,
    TradingAccount,
    TradingPosition,
    TradingSignal,
)
from app.modules.backtesting.config import current_versions
from app.modules.labels.types import LabelResult
from app.modules.memory.index import Episode, MemoryIndex, Reflection
from app.modules.tool_gateway.context import ReviewContext
from app.modules.tool_gateway.economics import net_r
from app.services.job_runner import utc_now

REVIEW, PAPER = "review", "paper"
DRAFT, APPROVED, REJECTED, REVOKED = "draft", "approved", "rejected", "revoked"


# ---- 審查 ----
def _label_of(context: ReviewContext) -> LabelResult | None:
    wanted = context.signal.setup.setup_id
    return next((item.label for item in context.samples if item.setup.setup_id == wanted), None)


def review_episode(
    record: ReviewSet, run: AgentRun, context: ReviewContext
) -> MemoryEpisode | None:
    """結果還不知道（資料不夠）時沒有東西可以記，回傳 None。"""
    label = _label_of(context)
    if label is None or label.label_end_time is None:
        return None
    signal, setup = context.signal, context.signal.setup
    regime = signal.regime
    return MemoryEpisode(
        id=uuid.uuid4(),
        origin=REVIEW,
        agent_run_id=run.id,
        setup_id=setup.setup_id,
        symbol=setup.symbol,
        definition=setup.definition,
        definition_version=setup.definition_version,
        timeframe=setup.timeframe.value,
        direction=setup.direction.value,
        trend=regime.trend.value if regime.trend else None,
        volatility=regime.volatility.value if regime.volatility else None,
        sessions=list(signal.sessions),
        decision=run.outcome,
        decision_reason=run.reason,
        decision_at=setup.detected_at,
        original=json_safe({"setup": setup.to_dict(), "failed_checks": []}),
        available_at=label.label_end_time,
        outcome=label.outcome.value,
        net_r=net_r(setup, label, context.cost_rates()),
        result=json_safe(
            {
                "gross_r": label.realized_r,
                "mfe_r": label.mfe_r,
                "mae_r": label.mae_r,
                "entry_time": label.entry_time,
                "exit_time": label.exit_time,
                "exit_price": label.exit_price,
                "resolution": label.resolution.value,
                "notes": list(label.notes),
            }
        ),
        is_hypothetical=True,
        is_simulated=record.is_simulated,
        versions={
            **current_versions(),
            "tool": record.tool_version,
            "prompt": record.prompt_digest,
            "llm": record.model,
        },
        created_at=utc_now(),
    )


# ---- 模擬交易 ----
def _paper_episode(
    position: TradingPosition, signal: TradingSignal, version: StrategyVersion
) -> MemoryEpisode:
    checks = [*signal.checks, *signal.risk_checks]
    failed = [item["name"] for item in checks if not item["passed"]]
    return MemoryEpisode(
        id=uuid.uuid4(),
        origin=PAPER,
        account_id=position.account_id,
        setup_id=position.setup_id,
        symbol=position.symbol,
        definition=position.definition,
        definition_version=signal.definition_version,
        timeframe=position.timeframe,
        direction=position.direction,
        trend=position.trend,
        volatility=position.volatility,
        sessions=position.sessions,
        decision=signal.action,
        decision_reason=signal.reason or "all_checks_passed",
        decision_at=position.detected_at,
        original={
            "setup": signal.setup,
            "checks": signal.checks,
            "risk_checks": signal.risk_checks,
            "failed_checks": failed,
            "planned_entry": signal.entry_price,
            "stop_loss": signal.stop_loss,
            "take_profit": signal.take_profit,
            "risk_amount": signal.risk_amount,
            "model_score": signal.score,
            "model_threshold": signal.threshold,
        },
        available_at=position.exit_time,
        outcome=position.exit_reason,
        net_r=position.r_net,
        result=json_safe(
            {
                "gross_r": position.r_gross,
                "net_pnl": position.net_pnl,
                "fees": position.fees,
                "slippage_cost": position.slippage_cost,
                "funding": position.funding,
                "entry_time": position.entry_time,
                "entry_price": position.entry_price,
                "exit_time": position.exit_time,
                "exit_price": position.exit_price,
                "notes": position.notes,
            }
        ),
        is_hypothetical=False,
        is_simulated=False,
        versions={
            "rule": version.rule_version,
            "setup": version.setup_version,
            "feature": version.feature_version,
            "backtest": version.engine_version,
            "strategy": version.fingerprint,
        },
        created_at=utc_now(),
    )


def record_paper_episodes(session: Session) -> int:
    """把還沒記過的、已經出場的部位記下來；回傳新增了幾筆。"""
    rows = session.execute(
        select(TradingPosition, TradingSignal, StrategyVersion)
        .join(
            TradingSignal,
            and_(
                TradingSignal.account_id == TradingPosition.account_id,
                TradingSignal.setup_id == TradingPosition.setup_id,
            ),
        )
        .join(TradingAccount, TradingAccount.id == TradingPosition.account_id)
        .join(StrategyVersion, StrategyVersion.id == TradingAccount.strategy_version_id)
        .outerjoin(
            MemoryEpisode,
            and_(
                MemoryEpisode.account_id == TradingPosition.account_id,
                MemoryEpisode.setup_id == TradingPosition.setup_id,
            ),
        )
        .where(TradingPosition.status == "closed", MemoryEpisode.id.is_(None))
        .order_by(TradingPosition.id)
    ).all()
    session.add_all(_paper_episode(*row) for row in rows)
    session.flush()
    return len(rows)


# ---- 載入 ----
def _reflections(
    session: Session, cutoff: datetime, include_simulated: bool
) -> dict[uuid.UUID, tuple[Reflection, ...]]:
    """在 `cutoff` 當下已經核准、還沒撤回的反思。"""
    stmt = select(MemoryReflection).where(
        MemoryReflection.review_status.in_((APPROVED, REVOKED)),
        MemoryReflection.reviewed_at <= cutoff,
        or_(MemoryReflection.revoked_at.is_(None), MemoryReflection.revoked_at > cutoff),
    )
    if not include_simulated:
        stmt = stmt.where(MemoryReflection.is_simulated.is_(False))
    found: dict[uuid.UUID, tuple[Reflection, ...]] = defaultdict(tuple)
    for item in session.scalars(stmt.order_by(MemoryReflection.reviewed_at, MemoryReflection.id)):
        found[item.episode_id] += (_reflection(item),)
    return found


def _reflection(item: MemoryReflection) -> Reflection:
    report: Any = item.report  # 核准過的一定有報告與核准時刻（資料庫的 CHECK）
    approved_at: Any = item.reviewed_at
    payload = report["payload"]
    parts = [report["summary"], *(row["text"] for row in payload["possible_explanations"])]
    if item.review_note:
        parts.append(f"審核者的補充：{item.review_note}")
    return Reflection(
        reflection_id=f"reflection-{item.id}",
        approved_at=approved_at,
        assessment=payload["assessment"],
        text="\n".join(parts),
        proposals=tuple(payload["research_proposals"]),
    )


def memory_key(episode_id: uuid.UUID) -> str:
    """Agent 引用一個案例時用的識別碼。"""
    return f"mem-{episode_id}"


def _episode(row: MemoryEpisode, reflections: Iterable[Reflection]) -> Episode:
    return Episode(
        memory_id=memory_key(row.id),
        origin=row.origin,
        setup_id=row.setup_id,
        symbol=row.symbol,
        definition=row.definition,
        timeframe=row.timeframe,
        direction=row.direction,
        trend=row.trend,
        volatility=row.volatility,
        sessions=tuple(row.sessions),
        decision=row.decision,
        decision_reason=row.decision_reason,
        decision_at=row.decision_at,
        available_at=row.available_at,
        outcome=row.outcome,
        net_r=row.net_r,
        is_hypothetical=row.is_hypothetical,
        reflections=tuple(reflections),
    )


def load_memory(
    session: Session,
    *,
    cutoff: datetime,
    include_simulated: bool,
    exclude_setup: str | None = None,
) -> MemoryIndex:
    """`cutoff` 當下記憶裡有的東西。

    重試一份審查時用同一個 `cutoff`（審查建立的時刻），之後才新增、核准或撤回的內容不會混進來。
    `include_simulated`：離線 provider 的決定只給離線的審查看。
    `exclude_setup`：檢討一個案例時不把它自己（或同一個 Setup 的另一筆紀錄）當成旁證。
    """
    stmt = select(MemoryEpisode).where(MemoryEpisode.created_at <= cutoff)
    if not include_simulated:
        stmt = stmt.where(MemoryEpisode.is_simulated.is_(False))
    if exclude_setup is not None:
        stmt = stmt.where(MemoryEpisode.setup_id != exclude_setup)
    reflections = _reflections(session, cutoff, include_simulated)
    return MemoryIndex(_episode(row, reflections.get(row.id, ())) for row in session.scalars(stmt))
