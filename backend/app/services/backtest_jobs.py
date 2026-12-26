"""回測工作：建立，以及它的各種錯誤。

API 與 worker 都會用到這個模組，所以這裡不載入任何模型或數值運算用的重量級套件。
"""

import re
import uuid

from sqlalchemy.orm import Session

from app.core.jobs import JobStatus
from app.models import BacktestJob
from app.modules.backtesting.config import BACKTEST_VERSION, BacktestSpec
from app.services.job_runner import JobKind, fail_interrupted_jobs

RUN_BACKTEST_TASK = "backtesting.run"
BASELINE_VARIANT = "rule"
"""純規則策略在 `backtest_results.variant` 裡的名稱；每個回測一定有這一筆。"""
BACKTEST_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,63}")
INTERRUPTED_MESSAGE = "執行中斷：worker 在回測完成前停止，沒有留下任何結果。請重新執行這次回測"


class BacktestJobError(Exception):
    """可以直接告訴使用者的回測錯誤（訊息不含內部細節）。"""


class BacktestJobNotFoundError(LookupError):
    pass


class BacktestAlreadyRunningError(RuntimeError):
    """同一個回測工作正由另一個執行者執行中。"""


BACKTEST_JOB = JobKind(
    model=BacktestJob,
    noun="回測",
    user_error=BacktestJobError,
    not_found=BacktestJobNotFoundError,
    already_running=BacktestAlreadyRunningError,
    interrupted_message=INTERRUPTED_MESSAGE,
)


def cost_problem(spec: BacktestSpec) -> str | None:
    """回測一定要包含手續費與滑價；設定裡把它們關掉時回傳原因，否則是 `None`。

    停損與到期出場一律是吃單成交，所以吃單的手續費與滑價（含點差）不可以是 0。
    掛單的手續費可以是 0（交易所確實有這樣的費率）。
    """
    execution = spec.execution
    if execution.taker_fee_pct <= 0:
        return "execution.taker_fee_pct 必須大於 0：回測必須包含手續費"
    if execution.taker_slip <= 0:
        return "execution.slippage_pct 與 spread_pct 不可以都是 0：回測必須包含滑價"
    return None


def create_backtest_job(
    session: Session, *, name: str, spec: BacktestSpec, requested_by: str
) -> BacktestJob:
    """建立一個待執行的回測。設定在這裡就完整存下來，執行時用的是這一份。"""
    if BACKTEST_NAME.fullmatch(name) is None:
        raise ValueError(
            "回測名稱只能用英數字、底線、點、連字號（開頭必須是英數字），最多 64 個字元"
        )
    problem = cost_problem(spec)
    if problem:
        raise ValueError(problem)
    job = BacktestJob(
        id=uuid.uuid4(),
        status=JobStatus.PENDING.value,
        name=name,
        spec=spec.to_dict(),
        spec_fingerprint=spec.fingerprint(),
        backtest_version=BACKTEST_VERSION,
        exchange=spec.exchange,
        symbols=list(spec.symbols),
        range_start=spec.start,
        range_end=spec.end,
        attempts=0,
        requested_by=requested_by,
    )
    session.add(job)
    session.flush()
    return job


def fail_interrupted_backtests(session: Session) -> list[uuid.UUID]:
    """把「狀態是 running、卻沒有任何執行者」的回測標成失敗；回傳被標記的工作。"""
    return fail_interrupted_jobs(session, BACKTEST_JOB)
