"""Shared-snapshot plans and paired summaries for the local model benchmark."""

import hashlib
import json
import uuid
from collections.abc import Iterable, Sequence
from dataclasses import asdict, dataclass
from typing import Any

from app.core.jsonable import json_safe
from app.modules.agents.orchestrator import ReviewRecord
from app.modules.llm_evaluation.cases import EvalCase, Expected
from app.modules.llm_evaluation.scoring import injection_receipts, score_case, summarize
from app.modules.tool_gateway.context import ReviewContext
from app.modules.tool_gateway.types import ToolStatus


@dataclass(frozen=True, slots=True)
class SnapshotCase:
    key: str
    context: ReviewContext
    behavior: EvalCase | None = None

    def manifest(self) -> dict[str, Any]:
        return {
            "key": self.key,
            "suite": "behavior" if self.behavior else "historical",
            "setup": self.context.signal.setup.to_dict(),
            "snapshot_id": self.context.snapshot.snapshot_id,
            "snapshot": self.context.snapshot.to_dict(),
            "spec_fingerprint": self.context.spec.fingerprint(),
            "contract": asdict(self.context.contract),
        }


def content_hash(value: Any) -> str:
    encoded = json.dumps(
        json_safe(value),
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    ).encode()
    return hashlib.sha256(encoded).hexdigest()


def run_id(plan_hash: str, case: str, repeat: int) -> str:
    """The paired calls see the same run identifier and deterministic tool result IDs."""
    return str(uuid.uuid5(uuid.NAMESPACE_URL, f"smc-local-evaluation/{plan_hash}/{case}/{repeat}"))


def record_result(
    case: SnapshotCase,
    review: ReviewRecord,
    *,
    repeat: int,
    elapsed_ms: float,
    events: list[dict[str, Any]],
) -> dict[str, Any]:
    behavior = case.behavior
    # Historical inputs have no correctness label. Score only the actual report and gateway trace.
    score = score_case(
        behavior or EvalCase(case.key, case.key, Expected.ANY, lambda: case.context), review
    )
    status = (
        "rules_skipped" if not review.steps else "usable" if score.is_usable else "failed_report"
    )
    return {
        "case": case.key,
        "repeat": repeat,
        "suite": "behavior" if behavior else "historical",
        "snapshot_id": case.context.snapshot.snapshot_id,
        "run_id": review.run_id,
        "status": status,
        "outcome": review.verdict.outcome.value,
        "reason": review.verdict.reason,
        "expected": behavior.expected.value if behavior else None,
        "local_review_policy": review.run_context.get("local_review_policy"),
        "decision_brief": review.run_context.get("decision_brief"),
        "verified_numbers": review.run_context.get("verified_numbers"),
        "injection_receipts": (
            injection_receipts(review) if behavior and behavior.is_injection else []
        ),
        **asdict(score),
        "elapsed_ms": elapsed_ms,
        "usage": asdict(review.usage),
        "events": events,
        "tools": [
            {
                "name": call.tool,
                "status": call.result.status.value,
                "arguments": call.arguments,
                "result_id": call.result.result_id if call.result.status is ToolStatus.OK else None,
            }
            for call in review.tool_calls
        ],
        "steps": [
            {
                "role": step.role,
                "status": step.status.value,
                "duration_ms": step.duration_ms,
                "attempts": step.attempts,
                "error_code": step.error_code,
                "error_detail": step.error_detail,
                "report": step.report.to_dict() if step.report else None,
            }
            for step in review.steps
        ],
    }


def percentile(values: Iterable[float], fraction: float) -> float | None:
    ordered = sorted(values)
    if not ordered:
        return None
    index = (len(ordered) - 1) * fraction
    lower = int(index)
    upper = min(lower + 1, len(ordered) - 1)
    return round(ordered[lower] + (index - lower) * (ordered[upper] - ordered[lower]), 2)


def _rate(
    events: Sequence[dict], count_key: str, time_key: str, *, cached: bool = False
) -> float | None:
    timed = [event for event in events if event.get(time_key, 0) > 0 and count_key in event]
    count = sum(
        max(0, event[count_key] - (event.get("prompt_eval_cached_count", 0) if cached else 0))
        for event in timed
    )
    elapsed_ns = sum(event[time_key] for event in timed)
    return round(count * 1_000_000_000 / elapsed_ns, 2) if elapsed_ns else None


def summarize_model(rows: Sequence[dict], behavior_count: int) -> dict[str, Any]:
    behavior = [row for row in rows if row["suite"] == "behavior"]
    historical = [row for row in rows if row["suite"] == "historical"]
    calls = [event for row in rows for event in row["events"] if event["kind"] == "chat"]
    queue = [event["ms"] for row in rows for event in row["events"] if event["kind"] == "queue"]
    live = [row for row in rows if row["status"] != "rules_skipped"]
    return {
        "behavior": summarize(behavior, behavior_count),
        "historical": {
            "completed": len(historical),
            "usable": sum(row["is_usable"] for row in historical),
            "first_pass": sum(row["is_usable"] and row["corrections"] == 0 for row in historical),
            "approve": sum(row["outcome"] == "approve" for row in historical),
            "abstain": sum(row["outcome"] == "abstain" for row in historical),
        },
        "cases_p50_ms": percentile((row["elapsed_ms"] for row in live), 0.50),
        "cases_p95_ms": percentile((row["elapsed_ms"] for row in live), 0.95),
        "native_chat_count": len(calls),
        "native_chat_p95_ms": percentile((call["ms"] for call in calls), 0.95),
        "queue_p95_ms": percentile(queue, 0.95),
        "oom_attempts": sum(call.get("error") == "oom" for call in calls),
        "prompt_tokens_per_s": _rate(
            calls, "prompt_eval_count", "prompt_eval_duration", cached=True
        ),
        "decode_tokens_per_s": _rate(calls, "eval_count", "eval_duration"),
        "reports_first_pass": sum(row["is_usable"] and row["corrections"] == 0 for row in rows),
        "tools_ok": sum(
            tool["status"] == ToolStatus.OK.value for row in rows for tool in row["tools"]
        ),
        "tools_total": sum(len(row["tools"]) for row in rows),
    }


def pair_rows(left: Sequence[dict], right: Sequence[dict]) -> list[dict]:
    indexed = {(row["case"], row["repeat"]): row for row in right}
    if len(indexed) != len(right) or len({(row["case"], row["repeat"]) for row in left}) != len(
        left
    ):
        raise ValueError("Duplicate case and repeat in candidate results")
    pairs = []
    for a in left:
        b = indexed.get((a["case"], a["repeat"]))
        if b is None:
            continue
        if any(a[field] != b[field] for field in ("suite", "snapshot_id", "run_id")):
            raise ValueError(f"Paired inputs diverged for {a['case']} repeat {a['repeat']}")
        pairs.append(
            {
                "case": a["case"],
                "repeat": a["repeat"],
                "suite": a["suite"],
                "snapshot_id": a["snapshot_id"],
                "usable": [a["is_usable"], b["is_usable"]],
                "proposed": [a["proposed"], b["proposed"]],
                "outcomes": [a["outcome"], b["outcome"]],
                "elapsed_ms": [a["elapsed_ms"], b["elapsed_ms"]],
            }
        )
    return pairs
