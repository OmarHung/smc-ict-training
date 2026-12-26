"""回測的報表：分組績效、可以畫圖的權益曲線、AI 過濾與純規則策略的比較、結果的雜湊。

**基準比較**回答的是「模型有沒有真的把比較差的 Setup 挑掉」，不是「過濾之後的報表好不好看」：

- 兩個策略用同一份設定、同一批資料執行，唯一的差別是多了一道模型門檻。
- 主要的統計量是**挑選的提升**：在純規則策略的交易裡，模型核准（分數達到門檻）的那些的
  平均淨 R，減掉全部交易的平均淨 R，附上區塊拔靴法的信賴區間。區間跨過 0 就是「看不出差別」。
  留下 / 濾掉看的是模型的分數，不是過濾之後那次回測實際交易了哪些（那會受帳戶走的路影響）。
- 筆數不夠時不下結論（`insufficient_data`）。
- 模型在訓練時看過的期間（樣本內）另外標示；**結論只根據樣本外的期間**。整段回測只要包含
  樣本內的交易就不下結論——模型在看過答案的資料上表現好，不代表它有用。
- 樣本外有兩段：模型的測試段開始之後成立的 Setup，以及模型看過的期間開始之前成立的 Setup。
  後者是往回測（模型是用它之後的資料訓練的），算作證據，但報告會另外說明。兩邊都只看 Setup
  成立的時刻，不看交易後來怎麼結束。
"""

import hashlib
import json
from collections.abc import Callable, Sequence
from datetime import datetime
from enum import StrEnum
from typing import Any

import numpy as np

from app.core.bootstrap import interval, resampled_means
from app.modules.backtesting.config import MIN_TRADES_FOR_STATISTICS
from app.modules.backtesting.metrics import trade_statistics
from app.modules.backtesting.simulator import SimulationResult
from app.modules.backtesting.types import Trade

NO_SESSION = "none"
UNKNOWN = "unknown"
MIN_GROUP_FOR_VERDICT = 10
"""被留下與被拿掉的交易各至少要這麼多筆，才判斷模型的挑選有沒有用。"""


class Verdict(StrEnum):
    IMPROVED = "improved"
    """被模型留下的交易明顯比全部的好（信賴區間整個在 0 之上）。"""
    WORSE = "worse"
    """被模型留下的交易明顯比全部的差。"""
    INCONCLUSIVE = "inconclusive"
    """信賴區間跨過 0：看不出模型的挑選有沒有用。"""
    INSUFFICIENT_DATA = "insufficient_data"


def _sessions(trade: Trade) -> Sequence[str]:
    return trade.sessions or (NO_SESSION,)


def _month(trade: Trade) -> Sequence[str]:
    moment = trade.entry_time
    return (f"{moment.year:04d}-{moment.month:02d}",)


def _one(read: Callable[[Trade], str | None]) -> Callable[[Trade], Sequence[str]]:
    return lambda trade: (read(trade) or UNKNOWN,)


DIMENSIONS: dict[str, Callable[[Trade], Sequence[str]]] = {
    "direction": _one(lambda trade: trade.direction.value),
    "symbol": _one(lambda trade: trade.symbol),
    "definition": _one(lambda trade: trade.definition),
    "session": _sessions,
    "trend": _one(lambda trade: trade.regime.trend.value if trade.regime.trend else None),
    "volatility": _one(
        lambda trade: trade.regime.volatility.value if trade.regime.volatility else None
    ),
    "month": _month,
    "exit_reason": _one(lambda trade: trade.exit_reason.value),
}
"""分組的維度 → 一筆交易屬於哪些組。時段可以同時有好幾個（例如倫敦與紐約重疊），
那樣的交易會同時算進每一個時段，所以時段各組的筆數加起來可以超過總筆數。"""


def breakdowns(trades: Sequence[Trade]) -> list[dict[str, Any]]:
    """每個維度、每一組的績效（`trade_statistics` 的全部欄位），依維度與組名排序。"""
    rows: list[dict[str, Any]] = []
    for dimension, keys_of in DIMENSIONS.items():
        groups: dict[str, list[Trade]] = {}
        for trade in trades:
            for key in keys_of(trade):
                groups.setdefault(key, []).append(trade)
        rows.extend(
            {"dimension": dimension, "key": key, **trade_statistics(groups[key])}
            for key in sorted(groups)
        )
    return rows


