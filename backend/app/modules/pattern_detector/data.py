"""Hourly OHLCV and causal labels at the close that confirms each new zone."""

import hashlib
import json
from collections.abc import Sequence
from datetime import UTC, datetime
from itertools import pairwise
from pathlib import Path

import numpy as np
from numpy.typing import NDArray

from app.core.timeframes import Timeframe
from app.modules.pattern_study.path import resample
from app.modules.research.catalog import DEVELOPMENT
from app.modules.smc.config import SmcConfig
from app.modules.smc.engine import SmcEngine
from app.modules.smc.types import Bar, Direction, EventType, Zone, ZoneKind
from app.services.research_data import load_development

VERSION = "1.0.0"
FRAME = Timeframe.H1
WINDOW = 128
TRAIN_END = datetime(2025, 1, 1, tzinfo=UTC)
VALIDATION_END = datetime(2026, 1, 1, tzinfo=UTC)
SPLITS = ("train", "validation", "test")
CHANNELS = ("open", "high", "low", "close", "volume")
SYMBOLS = tuple(symbol for symbol, _ in DEVELOPMENT.digests)
RULES = SmcConfig()
TARGETS = (
    (ZoneKind.FVG, Direction.BULLISH),
    (ZoneKind.FVG, Direction.BEARISH),
    (ZoneKind.ORDER_BLOCK, Direction.BULLISH),
    (ZoneKind.ORDER_BLOCK, Direction.BEARISH),
)
TARGET_NAMES = tuple(f"{kind.value}_{direction.value}" for kind, direction in TARGETS)
TARGET_COLUMNS = {key: index for index, key in enumerate(TARGETS)}


def manifest() -> dict:
    return {
        "version": VERSION,
        "timeframe": FRAME.value,
        "window": WINDOW,
        "rule_warmup": RULES.history_size,
        "sources": dict(DEVELOPMENT.digests),
        "split_boundaries": [
            moment.isoformat()
            for moment in (DEVELOPMENT.start, TRAIN_END, VALIDATION_END, DEVELOPMENT.end)
        ],
        "channels": list(CHANNELS),
        "targets": list(TARGET_NAMES),
        "rules": RULES.to_dict(),
    }


def canonical_hash(payload: dict) -> str:
    return hashlib.sha256(json.dumps(payload, sort_keys=True, allow_nan=False).encode()).hexdigest()


def label_bars(bars: Sequence[Bar]) -> tuple[NDArray[np.bool_], NDArray[np.int64]]:
    labels = np.zeros((len(bars), len(TARGETS)), dtype=np.bool_)
    consecutive = np.empty(len(bars), dtype=np.int64)
    engine = SmcEngine(RULES)
    for index, bar in enumerate(bars):
        if index and bars[index - 1].close_time != bar.open_time:
            engine = SmcEngine(RULES)
        for event in engine.on_bar(bar):
            if event.type != EventType.ZONE_CREATED:
                continue
            zone = event.subject
            if not isinstance(zone, Zone):
                raise ValueError("Zone event has an invalid payload")
            column = TARGET_COLUMNS.get((zone.kind, zone.direction))
            if column is not None:
                if not (zone.created_at == event.confirmed_at == bar.close_time):
                    raise ValueError("A detection label must be written at its confirming close")
                labels[index, column] = True
        consecutive[index] = engine.bars_processed
    return labels, consecutive


def split_rows(open_times: NDArray[np.int64], consecutive: NDArray[np.int64]) -> dict[str, NDArray]:
    rows = np.arange(len(open_times), dtype=np.int64)
    rows = rows[consecutive >= max(RULES.history_size, WINDOW)]
    bounds = [
        int(t.timestamp()) for t in (DEVELOPMENT.start, TRAIN_END, VALIDATION_END, DEVELOPMENT.end)
    ]
    return {
        name: rows[(open_times[rows - WINDOW + 1] >= start) & (open_times[rows] < end)]
        for name, (start, end) in zip(SPLITS, pairwise(bounds), strict=True)
    }


def prepare(data_dir: Path) -> dict[str, NDArray]:
    raw_parts = []
    label_parts = []
    time_parts = []
    symbol_parts = []
    rows = {name: [] for name in SPLITS}
    offset = 0
    for symbol_index, (symbol, digest) in enumerate(DEVELOPMENT.digests):
        bars = resample(load_development(data_dir, symbol, digest), FRAME)
        labels, consecutive = label_bars(bars)
        raw = np.array(
            [[getattr(bar, attr) for attr in CHANNELS] for bar in bars], dtype=np.float64
        )
        times = np.array([int(bar.open_time.timestamp()) for bar in bars], dtype=np.int64)
        if not np.isfinite(raw).all() or np.any(raw[:, :4] <= 0) or np.any(raw[:, 4] < 0):
            raise ValueError(f"{symbol} contains invalid OHLCV")
        raw_parts.append(raw)
        time_parts.append(times)
        label_parts.append(labels)
        symbol_parts.append(np.full(len(bars), symbol_index, dtype=np.int8))
        for name, selected in split_rows(times, consecutive).items():
            rows[name].append(selected + offset)
        offset += len(bars)
        print(f"{symbol}: labeled {len(bars):,} closed hourly candles", flush=True)
    return {
        "ohlcv": np.concatenate(raw_parts),
        "opens": np.concatenate(time_parts),
        "symbols": np.concatenate(symbol_parts),
        "targets": np.concatenate(label_parts),
        **{name: np.concatenate(indices) for name, indices in rows.items()},
    }
