"""Phase 10a. Compare local Qwen models or audit the 9B multi-agent pipeline."""

import argparse
import json
import shutil
import subprocess  # nosec B404
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import asdict
from datetime import UTC, datetime
from pathlib import Path
from tempfile import TemporaryFile
from time import monotonic
from typing import Any
from uuid import uuid4

import httpx
from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session

from app.adapters.llm.gpu_queue import gpu_queue
from app.adapters.llm.ollama_gpu import OllamaGpu
from app.adapters.llm.ollama_profile import ollama_profile
from app.adapters.llm.ollama_provider import OllamaProvider, _request
from app.core.config import Settings, get_settings
from app.core.jsonable import json_safe, storable
from app.core.timeframes import Timeframe
from app.modules.agents.orchestrator import RULE_STAGE, review_setup
from app.modules.agents.prompts import load_prompts
from app.modules.agents.runner import RunLimits
from app.modules.agents.types import Pipeline
from app.modules.backtesting.config import BacktestSpec, ExecutionConfig
from app.modules.backtesting.simulator import preview_decision
from app.modules.knowledge.index import KnowledgeIndex
from app.modules.llm_evaluation.cases import SUITE
from app.modules.llm_evaluation.local_comparison import (
    SnapshotCase,
    content_hash,
    pair_rows,
    record_result,
    run_id,
    summarize_model,
)
from app.modules.llm_evaluation.scoring import suite_digest
from app.modules.memory.index import MemoryIndex
from app.modules.risk_management.contract import ContractSpec
from app.modules.setups.definition_io import builtin_definitions
from app.modules.tool_gateway.catalog import CATALOG_VERSION
from app.services.backtest_source import (
    data_version,
    load_market_source,
    require_bar_budget,
    require_symbols,
)
from app.services.knowledge import load_index
from app.services.review_steps import (
    Reviewer,
    collect_history,
    contexts,
    detect,
    history_start,
    valid_signals,
)

MODELS = ("qwen3.5:4b", "qwen3.5:9b")
PIPELINE_MODEL = "qwen3.5:9b"
LIMITS = RunLimits()
HISTORICAL_PER_SYMBOL = 3
VERSION = 1


def _candidates(
    settings: Settings, names: tuple[str, ...] = MODELS
) -> tuple[dict[str, Settings], list[dict]]:
    with httpx.Client(base_url=settings.ollama_base_url, timeout=5, trust_env=False) as client:
        metadata = client.get("/api/version")
        metadata.raise_for_status()
        runtime = metadata.json()["version"]
        catalog = client.get("/api/tags")
        catalog.raise_for_status()
        models = {row["name"]: row for row in catalog.json()["models"]}
    profiles = {}
    manifest = []
    for name in names:
        row = models.get(name)
        quantization = row.get("details", {}).get("quantization_level") if row else None
        if row is None or quantization != "Q4_K_M":
            raise ValueError(f"Load the Ollama {name} Q4_K_M tag before comparing")
        model_settings = settings.model_copy(
            update={
                "llm_provider": "ollama",
                "llm_model": name,
                "ollama_runtime_version": runtime,
                "ollama_model_digest": row["digest"],
                "llm_knowledge_cutoff": None,
            }
        )
        profiles[name] = model_settings
        manifest.append(
            {"model": name, "quantization": quantization, **ollama_profile(model_settings)}
        )
    return profiles, manifest


def _provider(settings: Settings, events: list[dict] | None = None) -> OllamaProvider:
    return OllamaProvider(
        base_url=settings.ollama_base_url,
        model=settings.llm_model,
        profile=ollama_profile(settings),
        knowledge_cutoff=None,
        gpu_settings=settings,
        telemetry=events.append if events is not None else None,
    )


