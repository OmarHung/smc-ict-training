"""模型漂移要看的模型：固定的模型檔、訓練期的特徵，以及最近的特徵與分數。

只讀取，不改變模型、帳本與比較的結果。特徵由保存的 K 線重算，方法和訓練時相同。不需要 PyTorch。
"""

import hashlib
import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from functools import cached_property
from pathlib import Path
from typing import Any

import numpy as np

from app.modules.backtesting.signals import generate_signals
from app.modules.backtesting.simulator import preview_decision
from app.modules.backtesting.spec_io import spec_from_dict
from app.modules.decision.engine import Action
from app.modules.llm_evaluation.local_comparison import content_hash
from app.modules.monitoring.model_drift import Floats
from app.modules.pattern_net.dataset import CONTEXT
from app.modules.pattern_net_trade import forward_spec
from app.modules.pattern_net_trade.ledger import Trade, closed_in_order, decide
from app.modules.pattern_net_trade.signals import find_signals
from app.modules.pattern_study.path import resample
from app.modules.risk_management.contract import ContractSpec
from app.modules.smc.types import Bar
from app.schemas.model_drift import ModelPerformance
from app.services.research_data import PATH_TIMEFRAME

EXPERIMENTS = Path(__file__).resolve().parents[2] / "ml" / "experiments"
SCORE, PASSED = "score", "passed"
NET_TRAIN_START = datetime(2020, 3, 1, tzinfo=UTC)
NET_TRAIN_END = datetime(2026, 7, 1, tzinfo=UTC)
"""`PATTERN_NET_FORWARD.md`：訓練 2020-03～2026-06。"""
LEDGER_STALE = timedelta(days=11)

type Bases = Mapping[str, Sequence[Bar]]


class SourceError(Exception):
    """模型檔不見了，或內容和固定時不同。"""


@dataclass(frozen=True, slots=True, eq=False)
class Samples:
    """每列一個候選；`inputs` 與 `outputs` 的每個欄位長度都是 `len(time)`。"""

    time: Floats
    inputs: Mapping[str, Floats]
    outputs: Mapping[str, Floats]


def read_json(path: Path) -> Any:
    if not path.is_file():
        raise SourceError(f"找不到 {path.name}")
    return json.loads(path.read_text(encoding="utf-8"))


def digest(path: Path) -> str:
    if not path.is_file():
        raise SourceError(f"找不到 {path.name}")
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _check(path: Path, expected: str) -> None:
    if digest(path) != expected:
        raise SourceError(f"{path.name} 的內容和固定時不同")


@dataclass(frozen=True)
class FilterModel:
    """LightGBM 篩選模型：成交機率乘上成交後的淨 R。"""

    key: str
    name: str
    folder: Path
    window_weeks: int

    @property
    def manifest(self) -> Path:
        return self.folder / "model.json"

    @cached_property
    def frozen(self) -> dict[str, Any]:
        model: dict[str, Any] = read_json(self.manifest)
        if content_hash(model["plan"]) != model["plan_sha256"]:
            raise SourceError("model.json 的計畫和雜湊不符")
        for name, expected in model["weights"].items():
            _check(self.folder / f"{name}.txt", expected)
        return model

    def verify(self, now: datetime) -> list[str]:
        """檔案不對時拋出 `SourceError`；回傳其他要留意的問題。"""
        _ = self.frozen
        return []

    def _predict(self, matrix: Floats) -> Floats:
        from lightgbm import Booster

        parts = [
            Booster(model_file=str(self.folder / f"{name}.txt")).predict(matrix, num_threads=1)
            for name in ("fill", "net_r")
        ]
        return np.asarray(parts[0]) * np.asarray(parts[1])

    def _samples(self, rows: Sequence[tuple[datetime, Sequence[float | None]]]) -> Samples:
        names = self.frozen["plan"]["features"]
        matrix = np.array([row for _, row in rows], dtype=np.float64).reshape(-1, len(names))
        scores = self._predict(matrix) if len(matrix) else np.empty(0)
        passed = (scores >= self.frozen["plan"]["threshold"]).astype(np.float64)
        return Samples(
            np.array([moment.timestamp() for moment, _ in rows], dtype=np.float64),
            {name: matrix[:, index] for index, name in enumerate(names)},
            {SCORE: scores, PASSED: passed},
        )

    def training(self, bases: Bases) -> Samples:
        """實際拿去訓練的那些候選。"""
        path = self.folder / "development.json"
        _check(path, self.frozen["development_sha256"])
        rows = [row for row in read_json(path)["rows"] if row["split"] == "train"]
        return self._samples(
            [(datetime.fromisoformat(row["detected_at"]), row["features"]) for row in rows]
        )

    def recent(self, bases: Bases, start: datetime, end: datetime) -> Samples:
        """期間內通過原有規則的候選；還沒有結果的也算，因為只看特徵。"""
        plan = self.frozen["plan"]
        spec = replace(spec_from_dict(plan["development_spec"]), start=start, end=end)
        rows: list[tuple[datetime, Sequence[float | None]]] = []
        for symbol in spec.symbols:
            bars = [b for b in bases[symbol] if spec.warmup_start <= b.open_time < end]
            data = {
                frame: bars if frame is PATH_TIMEFRAME else resample(bars, frame)
                for frame in spec.engine_timeframes
            }
            contract = ContractSpec(**plan["contract_snapshot"]["contracts"][symbol])
            for signal in generate_signals(symbol, data, spec=spec).signals:
                if preview_decision(spec, contract, signal).action in (Action.BUY, Action.SELL):
                    values = signal.features or {}
                    row = [values.get(name) for name in plan["features"]]
                    rows.append((signal.setup.detected_at, row))
        return self._samples(rows)

    def performance(self) -> ModelPerformance | None:
        path = self.folder / "comparison.json"
        if not path.is_file():
            return None
        metrics = read_json(path)["variants"]["filtered"]["metrics"]
        return ModelPerformance(trades=metrics["trades"], total_r=metrics["total_r"], decision=None)


