"""Append closed OKX data and run the pinned 9B comparison after the sample gate."""

import argparse
from dataclasses import asdict, replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx

from app.adapters.exchanges.okx import OkxProvider
from app.core.jsonable import json_safe
from app.core.timeframes import Timeframe
from app.modules.backtesting.spec_io import spec_from_dict
from app.modules.llm_evaluation.comparison import MIN_SETUPS
from app.modules.llm_evaluation.local_comparison import content_hash
from app.services.backtest_source import source_warnings
from scripts.backtest_local_decision import (
    DEVELOPMENT_END,
    _check_contract,
    _closed_bars,
    _market_sources,
    _pages,
    _read,
    _run,
)
from scripts.compare_local_models import _save


def _extend(archive: dict[str, Any], end: datetime) -> dict[str, Any]:
    prior = spec_from_dict(archive["spec"])
    spec = replace(prior, end=end)
    okx = OkxProvider()
    market = {}
    try:
        for name, old in archive["market"].items():
            _check_contract(okx, name, old["contract"])
            series = {}
            for frame in spec.data_timeframes:
                bars = _closed_bars(okx, name, frame, frame.floor(prior.end), end)
                series[frame.value] = old["series"][frame.value] + [asdict(bar) for bar in bars]

            def funding(cursor: datetime, symbol: str = name):
                return okx.fetch_funding_rates(symbol, end=cursor, limit=100)

            # Repoll from the last collected settlement. A settlement published late must
            # be seen on the next run even if its timestamp precedes the last candle cutoff.
            old_rates = old["funding_rates"]
            last = datetime.fromisoformat(old_rates[-1]["funding_time"])
            rates = _pages(
                funding, lambda rate: rate.funding_time, last, end + timedelta(milliseconds=1)
            )
            if not rates or json_safe(asdict(rates[0])) != old_rates[-1]:
                raise ValueError(f"{name} OKX funding does not overlap the last saved settlement")
            if any(rate.realized_rate is None for rate in rates):
                raise ValueError(f"{name} has unsettled funding through the requested cutoff")
            market[name] = old | {
                "series": series,
                "funding_rates": old_rates + [asdict(rate) for rate in rates[1:]],
            }
    finally:
        okx.close()
    updated = json_safe(
        archive | {"spec": spec.to_dict(), "market": market, "retrieved_at": datetime.now(UTC)}
    )
    warnings = source_warnings(spec, _market_sources(updated))
    if warnings:
        raise ValueError("Appended market quality check failed: " + " ".join(warnings))
    return updated


def _update(seed: dict, baseline: dict, work: Path, end: datetime) -> None:
    work.mkdir(parents=True, exist_ok=True)
    archive_path = work / "market.json"
    status_path = work / "status.json"
    plan = {"seed_sha256": content_hash(seed), "benchmark_sha256": baseline["plan_sha256"]}
    status = _read(status_path) if status_path.exists() else {"plan": plan}
    if status["plan"] != plan:
        raise ValueError("The follow-up uses a different seed archive or benchmark")
    archive = _read(archive_path) if archive_path.exists() else seed
    spec = spec_from_dict(archive["spec"])
    seed_spec = spec_from_dict(seed["spec"])
    if spec.start != DEVELOPMENT_END or replace(spec, end=seed_spec.end) != seed_spec:
        raise ValueError("The expanded run must preserve the initial holdout and its rules")
    if status.get("end") == spec.end.isoformat() and status["archive_sha256"] != content_hash(
        archive
    ):
        raise ValueError("The collected market differs from the saved status")
    if status.get("done"):
        print(f"Already complete. See {status['report']}", flush=True)
        return

    def report_for(cutoff: datetime) -> Path:
        return work / f"comparison-{cutoff:%Y%m%dT%H%MZ}.json"

    previously_attempted = status.get("last_attempt_rule_trades", 0)
    report = report_for(spec.end)
    if report.with_suffix(".ready.json").exists() and status.get("report") != report.name:
        # Resume a stopped comparison before advancing its market cutoff.
        end = spec.end
    if end > spec.end:
        archive = _extend(archive, end)
        _save(archive_path, archive)
        spec = spec_from_dict(archive["spec"])
        report = report_for(spec.end)
    if status.get("end") == spec.end.isoformat():
        print(f"Already counted through {spec.end.isoformat()}", flush=True)
        return

    def mark_ready() -> None:
        _save(report.with_suffix(".ready.json"), {"archive_sha256": content_hash(archive)})

    ready_path = report.with_suffix(".ready.json")
    if ready_path.exists() and _read(ready_path)["archive_sha256"] != content_hash(archive):
        raise ValueError("The market changed after passing the sample gate")
    progress = _run(
        archive,
        baseline,
        report,
        minimum_closed=max(MIN_SETUPS, previously_attempted + 1),
        on_ready=mark_ready,
    )
    if progress["report_complete"]:
        previously_attempted = progress["natural_rule_trades"]
        status["report"] = report.name
    status = (
        status
        | progress
        | {
            "archive_sha256": content_hash(archive),
            "start": spec.start.isoformat(),
            "end": spec.end.isoformat(),
            "updated_at": datetime.now(UTC).isoformat(),
            "last_attempt_rule_trades": previously_attempted,
            "target_common_trades": MIN_SETUPS,
            "done": progress.get("common_trades", 0) >= MIN_SETUPS,
        }
    )
    _save(status_path, status)
    print(
        f"Through {status['end']}: {progress['natural_rule_trades']} naturally closed rule trades; "
        f"{status.get('common_trades', 0)}/{MIN_SETUPS} trades with paired usable reviews.",
        flush=True,
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--benchmark", required=True, type=Path)
    parser.add_argument("--seed", required=True, type=Path)
    parser.add_argument("--work", required=True, type=Path)
    args = parser.parse_args()
    # Give the exchange time to publish the final candle and funding records.
    end = Timeframe.M15.floor(datetime.now(UTC) - timedelta(minutes=30))
    baseline = _read(args.benchmark)
    if not baseline["complete"] or content_hash(baseline["manifest"]) != baseline["plan_sha256"]:
        raise ValueError("The pinned benchmark plan is incomplete or changed")
    _update(_read(args.seed), baseline, args.work, end)


if __name__ == "__main__":
    try:
        main()
    except httpx.ConnectError:
        # The Windows launcher may start native Ollama on demand and resume this cutoff.
        raise SystemExit(42) from None