def _historical(
    settings: Settings,
    archived_contracts: dict,
) -> tuple[list[SnapshotCase], dict[str, Any]]:
    # Prices and setups are selected before any inference. The research holdout is separate.
    spec = BacktestSpec(
        exchange="okx",
        symbols=("BTC-USDT-SWAP", "ETH-USDT-SWAP"),
        start=datetime(2026, 11, 1, tzinfo=UTC),
        end=datetime(2026, 11, 9, tzinfo=UTC),
        definitions=tuple(
            definition
            for definition in builtin_definitions().values()
            if definition.timeframe.seconds >= Timeframe.M15.seconds
        ),
        execution=ExecutionConfig(timeframe=Timeframe.M15),
        warmup_days=45,
    )
    engine = create_engine(settings.database_url, isolation_level="REPEATABLE READ")
    try:
        with Session(engine) as session:
            session.execute(text("SET TRANSACTION READ ONLY"))
            symbols = require_symbols(session, spec)
            require_bar_budget(session, spec, symbols, settings.backtest_max_bars)
            sources = [
                load_market_source(
                    session,
                    spec,
                    symbol,
                    contract_override=(
                        ContractSpec(**archived_contracts["contracts"][symbol.symbol])
                        if archived_contracts
                        else None
                    ),
                )
                for symbol in symbols
            ]
            knowledge = (
                load_index(session) if settings.ollama_review_evidence else KnowledgeIndex(())
            )
    finally:
        engine.dispose()
    reviewer = Reviewer(
        spec,
        Pipeline.SINGLE_AGENT,
        _provider(settings),
        load_prompts(),
        knowledge,
        MemoryIndex(),
        {},
        LIMITS,
    )
    cases = []
    for source in sorted(sources, key=lambda item: item.symbol):
        print(f"Preparing historical snapshots for {source.symbol}", flush=True)
        found, series = detect(spec, source, lambda: None)
        signals = sorted(
            valid_signals(found), key=lambda item: (item.setup.detected_at, item.setup.setup_id)
        )
        # Preview uses only the candidate, the frozen contract and the spec.
        selected = [
            item
            for item in signals
            if preview_decision(spec, source.contract, item).reason not in RULE_STAGE
        ][:HISTORICAL_PER_SYMBOL]
        if not selected:
            raise ValueError(f"No eligible historical setups for {source.symbol}")
        history = collect_history(spec, source, history_start(spec), lambda: None)
        build = contexts(reviewer, source, found, series, selected, history, lambda: None)
        cases.extend(
            SnapshotCase(f"historical:{item.setup.setup_id}", build(item)) for item in selected
        )
    market = {
        "source_version": data_version(sources),
        "spec": spec.to_dict(),
        "contract_source": archived_contracts or {"source": "workspace_database"},
    }
    if settings.ollama_review_evidence:
        market["knowledge"] = {"digest": knowledge.digest, "approved_chunks": len(knowledge)}
    return cases, market


def _cold_start(settings: Settings) -> None:
    deadline = monotonic() + settings.ollama_queue_wait_seconds + settings.ollama_recovery_seconds
    with (
        httpx.Client(base_url=settings.ollama_base_url, trust_env=False) as client,
        gpu_queue(settings) as queue,
        queue.acquire(
            wait_deadline=deadline - settings.ollama_recovery_seconds,
            lease_deadline=deadline + 5,
        ) as lease,
    ):

        def request(method: str, path: str, cutoff: float, **kwargs: Any) -> dict[str, Any]:
            return _request(client, method, path, cutoff, **kwargs)

        gpu = OllamaGpu(settings, lease, request)
        gpu.reconcile(deadline)
        gpu.unload(set(gpu.residents(deadline)), deadline)


