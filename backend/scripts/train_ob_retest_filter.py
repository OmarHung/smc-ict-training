"""Train and replay a frozen Expected R filter for an existing Setup definition."""

import argparse
from bisect import bisect_left
from dataclasses import asdict, dataclass, replace
from datetime import UTC, datetime, timedelta
from pathlib import Path

import numpy as np

from app.core.jsonable import json_safe
from app.core.timeframes import Timeframe
from app.modules.backtesting.config import BacktestSpec, ExecutionConfig
from app.modules.backtesting.metrics import compute_metrics
from app.modules.backtesting.report import result_checksum
from app.modules.backtesting.signals import SymbolSignals, generate_signals
from app.modules.backtesting.simulator import (
    ModelFilter,
    SymbolMarket,
    preview_decision,
    simulate,
    simulate_session,
)
from app.modules.backtesting.types import ExitReason, Invalidation, Signal
from app.modules.decision.engine import Action
from app.modules.llm_evaluation.comparison import (
    MIN_DIFFERING,
    MIN_SETUPS,
    ReviewedSetup,
    compare_trading,
)
from app.modules.llm_evaluation.local_comparison import content_hash
from app.modules.pattern_study.path import resample
from app.modules.research.catalog import DEVELOPMENT
from app.modules.risk_management.contract import ContractSpec
from app.modules.setups.definition_io import builtin_definitions
from app.modules.smc.types import Bar
from app.modules.training.algorithms import build_classifier, build_regressor, fit
from app.modules.training.spec import Algorithm, CalibrationMethod, TrainingSpec, TrainingTask
from app.services.backtest_source import data_version, source_warnings
from app.services.research_data import load_development
from scripts.accumulate_local_decision import _extend
from scripts.backtest_local_decision import _market_sources, _read
from scripts.compare_local_models import _save
from scripts.train_pattern_detector import file_digest

ROOT = Path(__file__).resolve().parents[2]
SEED_MARKET = ROOT / "ml/experiments/local_llm/9b_oos_forward/market.json"
FRAME = Timeframe.M15
TRAIN_START = datetime(2020, 5, 1, tzinfo=UTC)
VALIDATION_START = datetime(2025, 1, 1, tzinfo=UTC)
OOS_START = DEVELOPMENT.end
THRESHOLD = 0.0
PARAMS = {"n_estimators": 80, "max_depth": 2, "num_leaves": 4, "min_child_samples": 25}
COMMON_SETUP_FEATURES = (
    "is_long",
    "entry_distance_atr",
    "entry_zone_size_atr",
    "risk_atr",
    "risk_pct",
)
COMMON_MARKET_FEATURES = (
    "ret_5",
    "ret_20",
    "atr_pct",
    "volatility_20",
    "displacement_strength",
)


@dataclass(frozen=True, slots=True)
class FilterStudy:
    definition: str
    output: Path
    gate_name: str
    features: tuple[str, ...]


OB_RETEST = FilterStudy(
    "order_block_retest_1h",
    ROOT / "ml/experiments/ob_retest_filter/1.0.0",
    "ob_retest_expected_r",
    (
        *COMMON_SETUP_FEATURES,
        "cond_ob_with_fvg",
        "cond_ob_external",
        "cond_ob_from_choch",
        "cond_after_sweep",
        *COMMON_MARKET_FEATURES,
    ),
)
SWEEP_MSS_FVG = FilterStudy(
    "sweep_mss_fvg_15m",
    ROOT / "ml/experiments/sweep_mss_fvg_filter/1.0.0",
    "sweep_mss_fvg_expected_r",
    (
        *COMMON_SETUP_FEATURES,
        "cond_fvg_with_displacement",
        "cond_swept_major_liquidity",
        "cond_favourable_price_zone",
        "cond_in_session",
        *COMMON_MARKET_FEATURES,
    ),
)
STUDIES = {study.definition: study for study in (OB_RETEST, SWEEP_MSS_FVG)}


def _spec(study: FilterStudy, start: datetime, end: datetime, *, funding: bool) -> BacktestSpec:
    return BacktestSpec(
        exchange="okx",
        symbols=tuple(symbol for symbol, _ in DEVELOPMENT.digests),
        start=start,
        end=end,
        definitions=(builtin_definitions()[study.definition],),
        warmup_days=45,
        execution=ExecutionConfig(timeframe=FRAME, apply_funding=funding),
    )


