"""4H 神經網路用新行情的模擬交易。計畫與停用標準：docs/concepts/PATTERN_NET_FORWARD.md。

python -m scripts.forward_pattern_net freeze   # 訓練並固定模型，從這一刻開始計算；只能做一次
python -m scripts.forward_pattern_net update   # 下載新行情、記錄訊號與出場；可以隨時執行
python -m scripts.forward_pattern_net status   # 只顯示目前的帳本

只有模擬，沒有任何下單。不連資料庫，不讀封存資料。需要 PyTorch。
"""

import argparse
import json
import os
import sys
from collections.abc import Sequence
from dataclasses import asdict
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import numpy as np
import polars as pl
import torch

from app.modules.market_data.errors import MarketDataError
from app.modules.pattern_net import spec as net_spec
from app.modules.pattern_net.dataset import MIRROR_SIGN, mirror
from app.modules.pattern_net.folds import split_by_year
from app.modules.pattern_net.trainer import pick_device
from app.modules.pattern_net_trade import forward_spec, spec
from app.modules.pattern_net_trade.experiment import KeepingTrainer
from app.modules.pattern_net_trade.frozen import FrozenModelError, digest, load_models, score
from app.modules.pattern_net_trade.ledger import (
    Decision,
    LedgerConflictError,
    Trade,
    closed_in_order,
    decide,
    merge,
)
from app.modules.pattern_net_trade.signals import find_signals, leave_if_done
from app.modules.pattern_net_trade.trades import Candles, Fills, gross_r, net_r
from app.modules.research.catalog import DEVELOPMENT
from app.modules.smc.types import Bar
from app.services.research_data import PATH_TIMEFRAME, ResearchDataError, load_development
from scripts.fetch_research_data import fetch
from scripts.trade_pattern_net import load as load_training

ROOT = Path(__file__).resolve().parents[2]
FOLDER = ROOT / "ml" / "experiments" / "pattern_net_forward" / forward_spec.VERSION
CANDLE_FOLDER = ROOT / "data" / "raw" / "pattern_forward"
SETTLE_DELAY = timedelta(minutes=1)
"""K 線收盤後等一下再下載，避免拿到交易所還沒確認的最後一根。"""
LABELS = {
    Decision.CONTINUE: "繼續（還沒有被否定，不代表有效）",
    Decision.STOPPED_BY_LOSS: f"停用：累計虧損達到 {forward_spec.RULE.max_loss_r:g}R",
    Decision.STOPPED_AT_REVIEW: f"停用：滿 {forward_spec.RULE.review_trades} 筆時平均不是正的",
    Decision.CONFIRMED: "成立",
    Decision.NO_EVIDENCE: "沒有證據",
}


class ForwardError(Exception):
    """不能繼續；訊息可以直接告訴使用者。"""


