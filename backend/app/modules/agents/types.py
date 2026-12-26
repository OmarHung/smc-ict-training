"""審查的共用型別。不載入任何數值運算或 LLM 的套件，API 也可以使用。"""

from dataclasses import dataclass
from enum import StrEnum


class Pipeline(StrEnum):
    MULTI_AGENT = "multi_agent"
    SINGLE_AGENT = "single_agent"


class EvidenceSource(StrEnum):
    """審查可以關掉的資料來源：與開著的審查比較，才知道它有沒有幫助。

    關掉之後工具還在，但什麼都查不到；prompt 與工具清單不變，差別只來自內容。
    """

    KNOWLEDGE = "knowledge"
    MEMORY = "memory"


class RunState(StrEnum):
    CREATED = "created"
    CONTEXT_READY = "context_ready"
    ANALYZING = "analyzing"
    CRITIQUING = "critiquing"
    RISK_CHECK = "risk_check"
    DECIDED = "decided"
    ABSTAINED = "abstained"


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