def _training_spec(task: TrainingTask) -> TrainingSpec:
    return TrainingSpec(task, Algorithm.LIGHTGBM, PARAMS, calibration=CalibrationMethod.NONE)


def _plan(contracts: dict, study: FilterStudy) -> dict:
    return json_safe(
        {
            "version": "1.0.0",
            "development_spec": _spec(study, TRAIN_START, OOS_START, funding=False).to_dict(),
            "oos_rules": _spec(
                study, OOS_START, OOS_START + timedelta(days=1), funding=True
            ).to_dict(),
            "sources": dict(DEVELOPMENT.digests),
            "contract_snapshot": contracts,
            "validation_start": VALIDATION_START,
            "features": study.features,
            "fill_fit": _training_spec(TrainingTask.CLASSIFICATION).to_dict(),
            "return_fit": _training_spec(TrainingTask.REGRESSION).to_dict(),
            "threshold": THRESHOLD,
            "validation_label": "individual mature orders, actual fill then net R",
        }
    )


def _features(signal: Signal, study: FilterStudy) -> list[float | None]:
    values = signal.features
    if values is None or any(name not in values for name in study.features):
        raise ValueError(f"Setup {signal.setup.setup_id} does not have all pinned features")
    return [values[name] for name in study.features]


@dataclass(frozen=True, slots=True)
class Label:
    maturity: datetime
    filled: bool
    net_r: float


def _label(
    spec: BacktestSpec,
    signal: Signal,
    invalidation: Invalidation | None,
    contract: ContractSpec,
    bars: list[Bar],
    opens: list[datetime],
) -> Label | None:
    setup = signal.setup
    decision = preview_decision(spec, contract, signal)
    if decision.action not in (Action.BUY, Action.SELL):
        return None
    start = setup.detected_at
    # Include the full possible fill/hold horizon, clipped at the development boundary.
    end = min(
        spec.end,
        setup.expires_at + (spec.execution.max_holding_bars + 1) * setup.timeframe.delta,
    )
    left, right = bisect_left(opens, start), bisect_left(opens, end)
    window = bars[left:right]
    if not window or len(window) != (end - start) // FRAME.delta:
        return None
    if any(bar.open_time != start + i * FRAME.delta for i, bar in enumerate(window)):
        return None
    revised = replace(spec, start=start, end=end)
    events = (invalidation,) if invalidation is not None and invalidation.at <= end else ()
    result = simulate_session(
        revised, {setup.symbol: SymbolMarket(contract, window)}, (signal,), events
    )
    if result.result.trades:
        (trade,) = result.result.trades
        if trade.exit_reason != ExitReason.END_OF_BACKTEST:
            return Label(trade.exit_time, True, trade.r_net)
    if result.pending_orders or result.open_positions or not result.order_events:
        return None
    last = result.order_events[-1]
    if last.outcome.value in {"filled", "partially_filled", "end_of_backtest"}:
        return None
    return Label(last.time, False, 0.0)


def _development(spec: BacktestSpec, contracts: dict, study: FilterStudy) -> list[dict]:
    rows = []
    for symbol, digest in DEVELOPMENT.digests:
        bars = load_development(ROOT / "data", symbol, digest)
        data = {
            frame: bars if frame is FRAME else resample(bars, frame)
            for frame in spec.engine_timeframes
        }
        found = generate_signals(symbol, data, spec=spec)
        invalidations = {event.setup_id: event for event in found.invalidations}
        contract = ContractSpec(**contracts["contracts"][symbol])
        opens = [bar.open_time for bar in bars]
        prior = len(rows)
        for signal in found.signals:
            setup = signal.setup
            outcome = _label(spec, signal, invalidations.get(setup.setup_id), contract, bars, opens)
            if outcome is None:
                continue
            if setup.detected_at < VALIDATION_START <= outcome.maturity:
                continue
            rows.append(
                {
                    "setup_id": setup.setup_id,
                    "symbol": symbol,
                    "detected_at": setup.detected_at,
                    "split": "train" if setup.detected_at < VALIDATION_START else "validation",
                    "features": _features(signal, study),
                    **asdict(outcome),
                }
            )
        print(f"{symbol}: {len(rows) - prior} mature isolated Setup labels", flush=True)
    return rows


