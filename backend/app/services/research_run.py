"""研究工作的執行（在 worker 內以同步方式進行）。

實驗只讀開發資料；封存資料只有 `run_holdout` 會讀，而它需要一筆已經寫進資料庫的開封紀錄。
"""

import uuid
from collections.abc import Callable
from functools import cache
from pathlib import Path
from typing import Any

from sqlalchemy.orm import Session

from app.core.jsonable import json_safe
from app.core.timeframes import Timeframe
from app.models import ResearchExperiment, ResearchHoldoutRun
from app.modules.research.catalog import DEVELOPMENT, HOLDOUT, PATTERNS, POLICY, DataWindow
from app.modules.research.conditions import parse_variant
from app.modules.research.evaluation import Verdict, judge_development, judge_holdout, measure
from app.modules.research.observations import Observation, observe
from app.modules.smc.types import Bar
from app.services.job_runner import run_job
from app.services.research_data import ResearchDataError, load_development, load_holdout
from app.services.research_jobs import (
    EXPERIMENT_JOB,
    HOLDOUT_JOB,
    ResearchJobError,
    current_plan,
)

type Loader = Callable[[Path, str, str], list[Bar]]
type StopErrors = tuple[type[Exception], ...]
STOPPED_MESSAGE = "超過時間上限，先停下來。登記的內容沒有改變，請重試"


def _require_same_plan(plan: dict[str, Any], window: DataWindow) -> None:
    if plan != current_plan(window):
        raise ResearchJobError("規則、標準或資料在登記之後改變了，不能執行；請登記新的實驗")


def _observations(
    data_dir: Path, window: DataWindow, load: Loader, pattern: str, timeframe: str
) -> list[Observation]:
    """所有商品合在一起；同一段時間的不同商品屬於同一個重抽區塊。"""
    return [
        item
        for symbol, digest in window.digests
        for item in observe(
            load(data_dir, symbol, digest),
            Timeframe(timeframe),
            PATTERNS[pattern],
            window.start,
            window.end,
        )
    ]


def _guarded(execute: Callable[[], None], stop_errors: StopErrors) -> None:
    try:
        execute()
    except ResearchDataError as exc:
        raise ResearchJobError(str(exc)) from exc
    except stop_errors as exc:
        raise ResearchJobError(STOPPED_MESSAGE) from exc


def run_experiment(
    session: Session, experiment_id: uuid.UUID, *, data_dir: Path, stop_errors: StopErrors = ()
) -> ResearchExperiment:
    def execute(record: ResearchExperiment, started: float) -> None:
        _guarded(lambda: _evaluate(record, data_dir), stop_errors)

    return run_job(session, EXPERIMENT_JOB, experiment_id, execute)


def _evaluate(record: ResearchExperiment, data_dir: Path) -> None:
    _require_same_plan(record.plan, DEVELOPMENT)
    observations = _observations(
        data_dir, DEVELOPMENT, load_development, record.pattern, record.timeframe
    )
    measured = [measure(observations, parse_variant(item)) for item in record.variants]
    results = judge_development(measured, POLICY)
    record.results = json_safe(results)
    record.candidate_count = sum(item["verdict"] == Verdict.CANDIDATE.value for item in results)


def run_holdout(
    session: Session, run_id: uuid.UUID, *, data_dir: Path, stop_errors: StopErrors = ()
) -> ResearchHoldoutRun:
    def execute(record: ResearchHoldoutRun, started: float) -> None:
        _guarded(lambda: _examine(record, data_dir), stop_errors)

    return run_job(session, HOLDOUT_JOB, run_id, execute)


def _examine(record: ResearchHoldoutRun, data_dir: Path) -> None:
    _require_same_plan(record.plan, HOLDOUT)

    @cache
    def read(pattern: str, timeframe: str) -> list[Observation]:
        return _observations(data_dir, HOLDOUT, load_holdout, pattern, timeframe)

    measured = [
        measure(read(item["pattern"], item["timeframe"]), parse_variant(item["conditions"]))
        for item in record.candidates
    ]
    record.results = json_safe(judge_holdout(measured, POLICY))
