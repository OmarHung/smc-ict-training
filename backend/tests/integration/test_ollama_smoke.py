"""Explicit local-GPU smoke using the isolated PostgreSQL test database."""

import json
import os
from dataclasses import replace
from datetime import timedelta
from pathlib import Path

import httpx
import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.adapters.llm import ollama_provider
from app.adapters.llm.registry import create_llm_provider
from app.core.config import Settings
from app.core.jobs import JobStatus
from app.models import AgentStepRecord, ToolCallRow
from app.modules.agents.types import Pipeline
from app.modules.backtesting.config import LlmReview
from app.modules.llm.types import REVIEW_EVIDENCE_VERSION
from app.modules.llm.provider import LLMError
from app.modules.llm.types import LLMRequest, StopReason, UserTurn
from app.services.backtest_source import load_market_source
from app.services.review_jobs import provider_identity
from app.services.review_steps import detect, valid_signals
from app.workers.review_tasks import _run as run_review_job
from tests.fixtures.backtest_db import execute, make_backtest_spec, new_backtest, results_of
from tests.fixtures.observation import DECISIVE, look, new_observation
from tests.fixtures.paper_db import seed_market, start_session, stored, tick
from tests.fixtures.review_db import new_review, runs_of, store_bitcoin

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(
        os.environ.get("RUN_OLLAMA_SMOKE") != "1", reason="explicit local GPU smoke"
    ),
]


def _resident_model(settings: Settings) -> dict:
    response = httpx.get(f"{settings.ollama_base_url}/api/ps", timeout=10, trust_env=False)
    response.raise_for_status()
    return next(model for model in response.json()["models"] if model["name"] == settings.llm_model)


def test_local_review_saves_a_report_and_replays(db_session: Session) -> None:
    settings = Settings(llm_provider="ollama", llm_knowledge_cutoff=None)
    identity = provider_identity(settings)
    symbol = store_bitcoin(db_session, settings)
    spec = make_backtest_spec()
    source = load_market_source(db_session, spec, symbol)
    found, _ = detect(spec, source, lambda: None)
    candidate = valid_signals(found)[0].setup
    narrow = replace(
        spec,
        start=candidate.detected_at,
        end=candidate.detected_at + timedelta(hours=1),
        definitions=tuple(item for item in spec.definitions if item.name == candidate.definition),
    )
    pending = new_review(db_session, narrow, identity=identity, max_setups=1)
    review = run_review_job(db_session, pending.id, settings)
    assert review.status == JobStatus.SUCCEEDED.value
    assert review.provider_profile == identity.profile
    (run,) = runs_of(db_session, review)
    (step,) = db_session.scalars(select(AgentStepRecord).where(AgentStepRecord.run_id == run.id))
    calls = db_session.scalars(
        select(ToolCallRow).where(ToolCallRow.run_id == run.id).order_by(ToolCallRow.sequence)
    ).all()
    assert step.report is not None, (
        step.status,
        step.error_code,
        step.error_detail,
        step.transcript,
    )
    assert step.status in {"ok", "abstained"}, (step.status, step.report)
    assert any(call.tool == "risk_preview" and call.status == "ok" for call in calls), [
        (call.tool, call.status, call.arguments, call.result) for call in calls
    ]
    assert review.estimated_cost_usd is None
    assert review.input_tokens > 0 and review.output_tokens > 0
    receipts = [
        receipt for turn in step.transcript for receipt in turn.get("evidence_receipts", [])
    ]
    if (identity.profile or {}).get("review_evidence") == REVIEW_EVIDENCE_VERSION:
        verified = run.run_context["verified_numbers"]
        stats = next(call.result for call in calls if call.tool == "get_setup_statistics")
        assert verified["get_setup_statistics"]["expected_net_r"] == stats["data"]["expected_net_r"]
        assert verified["get_setup_statistics"]["result_id"] == stats["result_id"]
        assert stats["result_id"] in step.report["tool_result_ids"]
        assert any(receipt["result_id"] == stats["result_id"] for receipt in receipts)
    resident = _resident_model(settings)
    assert resident["size_vram"] > 0

    replay_spec = replace(narrow, llm_reviews=(LlmReview(str(review.id)),))
    first = results_of(db_session, execute(db_session, new_backtest(db_session, replay_spec)))
    second = results_of(db_session, execute(db_session, new_backtest(db_session, replay_spec)))
    checksums = {row.variant: row.checksum for row in first}
    assert len(checksums) == 2
    assert checksums == {row.variant: row.checksum for row in second}
    report = {
        "source": "synthetic_seed_11",
        "review_id": str(review.id),
        "run_id": str(run.id),
        "setup_id": run.setup_id,
        "as_of": run.as_of.isoformat(),
        "profile": identity.profile,
        "model": resident,
        "outcome": run.outcome,
        "reason": run.reason,
        "step_status": step.status,
        "duration_ms": step.duration_ms,
        "usage": step.usage,
        "report": step.report,
        "local_review_policy": run.run_context.get("local_review_policy"),
        "verified_numbers": run.run_context.get("verified_numbers"),
        "evidence_receipts": receipts,
        "tools": [
            {"name": call.tool, "status": call.status, "result_id": call.result.get("result_id")}
            for call in calls
        ],
        "replay_checksums": checksums,
    }
    if path := os.environ.get("OLLAMA_SMOKE_REPORT"):
        target = Path(path)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False))