def _fit(output: Path, contracts: dict, study: FilterStudy) -> None:
    prefix = output / "model.json"
    if prefix.exists():
        raise FileExistsError("Model already frozen for this version")
    plan = _plan(contracts, study)
    _save(output / "plan.json", plan)
    spec = _spec(study, TRAIN_START, OOS_START, funding=False)
    rows = _development(spec, contracts, study)
    _save(output / "development.json", {"plan_sha256": content_hash(plan), "rows": rows})
    train = [row for row in rows if row["split"] == "train"]
    x = np.array([row["features"] for row in train], dtype=np.float64)
    filled = np.array([row["filled"] for row in train], dtype=np.bool_)
    r = np.array([row["net_r"] for row in train], dtype=np.float64)
    if filled.sum() < 50 or (~filled).sum() < 50:
        raise ValueError("Insufficient mature fills or cancellations to fit the pinned model")
    fill_model = build_classifier(_training_spec(TrainingTask.CLASSIFICATION))
    return_model = build_regressor(_training_spec(TrainingTask.REGRESSION))
    fit(fill_model, x, filled, np.ones(len(x)))
    fit(return_model, x[filled], r[filled], np.ones(int(filled.sum())))
    model_files = {"fill": output / "fill.txt", "net_r": output / "net_r.txt"}
    for name, booster in (("fill", fill_model.booster_), ("net_r", return_model.booster_)):
        booster.save_model(str(model_files[name]))
    model = {
        "plan": plan,
        "plan_sha256": content_hash(plan),
        "trained_at": datetime.now(UTC),
        "weights": {name: file_digest(path) for name, path in model_files.items()},
        "development_sha256": file_digest(output / "development.json"),
    }
    valid = [row for row in rows if row["split"] == "validation"]
    model["development"] = {
        name: _summary(group) for name, group in (("train", train), ("validation", valid))
    }
    predictions = _predict(
        fill_model.booster_, return_model.booster_, [row["features"] for row in valid]
    )
    model["validation_at_fixed_gate"] = _summary(
        [row for row, value in zip(valid, predictions, strict=True) if value >= THRESHOLD]
    )
    _save(prefix, model)
    print(f"Frozen LightGBM models from {len(train)} Setup labels", flush=True)


def _summary(rows: list[dict]) -> dict:
    fills = [row["net_r"] for row in rows if row["filled"]]
    return {
        "setups": len(rows),
        "filled": len(fills),
        "net_r": sum(fills),
        "average_r_per_fill": sum(fills) / len(fills) if fills else None,
    }


def _predict(fill, net, features: list[list[float | None]]) -> np.ndarray:
    if not features:
        return np.array([], dtype=np.float64)
    matrix = np.array(features, dtype=np.float64)
    return np.asarray(fill.predict(matrix, num_threads=1) * net.predict(matrix, num_threads=1))


