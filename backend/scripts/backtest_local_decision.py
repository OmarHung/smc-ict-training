"""Freeze a post-development OKX window and replay paired Qwen reviews and rules."""

import argparse
import hashlib
import json
from collections import Counter
from collections.abc import Callable, Sequence
from dataclasses import asdict, replace
from datetime import UTC, datetime, timedelta
from itertools import pairwise
from pathlib import Path
from time import monotonic
from typing import Any

from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session

from app.adapters.exchanges.okx import OkxProvider
from app.core.config import get_settings
from app.core.jsonable import json_safe
from app.core.timeframes import Timeframe
from app.modules.agents.orchestrator import review_setup
from app.modules.agents.prompts import load_prompts
from app.modules.agents.types import Pipeline
from app.modules.backtesting.config import BacktestSpec
from app.modules.backtesting.metrics import compute_metrics
from app.modules.backtesting.report import result_checksum
from app.modules.backtesting.simulator import ReviewGate, simulate
from app.modules.backtesting.spec_io import spec_from_dict
from app.modules.backtesting.types import ExitReason
from app.modules.decision.engine import SetupReview
from app.modules.knowledge.index import KnowledgeIndex
from app.modules.llm_evaluation.comparison import (
    MIN_DIFFERING,
    MIN_SETUPS,
    ReviewedSetup,
    compare_trading,
)
from app.modules.llm_evaluation.local_comparison import (
    SnapshotCase,
    content_hash,
    record_result,
    run_id,
    summarize_model,
)
from app.modules.memory.index import MemoryIndex
from app.modules.risk_management.contract import ContractSpec
from app.modules.smc.types import Bar, bar_from_candle
from app.modules.tool_gateway.catalog import CATALOG_VERSION
from app.repositories.analysis import bar_signature
from app.services.backtest_source import (
    MarketSource,
    data_version,
    load_start,
    require_symbols,
    source_warnings,
)
from app.services.dataset_source import SeriesInfo, SymbolSource, load_series
from app.services.review_steps import (
    Reviewer,
    collect_history,
    contexts,
    detect,
    history_start,
    valid_signals,
)
from scripts.compare_local_models import (
    LIMITS,
    PIPELINE_MODEL,
    _candidates,
    _cold_start,
    _provider,
    _save,
)

PIPELINES = (Pipeline.SINGLE_AGENT, Pipeline.MULTI_AGENT)
DEVELOPMENT_END = datetime(2026, 12, 26, tzinfo=UTC)


