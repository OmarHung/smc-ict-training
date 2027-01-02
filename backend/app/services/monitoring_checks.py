"""監控的每一項檢查：從資料庫讀出現況，交給 `modules/monitoring` 判斷。只讀取，不改變任何資料。"""

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.timeframes import Timeframe
from app.models import (
    DatasetVersion,
    ModelChallenge,
    ModelRecord,
    ReviewSet,
    StrategyVersion,
    TradingAccount,
    TradingPosition,
    TradingSymbol,
)
from app.modules.monitoring.accounts import (
    ENDED_NOTICE,
    AccountState,
    account_findings,
    observation_finding,
)
from app.modules.monitoring.findings import CheckName, Finding
from app.modules.monitoring.market_feed import feed_findings, gap_finding, missing_opens
from app.modules.monitoring.model_drift import retraining_finding
from app.modules.monitoring.pattern_health import (
    HealthStatus,
    baseline_of,
    stale_finding,
    worse_finding,
)
from app.modules.monitoring.performance import drawdown_finding, result_finding
from app.modules.paper_trading.strategy import session_spec
from app.repositories.market_data import candle_presence_stmt, find_symbol
from app.repositories.trading import ACTIVE_STATUSES
from app.services.model_drift import latest_report, report_findings
from app.services.paper_feed import feed_state
from app.services.paper_sessions import PaperStatus
from app.services.pattern_health import latest_results

GAP_WINDOW = timedelta(days=7)
"""往回看多久的 K 線有沒有缺漏。"""
MISSED_TICKS = 5
RETRAIN_AFTER = timedelta(days=90)
"""使用中的模型用的行情超過多久就提醒重新訓練；同一段時間內比較過就不提醒。"""


@dataclass(frozen=True, slots=True)
class CheckResult:
    subject_count: int
    findings: Sequence[Finding]


type Check = Callable[[Session, Settings, datetime], CheckResult]


def _account_state(row: TradingAccount) -> AccountState:
    return AccountState(
        account_id=str(row.id),
        name=row.name,
        status=row.status,
        stop_reason=row.stop_reason,
        created_at=row.created_at,
        last_tick_at=row.last_tick_at,
        stopped_at=row.stopped_at,
        consecutive_failures=row.consecutive_failures,
        error_message=row.error_message,
    )


def check_accounts(session: Session, settings: Settings, now: datetime) -> CheckResult:
    """進行中的帳戶，以及最近才結束的。"""
    stmt = select(TradingAccount).where(
        TradingAccount.status.in_(ACTIVE_STATUSES)
        | (TradingAccount.stopped_at >= now - ENDED_NOTICE)
    )
    rows = session.scalars(stmt).all()
    # 一輪本來就可能處理到時間上限，在那之前沒有更新是正常的
    max_silence = timedelta(
        seconds=settings.paper_tick_time_limit_seconds
        + MISSED_TICKS * settings.paper_tick_interval_seconds
    )
    findings = [
        finding
        for row in rows
        for finding in account_findings(_account_state(row), now=now, max_silence=max_silence)
    ]
    return CheckResult(len(rows), findings)


def _active_accounts(session: Session) -> list[tuple[TradingAccount, StrategyVersion]]:
    stmt = (
        select(TradingAccount, StrategyVersion)
        .join(StrategyVersion, StrategyVersion.id == TradingAccount.strategy_version_id)
        .where(TradingAccount.status.in_(ACTIVE_STATUSES))
        .order_by(TradingAccount.created_at, TradingAccount.id)
    )
    return [(account, version) for account, version in session.execute(stmt)]


def _needed_series(session: Session) -> Mapping[tuple[str, str], set[Timeframe]]:
    """進行中的帳戶用到哪些（交易所, 標的）的哪些時間框架。"""
    needed: dict[tuple[str, str], set[Timeframe]] = {}
    for account, version in _active_accounts(session):
        try:
            spec = session_spec(version.spec, start=account.started_at, end=account.expires_at)
        except ValueError:
            continue  # 設定已經無法使用：帳戶的下一次處理會失敗，由帳戶的檢查提醒
        for symbol in spec.symbols:
            key = (spec.exchange, symbol)
            needed[key] = needed.get(key, set()) | set(spec.data_timeframes)
    return needed


def _symbol_findings(
    session: Session, symbol: TradingSymbol, timeframes: Sequence[Timeframe], now: datetime
) -> list[Finding]:
    findings = [
        finding
        for feed in feed_state(session, [symbol], timeframes)
        for finding in feed_findings(feed, now=now)
    ]
    for timeframe in timeframes:
        stmt = candle_presence_stmt(symbol.id, timeframe, now - GAP_WINDOW, now)
        opens = [opened for opened, is_closed in session.execute(stmt) if is_closed]
        gap = gap_finding(symbol.symbol, timeframe, missing_opens(opens, timeframe.delta))
        if gap is not None:
            findings.append(gap)
    return findings