def test_real_runtime_unloads_and_retries_after_injected_oom(monkeypatch) -> None:
    settings = Settings(llm_provider="ollama", llm_knowledge_cutoff=None)
    adapter = create_llm_provider(settings)
    request = LLMRequest("Reply with just READY.", (UserTurn("Ready?"),), max_output_tokens=32)
    assert adapter.generate(request, timeout_seconds=180).stop == StopReason.COMPLETE
    runtime = ollama_provider._request
    operations = []

    def inject(client, method, path, deadline, **kwargs):
        if path == "/api/chat":
            operations.append(("chat", kwargs["json"]))
            if len(operations) == 1:
                raise LLMError("injected OOM", code="oom")
        elif path == "/api/generate":
            operations.append(("unload", kwargs["json"]))
        return runtime(client, method, path, deadline, **kwargs)

    monkeypatch.setattr(ollama_provider, "_request", inject)
    assert adapter.generate(request, timeout_seconds=180).stop == StopReason.COMPLETE
    assert [name for name, _ in operations] == ["chat", "unload", "chat"]
    assert operations[0][1] == operations[2][1]
    assert _resident_model(settings)["size_vram"] > 0


def test_local_observation_saves_one_review_without_changing_ledger(db_session: Session) -> None:
    settings = Settings(llm_provider="ollama", llm_knowledge_cutoff=None)
    identity = provider_identity(settings)
    _, feed = seed_market(db_session, settings)
    account = start_session(db_session)
    record = new_observation(
        db_session,
        account,
        since=DECISIVE,
        pipeline=Pipeline.MULTI_AGENT,
        identity=identity,
        max_setups=1,
    )
    tick(db_session, account, feed, DECISIVE)
    before = stored(db_session, account)

    assert look(db_session, record, provider=create_llm_provider(settings)) == "judged", (
        record.error_message
    )
    (run,) = runs_of(db_session, record)
    steps = db_session.scalars(
        select(AgentStepRecord).where(AgentStepRecord.run_id == run.id)
    ).all()
    assert run.as_of == DECISIVE and record.provider_profile == identity.profile
    assert record.input_tokens > 0 and record.output_tokens > 0
    assert record.estimated_cost_usd is None and record.attempts == 0
    assert run.outcome in {"approve", "wait", "reject"}, (run.reason, run.detail)
    assert any(step.report and step.usage for step in steps), [
        (step.role, step.status, step.error_code) for step in steps
    ]
    assert stored(db_session, account) == before
    assert look(db_session, record) == "idle"
    assert [row.id for row in runs_of(db_session, record)] == [run.id]

    report = {
        "source": "isolated_synthetic_paper_replay",
        "observation_id": str(record.id),
        "run_id": str(run.id),
        "setup_id": run.setup_id,
        "as_of": run.as_of.isoformat(),
        "profile": identity.profile,
        "pipeline": record.pipeline,
        "outcome": run.outcome,
        "reason": run.reason,
        "roles": [step.role for step in steps if step.report],
        "input_tokens": record.input_tokens,
        "output_tokens": record.output_tokens,
        "ledger_unchanged": True,
        "duplicate_on_recheck": False,
    }
    if path := os.environ.get("OLLAMA_OBSERVATION_SMOKE_REPORT"):
        Path(path).write_text(
            json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