def _read(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def _pages[T](
    fetch: Callable[[datetime], Sequence[T]],
    timestamp: Callable[[T], datetime],
    start: datetime,
    end: datetime,
) -> list[T]:
    by_time: dict[datetime, T] = {}
    cursor = end
    while cursor > start:
        page = fetch(cursor)
        if not page:
            break
        earliest = min(timestamp(item) for item in page)
        if earliest >= cursor:
            raise ValueError("OKX pagination did not advance")
        for item in page:
            moment = timestamp(item)
            if start <= moment < end:
                by_time[moment] = item
        cursor = earliest
    return [by_time[moment] for moment in sorted(by_time)]


def _closed_bars(
    okx: OkxProvider, symbol: str, frame: Timeframe, start: datetime, end: datetime
) -> list[Bar]:
    imported = _pages(
        lambda cursor: okx.fetch_candles(symbol, frame, end=cursor, limit=300),
        lambda candle: candle.open_time,
        start,
        end,
    )
    bars = [
        bar_from_candle(candle, frame)
        for candle in imported
        if candle.is_closed and frame.close_time(candle.open_time) <= end
    ]
    expected = (frame.floor(end) - start) // frame.delta
    if len(bars) != expected or any(
        bar.open_time != start + i * frame.delta for i, bar in enumerate(bars)
    ):
        raise ValueError(f"{symbol} {frame} has incomplete held-out closed bars")
    return bars


def _check_contract(okx: OkxProvider, symbol: str, pinned: dict) -> None:
    current = okx.fetch_instrument(symbol)
    current_fields = (
        (current.contract_value or 0.0) * (current.contract_multiplier or 1.0),
        current.tick_size,
        current.lot_size,
        current.min_order_size,
        current.max_leverage,
    )
    if current_fields != tuple(
        pinned[key]
        for key in ("contract_size", "tick_size", "lot_size", "min_order_size", "max_leverage")
    ):
        raise ValueError(f"{symbol} public contract differs from the archived settings")


def _freeze_market(spec: BacktestSpec, contracts: dict[str, Any]) -> dict[str, Any]:
    engine = create_engine(get_settings().database_url, isolation_level="REPEATABLE READ")
    okx = OkxProvider()
    archive = {}
    try:
        with Session(engine) as session:
            session.execute(text("SET TRANSACTION READ ONLY"))
            for symbol in require_symbols(session, spec):
                name = symbol.symbol
                print(f"Freezing OKX {name} candles and funding", flush=True)
                series = {}
                for frame in spec.data_timeframes:
                    warm, _ = load_series(
                        session,
                        symbol,
                        frame,
                        load_start(spec, frame),
                        spec.start,
                        closed_by=spec.start,
                    )
                    bars = _closed_bars(okx, name, frame, spec.start, spec.end)
                    series[frame.value] = [asdict(bar) for bar in (*warm, *bars)]
                rates = _pages(
                    lambda cursor, name=name: okx.fetch_funding_rates(name, end=cursor, limit=100),
                    lambda rate: rate.funding_time,
                    spec.warmup_start,
                    spec.end + timedelta(milliseconds=1),
                )
                in_window = [rate for rate in rates if rate.funding_time >= spec.start]
                if not in_window or any(rate.realized_rate is None for rate in in_window):
                    raise ValueError(
                        f"{name} is missing realized OKX funding in the evaluation window"
                    )
                pinned = contracts["contracts"][name]
                _check_contract(okx, name, pinned)
                archive[name] = {
                    "symbol_id": symbol.id,
                    "series": series,
                    "funding_rates": [asdict(rate) for rate in rates],
                    "contract": pinned,
                }
    finally:
        okx.close()
        engine.dispose()
    return json_safe(
        {
            "spec": spec.to_dict(),
            "contracts": contracts,
            "market": archive,
            "retrieved_at": datetime.now(UTC),
        }
    )


def _series_info(frame: Timeframe, bars: Sequence[Bar]) -> SeriesInfo:
    digest = hashlib.sha256()
    for bar in bars:
        digest.update(bar_signature(bar))
    return SeriesInfo(
        frame,
        len(bars),
        bars[0].open_time,
        bars[-1].open_time,
        sum(
            (later.open_time - earlier.close_time) // frame.delta
            for earlier, later in pairwise(bars)
        ),
        digest.hexdigest(),
    )


def _market_sources(archive: dict[str, Any]) -> list[MarketSource]:
    sources = []
    for name, payload in sorted(archive["market"].items()):
        series = {
            Timeframe(frame): tuple(
                Bar(
                    **(
                        row
                        | {
                            key: datetime.fromisoformat(row[key])
                            for key in ("open_time", "close_time")
                        }
                    )
                )
                for row in bars
            )
            for frame, bars in payload["series"].items()
        }
        announced = tuple(
            (datetime.fromisoformat(row["funding_time"]), row["funding_rate"])
            for row in payload["funding_rates"]
        )
        settled = tuple(
            (moment, row["realized_rate"] if row["realized_rate"] is not None else rate)
            for (moment, rate), row in zip(announced, payload["funding_rates"], strict=True)
        )
        data = SymbolSource(
            name,
            payload["symbol_id"],
            series,
            {frame: _series_info(frame, bars) for frame, bars in series.items()},
            announced,
            content_hash(announced),
        )
        sources.append(
            MarketSource(data, ContractSpec(**payload["contract"]), settled, content_hash(settled))
        )
    return sources


def _check() -> None:
    """Local runs checkpoint per review rather than enforcing the background job wall timeout."""


def _run(
    archive: dict[str, Any],
    baseline: dict[str, Any],
    output: Path,
    *,
    minimum_closed: int = 0,
    on_ready: Callable[[], None] | None = None,
) -> dict[str, int | bool]:
    spec = spec_from_dict(archive["spec"])
    sources = _market_sources(archive)
    warnings = source_warnings(spec, sources)
    if warnings:
        raise ValueError("Frozen market quality check failed: " + " ".join(warnings))
    detected = [(source, *detect(spec, source, _check)) for source in sources]
    markets = {source.symbol: source.market(spec) for source in sources}
    signals = [signal for _, found, _ in detected for signal in found.signals]
    invalidations = [event for _, found, _ in detected for event in found.invalidations]
    rule = simulate(spec, markets, signals, invalidations)
    matured = [trade for trade in rule.trades if trade.exit_reason != ExitReason.END_OF_BACKTEST]
    progress: dict[str, int | bool] = {
        "candidate_setups": sum(len(valid_signals(found)) for _, found, _ in detected),
        "natural_rule_trades": len(matured),
        "report_complete": False,
    }
    if len(matured) < minimum_closed:
        return progress
    if on_ready is not None:
        on_ready()
    profiles, profile_rows = _candidates(get_settings(), (PIPELINE_MODEL,))
    if profile_rows != baseline["manifest"]["profiles"]:
        raise ValueError(
            "Use the exact 9B runtime/model and 8K profiles from the completed benchmark"
        )
    if not baseline["complete"] or content_hash(baseline["manifest"]) != baseline["plan_sha256"]:
        raise ValueError("The source benchmark plan is incomplete or changed")
    settings = profiles[PIPELINE_MODEL]
    prompts = load_prompts()
    if prompts.digest != baseline["manifest"]["prompt_digest"]:
        raise ValueError("The recorded benchmark used a different prompt bundle")
    reviewer = Reviewer(
        spec,
        Pipeline.MULTI_AGENT,
        _provider(settings),
        prompts,
        KnowledgeIndex(()),
        MemoryIndex(),
        {},
        LIMITS,
    )
    cases = []
    for source, found, series in detected:
        candidates = valid_signals(found)
        history = collect_history(spec, source, history_start(spec), _check)
        context = contexts(reviewer, source, found, series, candidates, history, _check)
        cases.extend(SnapshotCase(signal.setup.setup_id, context(signal)) for signal in candidates)
    cases.sort(key=lambda case: (case.context.as_of, case.key))
    if not cases:
        raise ValueError("No valid candidates in the frozen window")
    manifest = json_safe(
        {
            "spec": spec.to_dict(),
            "spec_fingerprint": spec.fingerprint(),
            "source_data_sha256": data_version(sources),
            "archive_sha256": content_hash(archive),
            "source": [source.to_dict() for source in sources],
            "prior_benchmark_sha256": baseline["plan_sha256"],
            "profile": profile_rows[0],
            "prompt_digest": prompts.digest,
            "tool_catalog": CATALOG_VERSION,
            "pipelines": [pipeline.value for pipeline in PIPELINES],
            "limits": asdict(LIMITS),
            "retrieval": {"knowledge": "empty for both", "memory": "empty for both"},
            "candidates": [
                {
                    "setup_id": case.key,
                    "symbol": case.context.signal.setup.symbol,
                    "as_of": case.context.as_of,
                    "snapshot_id": case.context.snapshot.snapshot_id,
                }
                for case in cases
            ],
        }
    )
    if minimum_closed:
        manifest["paired_trade_basis"] = "naturally_closed_rule_trades"
    digest = content_hash(manifest)
    if output.exists():
        report = _read(output)
        if report["plan_sha256"] != digest or content_hash(report["manifest"]) != digest:
            raise ValueError("Frozen inputs or review options differ from the existing checkpoint")
    else:
        report = {
            "manifest": manifest,
            "plan_sha256": digest,
            "complete": False,
            "reviews": {pipeline.value: {} for pipeline in PIPELINES},
        }
        _save(output, report)
    print(f"Frozen review plan {digest}. {len(cases)} valid candidates.", flush=True)
    if any(len(report["reviews"][pipeline.value]) < len(cases) for pipeline in PIPELINES):
        _cold_start(settings)
    for index, case in enumerate(cases, start=1):
        order = PIPELINES if index % 2 else PIPELINES[::-1]
        for pipeline in order:
            rows = report["reviews"][pipeline.value]
            if case.key in rows:
                continue
            events: list[dict[str, Any]] = []
            started = monotonic()
            review = review_setup(
                case.context,
                _provider(settings, events),
                prompts,
                run_id=run_id(digest, case.key, 1),
                pipeline=pipeline,
                limits=LIMITS,
            )
            row = record_result(
                case, review, repeat=1, elapsed_ms=(monotonic() - started) * 1000, events=events
            )
            rows[case.key] = row
            _save(output, report)
            print(
                f"{index}/{len(cases)} {pipeline.value} {row['outcome']} {row['reason']} "
                f"{row['elapsed_ms'] / 1000:.1f}s",
                flush=True,
            )
    if any(set(report["reviews"][p.value]) != {c.key for c in cases} for p in PIPELINES):
        raise ValueError("Review coverage differs from the frozen setup set")
    gates = {
        name: ReviewGate(
            name,
            {
                setup: SetupReview(row["is_usable"] and row["outcome"] == "approve", row["reason"])
                for setup, row in rows.items()
            },
        )
        for name, rows in report["reviews"].items()
    }
    results = {"rule": rule}
    results.update(
        (name, simulate(spec, markets, signals, invalidations, review_gate=gate))
        for name, gate in gates.items()
    )
    report["variants"] = {
        name: {
            "metrics": compute_metrics(
                result, initial_equity=spec.account.initial_equity, start=spec.start, end=spec.end
            ),
            "checksum": result_checksum(result),
            "decisions": result.decisions,
            "orders": result.orders,
            "trades": [asdict(trade) for trade in result.trades],
            "equity": [asdict(point) for point in result.equity],
        }
        for name, result in results.items()
    }
    reviewed_at = {case.key: case.context.as_of for case in cases}
    common = [
        ReviewedSetup(
            trade.setup_id,
            reviewed_at[trade.setup_id],
            trade.r_net,
            tuple(gates[p.value].approves(trade.setup_id) for p in PIPELINES),
        )
        for trade in (matured if minimum_closed else rule.trades)
        if all(
            report["reviews"][p.value].get(trade.setup_id, {}).get("is_usable") for p in PIPELINES
        )
    ]
    report["fixed_rule_trade_comparison"] = {
        "comparison": compare_trading(common, is_evidence=False),
        "pipelines": list(gates),
        "min_common_trades": MIN_SETUPS,
        "min_differences": MIN_DIFFERING,
        "sufficient_common_trades": len(common) >= MIN_SETUPS,
    }
    if minimum_closed:
        report["fixed_rule_trade_comparison"]["common_trades"] = len(common)
    report["review_summary"] = {}
    for name, rows in report["reviews"].items():
        summary = summarize_model(list(rows.values()), 0)
        del summary["behavior"]
        summary["outcomes"] = dict(Counter(row["outcome"] for row in rows.values()))
        report["review_summary"][name] = summary
    report["complete"] = True
    _save(output, report)
    print(
        json.dumps(
            {
                name: {
                    key: row["metrics"][key]
                    for key in ("trades", "total_return_pct", "total_r", "max_drawdown_pct")
                }
                for name, row in report["variants"].items()
            }
        ),
        flush=True,
    )
    return progress | {"common_trades": len(common), "report_complete": True}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--benchmark", required=True, type=Path)
    parser.add_argument("--contracts", required=True, type=Path)
    parser.add_argument("--market", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--start", required=True, type=datetime.fromisoformat)
    parser.add_argument("--end", required=True, type=datetime.fromisoformat)
    args = parser.parse_args()
    if args.start.tzinfo is None or args.end.tzinfo is None:
        parser.error("Pass timezone-aware timestamps")
    start, end = args.start.astimezone(UTC), args.end.astimezone(UTC)
    if start < DEVELOPMENT_END or end > datetime.now(UTC):
        parser.error("Use a closed window after the recorded project development period")
    baseline = _read(args.benchmark)
    spec = replace(spec_from_dict(baseline["manifest"]["historical"]["spec"]), start=start, end=end)
    if any(not frame.is_aligned(start) for frame in spec.data_timeframes):
        parser.error("Start must align with all strategy timeframes")
    for path in (args.market, args.output):
        path.parent.mkdir(parents=True, exist_ok=True)
    if args.market.exists():
        archive = _read(args.market)
    else:
        archive = _freeze_market(spec, _read(args.contracts))
        _save(args.market, archive)
    if spec.fingerprint() != spec_from_dict(archive["spec"]).fingerprint():
        raise ValueError("Frozen market was prepared for a different spec")
    _run(archive, baseline, args.output)


if __name__ == "__main__":
    main()
