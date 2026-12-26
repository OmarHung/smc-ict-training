"""回測的執行（在 worker 內以同步方式進行）。

一次回測 = 一份固定的設定 + 資料庫裡已收盤的市場資料。流程：

1. 還原設定（建立時就完整存下來），確認它與識別碼相符。
2. 讀取：每個商品的 K 線、資金費率與合約規格；設定裡有模型的話，載入並確認它可以用在這次回測上。
3. 偵測：每個商品執行規則引擎，得到 Setup（訊號）與之後才發生的失效事件。所有策略共用這一份。
4. 模擬：先跑純規則的基準，再對每一個模型、每一份 LLM 審查各跑一次——唯一的差別是多一道關卡。
   LLM 審查是重播先前錄好的紀錄，不會呼叫 LLM。
5. 儲存：每個策略的績效報告、逐筆交易、權益曲線、分組績效，以及與基準的比較。

每進入一個階段就先 commit 階段名稱，讓進度查得到（那個時刻還沒有寫入任何結果）；
第 5 步寫入的內容則和「工作成功」一起 commit——回測失敗就不會留下任何結果。

同一份設定加上同一批資料，每個策略的結果雜湊（`backtest_results.checksum`）必須相同。

執行的流程（同時只有一個執行者、失敗與中斷如實標記）見 `job_runner.py`。
"""

import logging
import time
import uuid
from collections.abc import Callable, Sequence

from sqlalchemy.orm import Session

from app.models import BacktestJob
from app.modules.backtesting.config import BacktestSpec
from app.modules.backtesting.report import compare_with_baseline
from app.modules.backtesting.signals import SymbolSignals, generate_signals
from app.modules.backtesting.simulator import SimulationResult, SymbolMarket, simulate
from app.modules.backtesting.spec_io import spec_from_dict
from app.modules.backtesting.types import Invalidation, Signal
from app.services.backtest_jobs import (
    BACKTEST_JOB,
    BASELINE_VARIANT,
    BacktestJobError,
    cost_problem,
)
from app.services.backtest_model_rules import ModelFilterError
from app.services.backtest_models import LoadedModel, load_models, score_signals
from app.services.backtest_source import (
    BacktestSourceError,
    MarketSource,
    data_version,
    load_market_source,
    require_bar_budget,
    require_symbols,
    source_summary,
    source_warnings,
)
from app.services.backtest_store import BASELINE_LABEL, Variant, store_results
from app.services.job_runner import run_job
from app.services.review_replay import LoadedReview, ReviewReplayError, load_reviews

logger = logging.getLogger(__name__)

STAGE_LOADING = "loading"
STAGE_DETECTING = "detecting"
STAGE_SIMULATING = "simulating"
STAGE_SAVING = "saving"
STOPPED_BY_WORKER_MESSAGE = (
    "回測超過時間上限，已被 worker 停止，沒有留下任何結果。"
    "請縮小時間範圍、減少商品，或改用較大的撮合時間框架後重新執行"
)


def run_backtest(
    session: Session,
    job_id: uuid.UUID,
    *,
    max_bars: int,
    time_limit_seconds: float | None = None,
    stop_errors: tuple[type[Exception], ...] = (),
) -> BacktestJob:
    """執行回測。失敗時把狀態與錯誤訊息寫回，再把例外往上拋。

    已經結束的工作（成功或失敗）不會因為又收到一則訊息就重跑。
    `stop_errors`：執行環境用來表示「時間到了」的例外（例如 Celery 的軟性時間上限）。
    回測自己的時間檢查在逐根處理與各階段之間進行；卡在其他地方而被執行環境停下來時，
    同樣留下清楚的失敗訊息，而不是停在 running。
    """

    def execute(job: BacktestJob, started: float) -> None:
        try:
            _execute(session, job, max_bars, started, time_limit_seconds)
        except stop_errors as exc:
            raise BacktestJobError(STOPPED_BY_WORKER_MESSAGE) from exc

    return run_job(session, BACKTEST_JOB, job_id, execute)


def _restore_spec(job: BacktestJob) -> BacktestSpec:
    try:
        spec = spec_from_dict(job.spec)
    except ValueError as exc:
        raise BacktestJobError(f"這個工作儲存的回測設定無法使用：{exc}") from exc
    if spec.fingerprint() != job.spec_fingerprint:
        # 設定在建立之後被改過或損毀：跑出來的就不再是這個識別碼所代表的回測
        raise BacktestJobError("這個工作儲存的回測設定與它的識別碼不符，無法確定原本的設定")
    problem = cost_problem(spec)
    if problem:
        raise BacktestJobError(problem)
    return spec


def _check_deadline(started: float, limit: float | None) -> None:
    if limit is not None and time.monotonic() - started >= limit:
        raise BacktestJobError(
            f"回測超過時間上限（{limit:g} 秒）已停止，沒有留下任何結果。"
            "請縮小時間範圍、減少商品，或改用較大的撮合時間框架後重新執行"
        )


