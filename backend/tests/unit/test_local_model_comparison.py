from copy import deepcopy

import pytest

from app.modules.agents.orchestrator import review_setup
from app.modules.agents.prompts import load_prompts
from app.modules.agents.types import Pipeline
from app.modules.llm_evaluation.cases import SUITE
from app.modules.llm_evaluation.local_comparison import (
    SnapshotCase,
    content_hash,
    pair_rows,
    record_result,
    run_id,
    summarize_model,
)
from scripts.compare_local_models import PIPELINE_MODEL, _archived_9b, _validate_baseline
from tests.fixtures.agents import ScriptedProvider


def test_same_context_exposes_same_ids_to_both_candidates() -> None:
    behavior = next(case for case in SUITE if case.key == "strong_long")
    case = SnapshotCase(behavior.key, behavior.build(), behavior)
    manifest = case.manifest()
    digest = content_hash(manifest)
    expected_id = run_id(digest, case.key, 1)
    assert expected_id != run_id(digest, case.key, 2)
    rows = []
    for _ in range(2):
        review = review_setup(
            case.context,
            ScriptedProvider(),
            load_prompts(),
            run_id=expected_id,
            pipeline=Pipeline.SINGLE_AGENT,
        )
        rows.append(record_result(case, review, repeat=1, elapsed_ms=10, events=[]))
    assert content_hash(case.manifest()) == digest
    assert rows[0]["tools"] == rows[1]["tools"]
    pair = pair_rows([rows[0]], [rows[1]])[0]
    assert pair["snapshot_id"] == manifest["snapshot_id"]
    assert pair["usable"] == [True, True]

    wrong = deepcopy(rows[1])
    wrong["snapshot_id"] = "changed"
    with pytest.raises(ValueError, match="Paired inputs diverged"):
        pair_rows([rows[0]], [wrong])
    with pytest.raises(ValueError, match="Duplicate"):
        pair_rows([rows[0]], [rows[1], rows[1]])


def test_historical_results_do_not_enter_behavior_grade() -> None:
    case = SnapshotCase("history:1", SUITE[0].build())
    review = review_setup(
        case.context,
        ScriptedProvider(),
        load_prompts(),
        run_id=run_id("test", case.key, 1),
        pipeline=Pipeline.SINGLE_AGENT,
    )
    row = record_result(
        case,
        review,
        repeat=1,
        elapsed_ms=100,
        events=[
            {"kind": "queue", "ms": 5},
            {"kind": "chat", "ms": 50, "eval_count": 10, "eval_duration": 100_000_000},
        ],
    )
    summary = summarize_model([row], behavior_count=30)
    assert row["expected"] is None
    assert row["is_correct"] is None
    assert summary["behavior"]["verdict"] == "incomplete"
    assert summary["historical"]["usable"] == 1
    assert summary["decode_tokens_per_s"] == 100.0
    assert summary["queue_p95_ms"] == 5.0


def test_pipeline_comparison_pins_single_agent_profile_and_case_identity() -> None:
    case = SnapshotCase("history:1", SUITE[0].build())
    baseline_manifest = {
        "profiles": [{"model": PIPELINE_MODEL, "context_tokens": 8192}],
        "pipeline": Pipeline.SINGLE_AGENT.value,
        "cases": [case.manifest()],
        "behavior_repeats": 1,
        "historical_repeats": 1,
        "suite_digest": "suite",
        "tool_catalog": "catalog",
        "prompt_digest": "prompts",
        "limits": {},
        "historical": {"source_version": "source", "spec": {}, "contract_source": {}},
    }
    digest = content_hash(baseline_manifest)
    row = {
        "case": case.key,
        "suite": "historical",
        "repeat": 1,
        "run_id": run_id(digest, case.key, 1),
        "snapshot_id": case.context.snapshot.snapshot_id,
    }
    baseline = {
        "complete": True,
        "plan_sha256": digest,
        "manifest": baseline_manifest,
        "runs": {PIPELINE_MODEL: [row]},
        "gpu_blocks": {PIPELINE_MODEL: []},
    }
    current = deepcopy(baseline_manifest)
    current["pipeline"] = Pipeline.MULTI_AGENT.value
    _validate_baseline(current, baseline, compare_pipeline=True)
    assert _archived_9b(baseline, [case], 1) == ([row], [])

    current["profiles"][0]["context_tokens"] = 16384
    with pytest.raises(ValueError, match="archived single-agent 9B profile"):
        _validate_baseline(current, baseline, compare_pipeline=True)
    row["run_id"] = run_id("changed", case.key, 1)
    with pytest.raises(ValueError, match="row differs"):
        _archived_9b(baseline, [case], 1)