def write_json(path: Path, content: Any) -> None:
    """先寫到暫存檔再換過去，中途中斷也不會留下壞掉的檔案。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(content, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(temporary, path)


def read_manifest() -> dict[str, Any]:
    path = FOLDER / "manifest.json"
    if not path.is_file():
        raise ForwardError("還沒有固定模型：請先執行 freeze")
    manifest: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
    if manifest["fingerprint"] != forward_spec.fingerprint():
        raise ForwardError("規則和開始時不同，不能接著計算")
    return manifest


def read_ledger() -> list[Trade]:
    path = FOLDER / "ledger.json"
    if not path.is_file():
        return []
    return [Trade(**item) for item in json.loads(path.read_text(encoding="utf-8"))]


def freeze() -> None:
    if (FOLDER / "manifest.json").exists():
        raise ForwardError("模型已經固定，不能重新訓練")
    device = pick_device()
    print("裝置", device)
    data, _, _ = load_training()
    trainer = KeepingTrainer(data, net_spec.NET, device)
    FOLDER.mkdir(parents=True, exist_ok=True)
    files, stopped = {}, {}
    for seed in net_spec.NET.seeds:
        _, epochs = trainer.predict_events(forward_spec.MODEL_YEAR, seed)
        path = FOLDER / f"model_{seed}.pt"
        torch.save(trainer.state, path)
        files[path.name], stopped[path.name] = digest(path), epochs
        print(f"  種子 {seed}：停在第 {epochs} 輪", flush=True)
    moments = data.time[data.event_row]
    split = split_by_year(moments, data.horizon_seconds, forward_spec.MODEL_YEAR)
    past = split.validation & ~np.isnan(data.event_hit)
    row, side = data.event_row[past], data.event_side[past]
    flipped = mirror(data.windows[row], np.array(MIRROR_SIGN, dtype=np.float32))
    windows = np.where((side > 0)[:, None, None], data.windows[row], flipped)
    models = load_models(FOLDER, files, net_spec.NET)
    manifest = {
        "version": forward_spec.VERSION,
        "fingerprint": forward_spec.fingerprint(),
        "started_at": datetime.now(UTC).timestamp(),
        "threshold": float(np.median(score(models, windows, data.context[row]))),
        "validation_events": int(past.sum()),
        "files": files,
        "epochs": stopped,
        "torch": torch.__version__,
    }
    write_json(FOLDER / "manifest.json", manifest)
    print("已固定，從", _time(manifest["started_at"]), "開始計算；指紋", manifest["fingerprint"])


def new_candles(symbol: str, now: datetime) -> list[Bar]:
    """開發資料之後的 K 線：先補上還沒有的，再確認中間沒有缺。"""
    path = CANDLE_FOLDER / f"{symbol}.parquet"
    saved = pl.read_parquet(path) if path.is_file() else None
    start = DEVELOPMENT.end if saved is None else saved["open_time"][-1] + PATH_TIMEFRAME.delta
    end = PATH_TIMEFRAME.floor(now - SETTLE_DELAY)
    if start < end:
        added = fetch(symbol, start, end)
        saved = added if saved is None else pl.concat([saved, added])
        if len(saved) != PATH_TIMEFRAME.count_between(DEVELOPMENT.end, end):
            raise ForwardError(f"{symbol} 的新 K 線有缺漏，這次不記錄；請稍後再更新")
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = path.with_suffix(".tmp")
        saved.write_parquet(temporary)
        os.replace(temporary, path)
    if saved is None:
        return []
    return [Bar(row[0], row[0] + PATH_TIMEFRAME.delta, *row[1:]) for row in saved.iter_rows()]


def compute(
    symbol: str, base: Sequence[Bar], manifest: dict[str, Any], models: list, now: datetime
) -> list[Trade]:
    """一個商品從開始到現在的所有交易。"""
    until = forward_spec.VALID_UNTIL.timestamp()
    found = find_signals(base, manifest["started_at"], until)
    scores = score(models, found.windows, found.context)
    candles = Candles.from_bars(base)
    trades = []
    for index, value in enumerate(scores):
        opened, entry = float(found.opened_at[index]), float(found.entry[index])
        side, unit = int(found.side[index]), float(found.unit[index])
        left = leave_if_done(candles, opened, entry, side, unit)
        trades.append(
            Trade(
                symbol=symbol,
                opened_at=opened,
                side=side,
                entry=entry,
                atr=unit,
                score=float(value),
                is_high=bool(value > manifest["threshold"]),
                recorded_at=now.timestamp(),
                **({} if left is None else _exit(side, unit, entry, opened, left)),
            )
        )
    return trades


def _exit(side: int, unit: float, entry: float, opened: float, left: tuple) -> dict[str, Any]:
    reason, price, closed = left
    fills = Fills(
        side=np.array([side]),
        unit=np.array([unit]),
        entry=np.array([entry]),
        exit=np.array([price]),
        reason=np.array([int(reason)]),
        opened_at=np.array([opened]),
        closed_at=np.array([closed]),
    )
    return {
        "closed_at": closed,
        "exit_reason": reason.name.lower(),
        "exit": price,
        "gross_r": float(gross_r(fills)[0]),
        "net_r": float(net_r(fills, spec.COSTS)[0]),
    }


def update() -> None:
    manifest = read_manifest()
    recorded = read_ledger()
    if decide(recorded, forward_spec.RULE) is not Decision.CONTINUE:
        print("已經有結論，不再記錄新的交易")
        show(manifest, recorded)
        return
    models = load_models(FOLDER, manifest["files"], net_spec.NET)
    now = datetime.now(UTC)
    computed: list[Trade] = []
    for symbol, expected in DEVELOPMENT.digests:
        base = load_development(ROOT / "data", symbol, expected)
        computed += compute(symbol, [*base, *new_candles(symbol, now)], manifest, models, now)
    trades = merge(recorded, computed)
    write_json(FOLDER / "ledger.json", [asdict(trade) for trade in trades])
    print(f"更新到 {now:%Y-%m-%d %H:%M} UTC，新增 {len(trades) - len(recorded)} 筆")
    if now >= forward_spec.VALID_UNTIL:
        print("模型已過期：2028 年起的型態沒有記錄，要先依計畫重新訓練")
    show(manifest, trades)


def _time(seconds: float) -> str:
    return f"{datetime.fromtimestamp(seconds, UTC):%Y-%m-%d %H:%M} UTC"


def show(manifest: dict[str, Any], trades: Sequence[Trade]) -> None:
    print(
        "開始", _time(manifest["started_at"]), "｜狀態", LABELS[decide(trades, forward_spec.RULE)]
    )
    for name, is_high in (("高分", True), ("低分（只供比較）", False)):
        closed = closed_in_order(trades, is_high=is_high)
        waiting = sum(trade.closed_at is None and trade.is_high == is_high for trade in trades)
        values = np.array([trade.net_r for trade in closed], dtype=np.float64)
        result = (
            "" if not len(values) else f"，累計 {values.sum():+.2f}R、平均 {values.mean():+.3f}R"
        )
        print(f"  {name}：已出場 {len(closed)} 筆{result}；進行中 {waiting} 筆")
    for trade in trades[-10:]:
        direction = "做多" if trade.side > 0 else "做空"
        ended = "進行中" if trade.net_r is None else f"{trade.exit_reason} {trade.net_r:+.3f}R"
        grade = "高分" if trade.is_high else "低分"
        print(f"  {_time(trade.opened_at)} {trade.symbol} {direction} {grade} {ended}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("freeze", "update", "status"))
    action = parser.parse_args().action
    try:
        if action == "freeze":
            freeze()
        elif action == "update":
            update()
        else:
            show(read_manifest(), read_ledger())
    except (
        ForwardError,
        FrozenModelError,
        LedgerConflictError,
        MarketDataError,
        ResearchDataError,
    ) as exc:
        sys.exit(str(exc))


if __name__ == "__main__":
    main()
