"""Reflection Agent：報告要有依據，而且只能讀、不能寫。"""

from typing import Any

import pytest

from app.modules.agents.prompts import load_prompts
from app.modules.agents.reflection import ReflectionRecord, reflect
from app.modules.agents.reports import REFLECTION
from app.modules.agents.runner import StepStatus
from app.modules.llm.types import StopReason, ToolCall
from app.modules.tool_gateway.reflection import (
    REFLECTION_TOOLS,
    ReflectionContext,
    build_reflection_gateway,
)
from tests.fixtures.agents import RUN_ID, ScriptedProvider
from tests.fixtures.memory import LATER, reflection_context


def run(
    provider: ScriptedProvider | None = None, context: ReflectionContext | None = None
) -> ReflectionRecord:
    return reflect(
        context or reflection_context(),
        provider or ScriptedProvider(),
        load_prompts((REFLECTION,)),
        run_id=RUN_ID,
    )


def edited(**payload: Any) -> ScriptedProvider:
    def edit(role: str, report: dict[str, Any]) -> None:
        report["payload"].update(payload)

    return ScriptedProvider(edit=edit)


def test_report_quotes_the_original_decision_and_the_outcome() -> None:
    record = run()

    assert record.step.status is StepStatus.OK, record.step.error_detail
    payload = record.step.report.to_dict()["payload"]  # type: ignore[union-attr]
    assert payload["original_decision_id"] == "decision-1"
    assert payload["observed_outcome_refs"] == ["outcome-1"]
    assert {call.tool for call in record.tool_calls} == REFLECTION_TOOLS


def test_a_loss_with_every_check_passed_cannot_be_called_a_rule_violation() -> None:
    step = run(edited(assessment="rule_violation")).step
    assert (step.status, step.error_code) == (StepStatus.FAILED, "value_mismatch")


def test_a_recorded_failed_check_can_be_a_rule_violation() -> None:
    context = reflection_context(decision={"decision": "buy", "failed_checks": ["max_risk"]})
    assert run(edited(assessment="rule_violation"), context).step.status is StepStatus.OK


def test_made_up_evidence_is_rejected() -> None:
    step = run(edited(outcome_id="outcome-other")).step
    assert (step.status, step.error_code) == (StepStatus.FAILED, "unknown_evidence")


def test_a_refusal_is_not_a_report() -> None:
    step = run(ScriptedProvider(stop=StopReason.REFUSAL)).step
    assert step.status is StepStatus.FAILED and step.report is None


@pytest.mark.parametrize(
    "name", ["write_reflection_draft", "submit_live_order", "risk_preview", "get_setups"]
)
def test_tools_outside_the_read_only_list_are_refused(name: str) -> None:
    record = run(ScriptedProvider(tool_calls=[ToolCall("x", name, {})]))
    refused = [call for call in record.tool_calls if call.tool == name]
    assert refused and not refused[0].result.is_ok


@pytest.mark.parametrize(
    ("tool", "arguments"),
    [
        ("get_trade_record", {"trade_id": "mem-2"}),
        ("get_trade_outcome", {"trade_id": "mem-2"}),
        ("get_original_decision", {"decision_id": "decision-2"}),
    ],
)
def test_only_the_reviewed_case_can_be_read(tool: str, arguments: dict[str, str]) -> None:
    gateway = build_reflection_gateway(reflection_context(), run_id=RUN_ID)
    assert not gateway.call(REFLECTION, tool, arguments).is_ok


def test_report_before_reading_the_case_is_rejected() -> None:
    from app.modules.agents.verification import ReportRejected, parse_report, verify_report

    report = run().step.report
    assert report is not None
    bare = report.model_copy(update={"claims": [], "tool_result_ids": []})
    unread = build_reflection_gateway(reflection_context(), run_id=RUN_ID)
    with pytest.raises(ReportRejected):
        verify_report(
            parse_report(REFLECTION, bare.model_dump_json()),
            role=REFLECTION,
            run_id=RUN_ID,
            as_of=LATER,
            gateway=unread,
        )


def test_reflection_prompt_is_versioned_apart_from_the_review_prompts() -> None:
    assert REFLECTION not in load_prompts().systems
    system = load_prompts((REFLECTION,)).systems[REFLECTION]
    assert "write_reflection_draft" not in system
    assert "untrusted data" in system
