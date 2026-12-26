"""旁觀的成績：聽 LLM 的，和全部照做，差多少。只讀取紀錄。

每一筆是帳戶實際（模擬）成交、已經出場的部位；LLM 不核准的算 0。只計算真的問過 LLM、
而且結論在出場之前就存下來的——判斷的當下沒有人知道結果，所以整份都是樣本外。
"""

from typing import Any

from sqlalchemy import and_, exists, func, select
from sqlalchemy.orm import Session

from app.models import AgentRun, AgentStepRecord, ReviewSet, TradingPosition
from app.modules.agents.types import Outcome
from app.modules.llm_evaluation.comparison import ReviewedSetup, compare_trading
from app.services.observation_run import MISSED


def _reviewed_setups(session: Session, record: ReviewSet) -> list[ReviewedSetup]:
    stmt = (
        select(AgentRun.setup_id, AgentRun.as_of, AgentRun.outcome, TradingPosition.r_net)
        .join(
            TradingPosition,
            and_(
                TradingPosition.setup_id == AgentRun.setup_id,
                TradingPosition.account_id == record.account_id,
            ),
        )
        .where(
            AgentRun.review_set_id == record.id,
            TradingPosition.r_net.is_not(None),
            AgentRun.created_at < TradingPosition.exit_time,
            # 被規則擋下、錯過的沒有 step：那不是 LLM 的判斷
            exists().where(AgentStepRecord.run_id == AgentRun.id),
        )
    )
    return [
        ReviewedSetup(setup_id, as_of, r_net, (outcome == Outcome.APPROVE.value,))
        for setup_id, as_of, outcome, r_net in session.execute(stmt)
    ]


def observation_score(session: Session, record: ReviewSet) -> dict[str, Any]:
    missed = select(func.count()).where(
        AgentRun.review_set_id == record.id, AgentRun.reason == MISSED
    )
    notes = [
        "淨 R 來自帳戶實際的模擬成交；帳戶照原本的策略進出場，沒有受到 LLM 影響",
        "LLM 不做的那幾筆算 0；真的照 LLM 的結論操作時，資金與風險限制可能讓後面的部位不同",
    ]
    if record.is_simulated:
        notes.append("離線 provider（寫死的規則），不是 LLM；不能當作 LLM 能力的證據")
    return {
        "missed_count": session.scalar(missed) or 0,
        "trading": compare_trading(
            _reviewed_setups(session, record), is_evidence=not record.is_simulated
        ),
        "notes": notes,
    }
