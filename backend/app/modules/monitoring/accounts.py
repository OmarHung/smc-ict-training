"""模擬帳戶有沒有照常處理，以及它的旁觀有沒有停掉。"""

from dataclasses import dataclass
from datetime import datetime, timedelta

from app.modules.monitoring.findings import Finding, Severity

ACCOUNT = "paper_account"
OBSERVATION = "observation"
ENDED_NOTICE = timedelta(days=7)
"""帳戶或旁觀結束之後，提醒最多保留多久。"""
FAILURE_WARNING = 3
"""連續失敗幾次才提醒：偶爾一次通常下一輪就好了。"""


@dataclass(frozen=True, slots=True)
class AccountState:
    account_id: str
    name: str
    status: str
    stop_reason: str | None
    created_at: datetime
    last_tick_at: datetime | None
    stopped_at: datetime | None
    consecutive_failures: int
    error_message: str | None


def _finding(state: AccountState, code: str, severity: Severity, message: str) -> Finding:
    return Finding(code, severity, ACCOUNT, state.account_id, state.name, message)


def _ended(state: AccountState, now: datetime) -> Finding | None:
    """自己結束的帳戶（不是使用者停止的）。"""
    if state.stopped_at is None or now - state.stopped_at > ENDED_NOTICE:
        return None
    if state.status == "failed":
        reason = state.error_message or "沒有記錄原因"
        message = f"模擬交易 {state.name} 已失敗，不會再更新：{reason}"
        return _finding(state, "account_failed", Severity.CRITICAL, message)
    if state.stop_reason == "depleted":
        message = f"模擬交易 {state.name} 的權益已歸零，已停止"
        return _finding(state, "account_depleted", Severity.CRITICAL, message)
    if state.stop_reason == "expired":
        message = f"模擬交易 {state.name} 已到期停止；要繼續請用同一份設定開始新的"
        return _finding(state, "account_expired", Severity.WARNING, message)
    return None


def account_findings(
    state: AccountState, *, now: datetime, max_silence: timedelta
) -> list[Finding]:
    """`max_silence`：進行中的帳戶多久沒有被處理就算停住。"""
    if state.status not in ("running", "stopping"):
        ended = _ended(state, now)
        return [ended] if ended else []
    found: list[Finding] = []
    last_seen = state.last_tick_at or state.created_at
    if now - last_seen > max_silence:
        minutes = int((now - last_seen).total_seconds() // 60)
        message = f"模擬交易 {state.name} 已經 {minutes} 分鐘沒有被處理"
        found.append(_finding(state, "account_stalled", Severity.CRITICAL, message))
    if state.consecutive_failures >= FAILURE_WARNING:
        message = (
            f"模擬交易 {state.name} 連續 {state.consecutive_failures} 次處理失敗："
            f"{state.error_message or '沒有記錄原因'}"
        )
        found.append(_finding(state, "account_failing", Severity.WARNING, message))
    return found


def observation_finding(
    observation_id: str, name: str, *, error: str | None, failed_at: datetime, now: datetime
) -> Finding | None:
    """失敗的旁觀：停下來的期間到期的 Setup 不會補問，所以越早恢復越好。"""
    if now - failed_at > ENDED_NOTICE:
        return None
    message = f"LLM 旁觀 {name} 已失敗，不再判斷新的 Setup：{error or '沒有記錄原因'}"
    return Finding(
        "observation_failed", Severity.WARNING, OBSERVATION, observation_id, name, message
    )