def _change(after: float | None, before: float | None) -> float | None:
    return None if after is None or before is None else after - before


def selection_lift(baseline: Sequence[Trade], kept: set[str]) -> dict[str, Any] | None:
    """純規則策略的交易裡，被模型留下的那些的平均淨 R − 全部的平均淨 R，附信賴區間。

    `kept`：模型核准（分數達到門檻）的 Setup。兩邊用的是同一次回測（純規則）的結果，
    所以差別只來自「模型挑了哪些」，不受過濾之後部位大小與風險限制走上不同路徑的影響。
    沒有留下任何一筆時回傳 None。
    """
    ordered = sorted(baseline, key=lambda trade: (trade.exit_time, trade.sequence))
    values = np.array([trade.r_net for trade in ordered], dtype=np.float64)
    picked = np.array([trade.setup_id in kept for trade in ordered], dtype=np.float64)
    if not picked.any():
        return None
    means = resampled_means(np.column_stack([values * picked, picked, values]))
    usable = means[:, 1] > 0  # 極少數的重抽完全沒有抽到被留下的交易
    draws = means[usable, 0] / means[usable, 1] - means[usable, 2]
    point = float(values[picked > 0].mean() - values.mean())
    return interval(point, draws, len(values))


def _verdict(baseline: int, kept: int, removed: int, lift: dict[str, Any] | None) -> Verdict:
    too_few = (
        baseline < MIN_TRADES_FOR_STATISTICS
        or kept < MIN_GROUP_FOR_VERDICT
        or removed < MIN_GROUP_FOR_VERDICT
    )
    if too_few or lift is None:
        return Verdict.INSUFFICIENT_DATA
    if lift["low"] > 0:
        return Verdict.IMPROVED
    if lift["high"] < 0:
        return Verdict.WORSE
    return Verdict.INCONCLUSIVE


def _compare(
    baseline: Sequence[Trade], filtered: Sequence[Trade], approves: Callable[[str], bool]
) -> dict[str, Any]:
    """`kept` / `removed`：純規則策略的交易裡，模型核准的與沒有核准的。

    看的是**模型的選擇**，不是「過濾之後那次回測有沒有交易到」：過濾之後帳戶走的路不同
    （商品被別的單占住、連敗冷卻、提早停機），模型核准的 Setup 也可能沒有交易到——
    把那些算成「濾掉」，結論反映的就會是路徑的差別而不是模型挑得好不好。
    """
    known = {trade.setup_id for trade in baseline}
    approved = {setup_id for setup_id in known if approves(setup_id)}
    kept = [trade for trade in baseline if trade.setup_id in approved]
    removed = [trade for trade in baseline if trade.setup_id not in approved]
    before, after = trade_statistics(baseline), trade_statistics(filtered)
    lift = selection_lift(baseline, approved) if kept else None
    return {
        "baseline": before,
        "filtered": after,
        "kept": len(kept),
        "removed": trade_statistics(removed),
        # 過濾之後帳戶走的路不同（部位大小、風險限制），可能交易到純規則策略沒有交易的 Setup
        "added": sum(1 for trade in filtered if trade.setup_id not in known),
        "average_r_change": _change(after["average_r"], before["average_r"]),
        "net_profit_change": after["net_profit"] - before["net_profit"],
        "win_rate_change": _change(after["win_rate"], before["win_rate"]),
        "selection_lift": lift,
        "verdict": _verdict(len(baseline), len(kept), len(removed), lift).value,
    }


def _stopped(baseline: SimulationResult) -> str:
    """純規則策略中途停止開倉的原因（寫在括號裡）；沒有停止時是空字串。"""
    if baseline.depleted_at is not None:
        return f"（帳戶權益在 {baseline.depleted_at.isoformat()} 歸零）"
    if baseline.halted_at is not None:
        return f"（最大回撤限制在 {baseline.halted_at.isoformat()} 觸發之後就沒有再開新倉）"
    return ""