def _load(
    session: Session, spec: BacktestSpec, max_bars: int, check: Callable[[], None]
) -> tuple[list[MarketSource], tuple[LoadedModel, ...], tuple[LoadedReview, ...]]:
    try:
        symbols = require_symbols(session, spec)
        require_bar_budget(session, spec, symbols, max_bars)
        # 先確認模型可以用：不行的話，不需要先花時間讀市場資料
        models = load_models(session, spec)
        reviews = load_reviews(session, spec)
        sources: list[MarketSource] = []
        for symbol in symbols:
            check()
            sources.append(load_market_source(session, spec, symbol))
        version = data_version(sources)
        for review in reviews:
            review.require_same_data(version)
    except (BacktestSourceError, ModelFilterError, ReviewReplayError) as exc:
        raise BacktestJobError(str(exc)) from exc
    return sources, models, reviews


def _detect(
    spec: BacktestSpec, sources: Sequence[MarketSource], check: Callable[[], None]
) -> list[SymbolSignals]:
    engine_timeframes = {*spec.engine_timeframes, spec.regime.timeframe}
    detected: list[SymbolSignals] = []
    for source in sources:
        check()
        series = {
            timeframe: bars
            for timeframe, bars in source.data.series.items()
            if timeframe in engine_timeframes
        }
        detected.append(
            generate_signals(
                source.symbol, series, spec=spec, funding=source.data.funding, tick=check
            )
        )
    return detected


def _ai_variant(
    spec: BacktestSpec,
    markets: dict[str, SymbolMarket],
    signals: Sequence[Signal],
    invalidations: Sequence[Invalidation],
    baseline: SimulationResult,
    model: LoadedModel,
    check: Callable[[], None],
) -> Variant:
    try:
        model_filter, notes = score_signals(model, signals)
    except ModelFilterError as exc:
        raise BacktestJobError(str(exc)) from exc
    result = simulate(spec, markets, signals, invalidations, model_filter=model_filter, tick=check)
    return Variant(
        key=model.variant,
        label=model.label,
        result=result,
        model_id=model.model_id,
        threshold=model.filter.threshold,
        comparison=compare_with_baseline(
            baseline,
            result,
            approves=model_filter.approves,
            out_of_sample_from=model.out_of_sample_from,
            in_sample_from=model.in_sample_from,
        ),
        warnings=(*model.warnings, *notes),
    )


def _llm_variant(
    spec: BacktestSpec,
    markets: dict[str, SymbolMarket],
    signals: Sequence[Signal],
    invalidations: Sequence[Invalidation],
    baseline: SimulationResult,
    review: LoadedReview,
    check: Callable[[], None],
) -> Variant:
    result = simulate(spec, markets, signals, invalidations, review_gate=review.gate, tick=check)
    return Variant(
        key=review.variant,
        label=review.label,
        result=result,
        review_set_id=review.review_set_id,
        comparison=compare_with_baseline(
            baseline,
            result,
            approves=review.gate.approves,
            out_of_sample_from=review.out_of_sample_from,
        ),
        warnings=review.warnings,
    )


def _execute(
    session: Session,
    job: BacktestJob,
    max_bars: int,
    started: float,
    time_limit_seconds: float | None,
) -> None:
    def check() -> None:
        _check_deadline(started, time_limit_seconds)

    def enter(stage: str) -> None:
        check()
        job.stage = stage
        session.commit()  # 進入每個階段時都還沒有寫入任何結果：先 commit，進度才查得到

    spec = _restore_spec(job)

    enter(STAGE_LOADING)
    sources, models, reviews = _load(session, spec, max_bars, check)

    enter(STAGE_DETECTING)
    detected = _detect(spec, sources, check)
    signals = [signal for item in detected for signal in item.signals]
    invalidations = [event for item in detected for event in item.invalidations]

    enter(STAGE_SIMULATING)
    markets = {source.symbol: source.market(spec) for source in sources}
    baseline = simulate(spec, markets, signals, invalidations, tick=check)
    variants = [Variant(key=BASELINE_VARIANT, label=BASELINE_LABEL, result=baseline)]
    for model in models:
        check()
        variants.append(_ai_variant(spec, markets, signals, invalidations, baseline, model, check))
    for review in reviews:
        check()
        variants.append(
            _llm_variant(spec, markets, signals, invalidations, baseline, review, check)
        )

    enter(STAGE_SAVING)
    setups = {signal.setup.setup_id: signal.setup for signal in signals}
    records = store_results(session, job, spec, variants, setups)
    summary = source_summary(spec, sources)
    summary["bars_processed"] = {
        item.symbol: {timeframe.value: count for timeframe, count in item.bars_processed.items()}
        for item in detected
    }
    job.source_data = summary
    job.source_data_version = data_version(sources)
    job.warnings = source_warnings(spec, sources)
    logger.info(
        "回測完成 job=%s signals=%d variants=%d baseline_trades=%d checksum=%s",
        job.id,
        len(signals),
        len(records),
        len(baseline.trades),
        records[0].checksum[:16],
    )