def _review_market(output: Path, seed: dict, end: datetime, study: FilterStudy) -> None:
    from lightgbm import Booster

    model = _read(output / "model.json")
    if model["plan"] != _plan(seed["contracts"], study) or model["plan_sha256"] != content_hash(
        model["plan"]
    ):
        raise ValueError("Market inputs no longer match the frozen model plan")
    boosters = {}
    for name, digest in model["weights"].items():
        path = output / f"{name}.txt"
        if file_digest(path) != digest:
            raise ValueError(f"{name} weights changed after training")
        boosters[name] = Booster(model_file=str(path))
    market_path = output / "market.json"
    archive = _read(market_path) if market_path.exists() else seed
    previous = datetime.fromisoformat(archive["spec"]["end"])
    if datetime.fromisoformat(archive["spec"]["start"]) != OOS_START:
        raise ValueError("Market archive must start at the frozen sample-out boundary")
    if end < previous:
        raise ValueError("Requested cutoff precedes the saved market archive")
    if end > previous:
        archive = _extend(archive, end)
    if not market_path.exists() or end > previous:
        _save(market_path, archive)
    end = datetime.fromisoformat(archive["spec"]["end"])
    spec = _spec(study, OOS_START, end, funding=True)
    sources = _market_sources(archive)
    warnings = source_warnings(spec, sources)
    if warnings:
        raise ValueError(" ".join(warnings))
    markets = {source.symbol: source.market(spec) for source in sources}
    found: list[SymbolSignals] = [
        generate_signals(source.symbol, source.data.series, spec=spec, funding=source.data.funding)
        for source in sources
    ]
    signals = [signal for item in found for signal in item.signals]
    invalidations = [event for item in found for event in item.invalidations]
    candidates = [
        signal
        for signal in signals
        if preview_decision(spec, markets[signal.setup.symbol].spec, signal).action
        in (Action.BUY, Action.SELL)
    ]
    probabilities = _predict(
        boosters["fill"], boosters["net_r"], [_features(s, study) for s in candidates]
    )
    scores = {
        signal.setup.setup_id: float(score)
        for signal, score in zip(candidates, probabilities, strict=True)
    }
    gate = ModelFilter(study.gate_name, THRESHOLD, scores)
    base = simulate(spec, markets, signals, invalidations)
    filtered = simulate(spec, markets, signals, invalidations, model_filter=gate)
    common = [
        ReviewedSetup(
            trade.setup_id, trade.detected_at, trade.r_net, (gate.approves(trade.setup_id),)
        )
        for trade in base.trades
        if trade.exit_reason != ExitReason.END_OF_BACKTEST and trade.setup_id in scores
    ]
    differing = sum(not row.approvals[0] for row in common)
    enough = len(common) >= MIN_SETUPS and differing >= MIN_DIFFERING
    frozen_at = datetime.fromisoformat(model["trained_at"])
    forward = [row for row in common if row.decided_at >= frozen_at]
    report = {
        "spec": spec.to_dict(),
        "model_frozen_at": model["trained_at"],
        "market_sha256": content_hash(archive),
        "source_data_version": data_version(sources),
        "model_sha256": file_digest(output / "model.json"),
        "candidates": [
            {
                "setup_id": s.setup.setup_id,
                "symbol": s.setup.symbol,
                "as_of": s.setup.detected_at,
                "direction": s.setup.direction,
                "expected_r": scores[s.setup.setup_id],
                "passes_gate": gate.approves(s.setup.setup_id),
            }
            for s in candidates
        ],
        "paired": {
            "naturally_closed_rule_trades": len(common),
            "differing": differing,
            "sufficient_sample": enough,
            "statistics": compare_trading(common, is_evidence=True),
        },
        "after_model_freeze": {
            "eligible_setups": sum(s.setup.detected_at >= frozen_at for s in candidates),
            "naturally_closed_rule_trades": len(forward),
            "differing": sum(not row.approvals[0] for row in forward),
        },
        "variants": {
            name: {
                "metrics": compute_metrics(
                    result,
                    initial_equity=spec.account.initial_equity,
                    start=spec.start,
                    end=spec.end,
                ),
                "decisions": result.decisions,
                "orders": result.orders,
                "checksum": result_checksum(result),
                "trades": [asdict(trade) for trade in result.trades],
            }
            for name, result in (("rule", base), ("filtered", filtered))
        },
    }
    _save(output / "comparison.json", report)
    print(
        f"Through {end.isoformat()}: {len(candidates)} candidates; "
        f"rule {len(base.trades)} trades, filter {len(filtered.trades)} trades; "
        f"{len(common)} naturally closed rule trades",
        flush=True,
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("train", "compare"))
    parser.add_argument("--setup", choices=STUDIES, default=OB_RETEST.definition)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--seed-market", type=Path, default=SEED_MARKET)
    parser.add_argument(
        "--end", type=datetime.fromisoformat, help="Replay an exact closed UTC cutoff"
    )
    parser.add_argument(
        "--until", type=datetime.fromisoformat, help="Extend on available data up to this cutoff"
    )
    args = parser.parse_args()
    study = STUDIES[args.setup]
    output = args.output or study.output
    output.mkdir(parents=True, exist_ok=True)
    seed = _read(args.seed_market)
    if args.action == "train":
        _fit(output, seed["contracts"], study)
    else:
        now = datetime.now(UTC)
        if args.end and args.until:
            parser.error("Use either an exact end or a cap for ongoing collection")
        boundary = args.end or args.until
        if boundary and (
            boundary.utcoffset() is None or not FRAME.is_aligned(boundary) or boundary <= OOS_START
        ):
            parser.error("The cutoff must be timezone-aware, aligned and after the sample start")
        if args.end is not None:
            if args.end > FRAME.floor(now):
                parser.error("An exact cutoff must already be closed")
            end = args.end
        else:
            archive_path = output / "market.json"
            archive = _read(archive_path) if archive_path.exists() else seed
            previous = datetime.fromisoformat(archive["spec"]["end"])
            end = max(previous, FRAME.floor(now - timedelta(minutes=30)))
            if args.until:
                end = min(end, args.until)
        _review_market(output, seed, end, study)


if __name__ == "__main__":
    main()