def _unseen_note(
    cutoff: datetime, since: datetime | None, baseline: SimulationResult, scope: dict[str, Any]
) -> str | None:
    """樣本外的比較為什麼不能下結論；可以下結論時是 None。"""
    compared, traded = scope["baseline"]["trades"], scope["filtered"]["trades"]
    if not compared and not traded:
        earlier = "" if since is None else f"{since.isoformat()} 之前、"
        return (
            f"樣本外的期間（{earlier}{cutoff.isoformat()} 之後）兩個策略都沒有任何交易："
            "這次回測不能當作模型有效或無效的證據。"
        )
    if not compared:
        return (
            f"純規則策略在樣本外的期間沒有任何交易{_stopped(baseline)}，沒有可以比較的對象："
            "這次回測不能當作模型有效或無效的證據。"
            f"可以把回測的起點設在 {cutoff.isoformat()} 之後再比較一次。"
        )
    if scope["verdict"] != Verdict.INSUFFICIENT_DATA.value:
        return None
    return (
        f"樣本外的交易太少，不下結論：純規則策略 {compared} 筆，其中模型留下 {scope['kept']} 筆、"
        f"濾掉 {scope['removed']['trades']} 筆（至少需要 {MIN_TRADES_FOR_STATISTICS} 筆，"
        f"留下與濾掉各 {MIN_GROUP_FOR_VERDICT} 筆）。"
    )


def _seen_note(
    cutoff: datetime, since: datetime | None, compared: int, traded: int, total: int
) -> str | None:
    if not compared and not traded:
        return None
    where = (
        f"的 Setup 成立在 {cutoff.isoformat()} 之前"
        if since is None
        else f"的 Setup 成立在模型看過的期間（{since.isoformat()} ～ {cutoff.isoformat()}）"
    )
    return (
        f"加上模型門檻的策略有 {traded} 筆交易（共 {total} 筆）、純規則策略有 {compared} 筆交易"
        f"{where}。模型在訓練、校準或挑選門檻時看過那段期間的"
        "結果：整段回測的績效與比較高估了模型的效果，不能當作績效的預期，請只看樣本外的比較。"
    )


def _earlier_note(
    since: datetime | None, compared: Sequence[Trade], traded: Sequence[Trade]
) -> str | None:
    """樣本外的比較裡有訓練資料之前的交易時，說明那一部分是往回測。"""
    earlier, earlier_traded = _count_earlier(compared, since), _count_earlier(traded, since)
    if since is None or not (earlier or earlier_traded):
        return None
    return (
        f"樣本外的比較裡，純規則策略的 {len(compared)} 筆交易有 {earlier} 筆、加上模型門檻的策略的 "
        f"{len(traded)} 筆交易有 {earlier_traded} 筆在模型的訓練資料之前（Setup 成立在 "
        f"{since.isoformat()} 之前）。模型沒有看過這些交易的結果，但這是往回測："
        "實際使用時不會有用未來的資料訓練出來的模型，這部分回答的是「模型學到的規律換一段期間"
        "還成不成立」，不是「當時照著做會怎樣」。"
    )


UNKNOWN_PERIOD_NOTE = (
    "不知道這個模型的訓練資料涵蓋到什麼時候，無法分出樣本外的期間："
    "這份比較可能包含模型訓練時看過的 Setup，不能當作模型有效的證據。"
)


def _is_earlier(trade: Trade, since: datetime | None) -> bool:
    """這筆交易的 Setup 成立在模型看過的期間開始之前（不知道從什麼時候開始時一律不是）。"""
    return since is not None and trade.detected_at < since


def _count_earlier(trades: Sequence[Trade], since: datetime | None) -> int:
    return sum(1 for trade in trades if _is_earlier(trade, since))


def _unseen(trades: Sequence[Trade], since: datetime | None, cutoff: datetime) -> list[Trade]:
    return [trade for trade in trades if trade.detected_at >= cutoff or _is_earlier(trade, since)]