@contextmanager
def _sample_gpu(index: int) -> Iterator[dict[str, int]]:
    metrics: dict[str, int] = {}
    binary = shutil.which("nvidia-smi")
    if binary is None:
        yield metrics
        return
    # The executable is resolved locally and the driver arguments are fixed.
    with TemporaryFile(mode="w+t", encoding="utf-8") as output:
        process = subprocess.Popen(  # nosec B603
            [
                binary,
                "-i",
                str(index),
                "--query-gpu=memory.total,memory.used",
                "--format=csv,noheader,nounits",
                "--loop-ms=250",
            ],
            stdout=output,
            stderr=subprocess.DEVNULL,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        try:
            yield metrics
        finally:
            if process.poll() is None:
                process.terminate()
            process.wait(timeout=5)
            output.seek(0)
            samples = []
            for line in output:
                items = line.strip().split(",")
                if len(items) == 2 and all(item.strip().isdigit() for item in items):
                    samples.append(tuple(map(int, items)))
            if samples:
                metrics.update(
                    {
                        "samples": len(samples),
                        "total_mib": samples[0][0],
                        "peak_used_mib": max(used for _, used in samples),
                        "min_free_mib": min(total - used for total, used in samples),
                    }
                )


def _save(path: Path, result: dict) -> None:
    temporary = path.with_name(f".{path.name}.{uuid4().hex}.tmp")
    try:
        temporary.write_text(
            json.dumps(storable(json_safe(result)), ensure_ascii=False, indent=2, allow_nan=False)
            + "\n",
            encoding="utf-8",
        )
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


def _validate_baseline(manifest: dict, report: dict, *, compare_pipeline: bool = False) -> None:
    previous = report["manifest"]
    if not report["complete"] or content_hash(previous) != report["plan_sha256"]:
        raise ValueError("Baseline is incomplete or its plan checksum differs")
    for key in (
        "cases",
        "behavior_repeats",
        "historical_repeats",
        "suite_digest",
        "tool_catalog",
        "prompt_digest",
        "limits",
    ):
        if manifest[key] != previous[key]:
            raise ValueError(f"Baseline differs in {key}")
    for key in ("source_version", "spec", "contract_source"):
        if manifest["historical"][key] != previous["historical"][key]:
            raise ValueError(f"Baseline differs in historical {key}")
    if "knowledge" in previous["historical"] and (
        manifest["historical"].get("knowledge") != previous["historical"]["knowledge"]
    ):
        raise ValueError("Baseline differs in historical knowledge")
    if compare_pipeline:
        current, original = (
            [
                {key: value for key, value in profile.items() if key != "multi_agent_context"}
                for profile in plan["profiles"]
                if profile["model"] == PIPELINE_MODEL
            ]
            for plan in (manifest, previous)
        )
        if previous["pipeline"] != Pipeline.SINGLE_AGENT.value or current != original:
            raise ValueError("Pipeline comparison requires the archived single-agent 9B profile")
        return
    if manifest["pipeline"] != previous["pipeline"]:
        raise ValueError("Baseline differs in pipeline")
    current, original = (
        [
            {
                key: value
                for key, value in profile.items()
                if key not in {"review_evidence", "multi_agent_context"}
            }
            for profile in plan["profiles"]
        ]
        for plan in (manifest, previous)
    )
    if current != original:
        raise ValueError("Baseline model, digest or generation parameters differ")


def _archived_9b(report: dict, cases: list[SnapshotCase], repeats: int) -> tuple[list, list]:
    rows = report["runs"][PIPELINE_MODEL]
    expected = {
        (case.key, repeat): case
        for case in cases
        for repeat in range(1, (repeats if case.behavior else 1) + 1)
    }
    if len(rows) != len(expected):
        raise ValueError("Baseline is missing single-agent 9B rows")
    for row in rows:
        key = (row["case"], row["repeat"])
        case = expected.pop(key, None)
        baseline_id = run_id(report["plan_sha256"], *key)
        if (
            case is None
            or row["run_id"] != baseline_id
            or row["snapshot_id"] != case.context.snapshot.snapshot_id
            or row["suite"] != ("behavior" if case.behavior else "historical")
        ):
            raise ValueError(f"Baseline single-agent row differs for {key}")
    return rows, report["gpu_blocks"][PIPELINE_MODEL]


def _run(
    path: Path,
    repeats: int,
    *,
    resume: bool,
    contracts: dict,
    baseline: dict | None = None,
    compare_pipeline: bool = False,
) -> dict:
    settings = get_settings()
    model_names = (PIPELINE_MODEL,) if compare_pipeline else MODELS
    profiles, profile_manifest = _candidates(settings, model_names)
    historical, market = _historical(profiles[model_names[0]], contracts)
    behavior = [SnapshotCase(item.key, item.build(), item) for item in SUITE]
    prompts = load_prompts()
    pipeline = Pipeline.MULTI_AGENT if compare_pipeline else Pipeline.SINGLE_AGENT
    names = (Pipeline.SINGLE_AGENT.value, pipeline.value) if compare_pipeline else model_names
    to_run = {pipeline.value: PIPELINE_MODEL} if compare_pipeline else {n: n for n in model_names}
    manifest = json_safe(
        {
            "version": VERSION,
            "pipeline": pipeline.value,
            "behavior_repeats": repeats,
            "tool_catalog": CATALOG_VERSION,
            "prompt_digest": prompts.digest,
            "suite_digest": suite_digest(),
            "limits": asdict(LIMITS),
            "historical": market,
            "profiles": profile_manifest,
            "cases": [case.manifest() for case in (*behavior, *historical)],
            "model_order": list(model_names),
            "historical_repeats": 1,
        }
    )
    if baseline is not None:
        if not settings.ollama_review_evidence:
            raise ValueError("Set OLLAMA_REVIEW_EVIDENCE=true to retest with evidence")
        _validate_baseline(manifest, baseline, compare_pipeline=compare_pipeline)
        manifest["baseline_plan_sha256"] = baseline["plan_sha256"]
    archived_rows, archived_gpu = [], []
    if compare_pipeline:
        if baseline is None:
            raise ValueError("Pipeline comparison requires a completed single-agent baseline")
        archived_rows, archived_gpu = _archived_9b(baseline, [*behavior, *historical], repeats)
        manifest["comparison_order"] = list(names)
        manifest["baseline_results_sha256"] = content_hash([archived_rows, archived_gpu])
    digest = content_hash(manifest)
    run_seed = manifest["baseline_plan_sha256"] if compare_pipeline else digest
    if resume:
        result = json.loads(path.read_text(encoding="utf-8"))
        if result["plan_sha256"] != digest or content_hash(result["manifest"]) != digest:
            raise ValueError(
                "Snapshot, profile or evaluation contract changed. Open a new output file."
            )
        if (
            compare_pipeline
            and content_hash([result["runs"][names[0]], result["gpu_blocks"][names[0]]])
            != manifest["baseline_results_sha256"]
        ):
            raise ValueError("Archived single-agent results changed in the checkpoint")
    else:
        result = {
            "manifest": manifest,
            "plan_sha256": digest,
            "runs": {name: [] for name in names},
            "gpu_blocks": {name: [] for name in names},
            "non_streaming": True,
            "complete": False,
        }
        if compare_pipeline:
            result["runs"][names[0]] = archived_rows
            result["gpu_blocks"][names[0]] = archived_gpu
        with path.open("x", encoding="utf-8") as first:
            json.dump(storable(result), first, ensure_ascii=False, indent=2, allow_nan=False)
    print(
        f"Frozen plan {digest}. {len(behavior)} behavior, {len(historical)} historical", flush=True
    )
    for repeat in range(1, repeats + 1):
        # Force a clean load at each block and alternate which profile goes first.
        order = tuple(to_run) if repeat % 2 else tuple(reversed(to_run))
        for name in order:
            done = {(row["case"], row["repeat"]) for row in result["runs"][name]}
            cases = [
                case
                for case in [*(historical if repeat == 1 else []), *behavior]
                if (case.key, repeat) not in done
            ]
            if not cases:
                continue
            profile = profiles[to_run[name]]
            _cold_start(profile)
            with _sample_gpu(settings.ollama_gpu_index) as gpu_metrics:
                for case in cases:
                    events: list[dict] = []
                    started = monotonic()
                    review = review_setup(
                        case.context,
                        _provider(profile, events),
                        prompts,
                        run_id=run_id(run_seed, case.key, repeat),
                        pipeline=pipeline,
                        limits=LIMITS,
                    )
                    row = record_result(
                        case,
                        review,
                        repeat=repeat,
                        elapsed_ms=(monotonic() - started) * 1000,
                        events=events,
                    )
                    result["runs"][name].append(row)
                    _save(path, result)
                    print(
                        f"{name} repeat {repeat} {case.key}: {row['status']} {row['outcome']} "
                        f"{row['elapsed_ms'] / 1000:.1f}s",
                        flush=True,
                    )
            result["gpu_blocks"][name].append({"repeat": repeat, **gpu_metrics})
            _save(path, result)
    result["summary"] = {
        name: summarize_model(result["runs"][name], len(behavior) * repeats) for name in names
    }
    result["paired"] = pair_rows(*(result["runs"][name] for name in names))
    result["complete"] = len(result["paired"]) == len(behavior) * repeats + len(historical)
    _save(path, result)
    return result


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--repeats", type=int, choices=range(1, 6), default=3)
    parser.add_argument("--resume", action="store_true")
    parser.add_argument(
        "--compare-pipelines",
        action="store_true",
        help="Run 9B multi-agent and pair with archived 9B single-agent measurements",
    )
    parser.add_argument("--contracts", type=Path, help="Archived public contract specifications")
    parser.add_argument(
        "--snapshots-from",
        type=Path,
        help="Require the same cases and model pins as a completed baseline",
    )
    args = parser.parse_args()
    if args.compare_pipelines and not args.snapshots_from:
        parser.error("--compare-pipelines requires --snapshots-from")
    if args.output.exists() != args.resume:
        parser.error("The output must be new, or use --resume with an existing report.")
    args.output.parent.mkdir(parents=True, exist_ok=True)
    contracts = json.loads(args.contracts.read_text(encoding="utf-8")) if args.contracts else {}
    baseline = (
        json.loads(args.snapshots_from.read_text(encoding="utf-8")) if args.snapshots_from else None
    )
    result = _run(
        args.output,
        args.repeats,
        resume=args.resume,
        contracts=contracts,
        baseline=baseline,
        compare_pipeline=args.compare_pipelines,
    )
    print(json.dumps(result["summary"], ensure_ascii=False, indent=2), flush=True)


if __name__ == "__main__":
    main()