def check_market_feed(session: Session, settings: Settings, now: datetime) -> CheckResult:
    findings: list[Finding] = []
    count = 0
    for (exchange, name), timeframes in _needed_series(session).items():
        symbol = find_symbol(session, exchange, name)
        if symbol is None:
            continue  # 標的不見時帳戶的處理會失敗，由帳戶的檢查提醒
        ordered = sorted(timeframes, key=lambda item: item.seconds)
        count += len(ordered)
        findings.extend(_symbol_findings(session, symbol, ordered, now))
    return CheckResult(count, findings)


def check_performance(session: Session, settings: Settings, now: datetime) -> CheckResult:
    findings: list[Finding] = []
    accounts = _active_accounts(session)
    for account, version in accounts:
        results = [
            float(value)
            for value in session.scalars(
                select(TradingPosition.r_net)
                .where(
                    TradingPosition.account_id == account.id,
                    TradingPosition.status == "closed",
                    TradingPosition.r_net.is_not(None),
                )
                .order_by(TradingPosition.sequence)
            )
            if value is not None
        ]
        account_id = str(account.id)
        found = (
            result_finding(
                account_id, account.name, results, review_trades=settings.monitoring_review_trades
            ),
            drawdown_finding(
                account_id,
                account.name,
                (account.snapshot or {}).get("risk") or {},
                limit_pct=(version.spec.get("risk") or {}).get("max_drawdown_pct"),
            ),
        )
        findings.extend(finding for finding in found if finding is not None)
    return CheckResult(len(accounts), findings)


def check_observations(session: Session, settings: Settings, now: datetime) -> CheckResult:
    """失敗的旁觀。帳戶已經結束的不用恢復，不提醒。"""
    stmt = (
        select(ReviewSet)
        .join(TradingAccount, TradingAccount.id == ReviewSet.account_id)
        .where(
            TradingAccount.status == PaperStatus.RUNNING.value,
            ReviewSet.status.in_(("observing", "failed")),
        )
    )
    rows = session.scalars(stmt).all()
    findings = [
        observation_finding(
            str(row.id),
            row.name,
            error=row.error_message,
            failed_at=row.finished_at or row.created_at,
            now=now,
        )
        for row in rows
        if row.status == "failed"
    ]
    return CheckResult(len(rows), [finding for finding in findings if finding is not None])


def check_pattern_health(session: Session, settings: Settings, now: datetime) -> CheckResult:
    """每週算好的型態準度；計算在另一個工作裡，這裡只讀結果。還沒有結果時沒有要檢查的。"""
    rows = session.scalars(latest_results()).all()
    if not rows:
        return CheckResult(0, [])
    findings: list[Finding] = []
    for row in rows:
        baseline = baseline_of(row.pattern, row.timeframe)
        if row.status == HealthStatus.WORSE.value and baseline and row.difference is not None:
            findings.append(worse_finding(baseline, row.difference, row.z_score))
    stale = stale_finding(rows[0].as_of, now)
    return CheckResult(len(rows), [*findings, stale] if stale else findings)


def check_model_drift(session: Session, settings: Settings, now: datetime) -> CheckResult:
    """每週由主機上的腳本算好的模型漂移，這裡只讀結果。還沒有結果時沒有要檢查的。"""
    report = latest_report(settings.ml_dir)
    if report is None:
        return CheckResult(0, [])
    return CheckResult(len(report.models), report_findings(report, now))


def check_model_retraining(session: Session, settings: Settings, now: datetime) -> CheckResult:
    """使用中的模型用的行情是不是太舊了。只提醒，不會自動重新訓練。"""
    rows = session.execute(
        select(ModelRecord, DatasetVersion.range_end)
        .join(DatasetVersion, DatasetVersion.id == ModelRecord.dataset_version_id)
        .where(ModelRecord.is_active.is_(True))
    ).all()
    findings = []
    for model, until in rows:
        recent = select(ModelChallenge.id).where(
            ModelChallenge.champion_id == model.id,
            ModelChallenge.created_at >= now - RETRAIN_AFTER,
        )
        if now - until > RETRAIN_AFTER and session.scalar(recent.limit(1)) is None:
            name = f"{model.name} v{model.version}"
            findings.append(retraining_finding(str(model.id), name, until))
    return CheckResult(len(rows), findings)


CHECKS: Mapping[CheckName, Check] = {
    CheckName.PAPER_ACCOUNTS: check_accounts,
    CheckName.MARKET_FEED: check_market_feed,
    CheckName.STRATEGY_PERFORMANCE: check_performance,
    CheckName.OBSERVATIONS: check_observations,
    CheckName.PATTERN_HEALTH: check_pattern_health,
    CheckName.MODEL_DRIFT: check_model_drift,
    CheckName.MODEL_RETRAINING: check_model_retraining,
}
