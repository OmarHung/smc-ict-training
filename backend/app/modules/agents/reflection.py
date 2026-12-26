"""檢討一個已經有結果的案例：一個 Reflection Agent，報告要通過與審查相同的驗證。

輸出只是文字草稿。失敗、拒答、超出預算都不會產生草稿。
"""

from dataclasses import dataclass

from app.modules.agents.prompts import PromptBundle
from app.modules.agents.reports import REFLECTION
from app.modules.agents.runner import AgentRunner, AgentStep, RunLimits, RunMeter
from app.modules.llm.provider import LLMProvider
from app.modules.tool_gateway.reflection import ReflectionContext, build_reflection_gateway
from app.modules.tool_gateway.types import ToolCallRecord


@dataclass(frozen=True, slots=True)
class ReflectionRecord:
    step: AgentStep
    tool_calls: tuple[ToolCallRecord, ...]


def reflect(
    context: ReflectionContext,
    provider: LLMProvider,
    prompts: PromptBundle,
    *,
    run_id: str,
    limits: RunLimits | None = None,
) -> ReflectionRecord:
    gateway = build_reflection_gateway(context, run_id=run_id)
    runner = AgentRunner(
        provider,
        prompts,
        gateway,
        RunMeter(limits or RunLimits()),
        run_id=run_id,
        as_of=context.as_of,
        run_context={"run_id": run_id, "mode": "post_trade_review", **context.brief()},
        subject="trade_id",
    )
    return ReflectionRecord(runner.run(REFLECTION), gateway.records)