def compare_with_baseline(
    baseline: SimulationResult,
    filtered: SimulationResult,
    *,
    approves: Callable[[str], bool],
    out_of_sample_from: datetime | None,
    in_sample_from: datetime | None = None,
) -> dict[str, Any]:
    """加上模型門檻之後，與純規則策略相比的結果。

    `approves`：Setup 的識別碼 → 模型有沒有核准它（分數達到門檻）。
    `out_of_sample_from`：這個時刻之後成立的 Setup，模型在訓練、校準與挑選門檻時都沒有看過。
    None 代表不知道界線在哪裡——那樣就沒有樣本外的比較。
    `in_sample_from`：模型看過的期間從什麼時候開始。在這個時刻之前成立的 Setup，模型也沒有
    看過；呼叫的人要保證那些交易的結果不會與訓練樣本重疊（見
    `services/backtest_model_rules.in_sample_from`）。None 代表不知道——那樣
    `out_of_sample_from` 之前的一律當作看過。

    `earlier_baseline_trades` / `earlier_filtered_trades`：樣本外的交易裡，有幾筆是訓練資料
    之前的（往回測）。

    回傳 `all`（整段回測）與 `out_of_sample`（只看樣本外的交易）兩份比較。

    **`verdict` 是唯一的結論，只根據樣本外的期間。** 整段回測只要包含模型看過的 Setup
    （或不知道界線在哪裡），`all` 的 `verdict` 就是 None：模型在看過答案的資料上表現好
    不代表任何事，不對它下結論。`evidence` 指出結論根據的是哪一份比較；None 代表樣本外
    沒有可以比較的交易。
    """
    whole = _compare(baseline.trades, filtered.trades, approves)
    if out_of_sample_from is None:
        return {
            "out_of_sample_from": None,
            "in_sample_from": None,
            "verdict": Verdict.INSUFFICIENT_DATA.value,
            "evidence": None,
            "all": {**whole, "verdict": None},
            "out_of_sample": None,
            "in_sample_baseline_trades": None,
            "in_sample_filtered_trades": None,
            "earlier_baseline_trades": None,
            "earlier_filtered_trades": None,
            "warnings": [UNKNOWN_PERIOD_NOTE],
        }
    compared = _unseen(baseline.trades, in_sample_from, out_of_sample_from)
    traded = _unseen(filtered.trades, in_sample_from, out_of_sample_from)
    later = _compare(compared, traded, approves)
    seen_compared = len(baseline.trades) - len(compared)
    seen_traded = len(filtered.trades) - len(traded)
    is_clean = not seen_compared and not seen_traded
    notes = (
        _seen_note(
            out_of_sample_from, in_sample_from, seen_compared, seen_traded, len(filtered.trades)
        ),
        _earlier_note(in_sample_from, compared, traded),
        _unseen_note(out_of_sample_from, in_sample_from, baseline, later),
    )
    return {
        "out_of_sample_from": out_of_sample_from,
        "in_sample_from": in_sample_from,
        "verdict": later["verdict"],
        "evidence": "out_of_sample" if compared else None,
        "all": whole if is_clean else {**whole, "verdict": None},
        "out_of_sample": later,
        "in_sample_baseline_trades": seen_compared,
        "in_sample_filtered_trades": seen_traded,
        "earlier_baseline_trades": _count_earlier(compared, in_sample_from),
        "earlier_filtered_trades": _count_earlier(traded, in_sample_from),
        "warnings": [note for note in notes if note is not None],
    }


def _trade_record(trade: Trade) -> dict[str, Any]:
    return {
        "sequence": trade.sequence,
        "setup_id": trade.setup_id,
        "symbol": trade.symbol,
        "direction": trade.direction.value,
        "contracts": trade.contracts,
        "net_pnl": trade.net_pnl,
        "exit_reason": trade.exit_reason.value,
        "fills": [fill.to_dict() for fill in trade.fills],
        "funding": trade.funding,
        "scores": dict(sorted(trade.scores.items())),
    }


def result_checksum(result: SimulationResult) -> str:
    """回測結果的雜湊：每一筆成交、每一個權益點、每一個決策的次數。

    同一份設定加上同一批資料必須得到同一個雜湊；不同就代表結果不可重現。
    """
    content = {
        "trades": [_trade_record(trade) for trade in result.trades],
        "equity": [
            [point.time.isoformat(), point.balance, point.equity] for point in result.equity
        ],
        "signals": result.signals,
        "decisions": dict(sorted(result.decisions.items())),
        "orders": dict(sorted(result.orders.items())),
        "final_balance": result.final_balance,
    }
    canonical = json.dumps(content, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode()).hexdigest()