@dataclass(frozen=True)
class NetModel:
    """4H 神經網路。分數取自帳本；輸入只看模型的四個環境欄位，不看 K 線視窗。"""

    key: str
    name: str
    folder: Path
    window_weeks: int

    @property
    def manifest(self) -> Path:
        return self.folder / "manifest.json"

    @cached_property
    def frozen(self) -> dict[str, Any]:
        manifest: dict[str, Any] = read_json(self.manifest)
        if manifest["fingerprint"] != forward_spec.fingerprint():
            raise SourceError("規則和固定模型時不同")
        for name, expected in manifest["files"].items():
            _check(self.folder / name, expected)
        return manifest

    @property
    def ledger(self) -> Path:
        return self.folder / "ledger.json"

    def _trades(self) -> list[Trade]:
        return [Trade(**item) for item in read_json(self.ledger)]

    def verify(self, now: datetime) -> list[str]:
        _ = self.frozen
        if not self.ledger.is_file():
            return ["還沒有帳本：請執行 forward_pattern_net update"]
        updated = datetime.fromtimestamp(self.ledger.stat().st_mtime, UTC)
        if now - updated <= LEDGER_STALE:
            return []
        return [f"帳本從 {updated:%Y-%m-%d} 之後沒有更新：請執行 forward_pattern_net update"]

    def _inputs(self, bases: Bases, start: datetime, end: datetime) -> tuple[Floats, Floats]:
        found = [find_signals(base, start.timestamp(), end.timestamp()) for base in bases.values()]
        return (
            np.concatenate([item.opened_at for item in found]),
            np.concatenate([item.context for item in found]).astype(np.float64),
        )

    def training(self, bases: Bases) -> Samples:
        time, context = self._inputs(bases, NET_TRAIN_START, NET_TRAIN_END)
        return Samples(time, {name: context[:, i] for i, name in enumerate(CONTEXT)}, {})

    def recent(self, bases: Bases, start: datetime, end: datetime) -> Samples:
        """固定模型之後才算，之前的行情模型都看過了。"""
        begin = max(start, datetime.fromtimestamp(self.frozen["started_at"], UTC))
        if begin >= end:
            time, context = np.empty(0), np.empty((0, len(CONTEXT)))
        else:
            time, context = self._inputs(bases, begin, end)
        passed = [
            float(trade.is_high)
            for trade in (self._trades() if self.ledger.is_file() else [])
            if begin.timestamp() < trade.opened_at < end.timestamp()
        ]
        return Samples(
            time,
            {name: context[:, i] for i, name in enumerate(CONTEXT)},
            {PASSED: np.array(passed, dtype=np.float64)},
        )

    def performance(self) -> ModelPerformance | None:
        if not self.ledger.is_file():
            return None
        trades = self._trades()
        high = closed_in_order(trades, is_high=True)
        return ModelPerformance(
            trades=len(high),
            total_r=sum(trade.net_r or 0.0 for trade in high),
            decision=decide(trades, forward_spec.RULE).value,
        )


type Model = FilterModel | NetModel


def all_models(root: Path = EXPERIMENTS) -> tuple[Model, ...]:
    return (
        FilterModel("ob_retest_1h", "1H OB 篩選", root / "ob_retest_filter" / "1.0.0", 26),
        FilterModel(
            "sweep_mss_fvg_15m", "15m FVG 篩選", root / "sweep_mss_fvg_filter" / "1.0.0", 52
        ),
        NetModel(
            "pattern_net_4h",
            "4H 神經網路",
            root / "pattern_net_forward" / forward_spec.VERSION,
            52,
        ),
    )
