"""決定性的關卡：把 Agent 的候選決策變成審查結果。

這裡沒有任何語言模型。LLM 說 LONG 只是一個候選；方向、Setup、進場計畫與風險預覽有任何一項
對不上就不核准。核准也不等於下單——回測與模擬交易的決策引擎之後還會執行部位大小與風險限制。
"""

from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum

from app.core.trading import TradeDirection
from app.modules.agents.reports import AgentReport, CriticPayload, DecisionPayload
from app.modules.agents.verification import eligible_preview
from app.modules.setups.types import DetectedSetup
from app.modules.tool_gateway.catalog import entry_plan_id
from app.modules.tool_gateway.gateway import ToolGateway

_SIDES = {"LONG": TradeDirection.LONG, "SHORT": TradeDirection.SHORT}


class Outcome(StrEnum):
    APPROVE = "approve"
    WAIT = "wait"
    REJECT = "reject"
    ABSTAIN = "abstain"
    """沒有得到可以使用的結論（失敗、逾時、資料不足、超出預算）。"""


@dataclass(frozen=True, slots=True)
class Verdict:
    outcome: Outcome
    reason: str
    detail: str


def critic_verdict(report: AgentReport) -> Verdict | None:
    """Critic 提出會阻擋的缺陷時，直接結束審查。"""
    payload = report.payload
    if isinstance(payload, CriticPayload) and payload.is_blocking:
        return Verdict(Outcome.REJECT, "critic_block", "反證的 Agent 找到會阻擋這筆交易的缺陷")
    return None


def _expired(expires_at: str | None, setup: DetectedSetup) -> bool:
    if expires_at is None:
        return False
    try:
        moment = datetime.fromisoformat(expires_at)
    except ValueError:
        return True  # 看不懂的期限不可以當作沒有期限
    return moment.tzinfo is None or moment <= setup.detected_at


def judge(report: AgentReport, setup: DetectedSetup, gateway: ToolGateway) -> Verdict:
    payload = report.payload
    if not isinstance(payload, DecisionPayload) or report.status != "ok":
        return Verdict(Outcome.ABSTAIN, "no_decision", "Agent 沒有提出可以使用的決策")
    side = _SIDES.get(payload.decision)
    if side is None:
        outcome = Outcome.WAIT if payload.decision == "WAIT" else Outcome.REJECT
        return Verdict(outcome, f"agent_{outcome.value}", report.summary)
    problems = (
        (payload.setup_id != setup.setup_id, "setup_mismatch", "決策引用的不是要審查的 Setup"),
        (side is not setup.direction, "direction_mismatch", "決策的方向與 Setup 的方向相反"),
        (
            payload.entry_plan_id != entry_plan_id(setup.setup_id),
            "plan_mismatch",
            "決策沒有使用規則引擎產生的進場計畫",
        ),
        (
            eligible_preview(gateway, payload.risk_preview_id) is None,
            "risk_preview_not_passed",
            "沒有通過的風險預覽",
        ),
        (_expired(payload.expires_at, setup), "expired", "決策的期限已過或無法辨識"),
    )
    for is_problem, reason, detail in problems:
        if is_problem:
            return Verdict(Outcome.REJECT, reason, detail)
    return Verdict(Outcome.APPROVE, "approved", report.summary)
