"""用沒看過的早期歷史檢查固定的 4H 神經網路。標準：docs/concepts/PATTERN_NET_HISTORY.md。

python -m scripts.history_pattern_net fetch           # 下載；只印筆數與雜湊，不印價格
python -m scripts.history_pattern_net check coin      # 假答案：應該分不出高低
python -m scripts.history_pattern_net check planted   # 假答案：應該分得出高低
python -m scripts.history_pattern_net run             # 正式執行，只能跑一次

不下載、不讀取 2018-03-01 以後的行情（封存資料的期間）。需要 PyTorch。
"""

import argparse
import json
import sys
import time
from dataclasses import asdict
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx
import numpy as np
import polars as pl

from app.modules.pattern_net import spec as net_spec
from app.modules.pattern_net_trade import spec
from app.modules.pattern_net_trade.evaluation import Average, Report, Results, average, report_on
from app.modules.pattern_net_trade.frozen import FrozenModelError, digest, load_models, score
from app.modules.pattern_net_trade.history import (
    LIMIT,
    SOURCES,
    VERSION,
    Source,
    Verdict,
    find_history,
    judge,
)
from app.modules.pattern_net_trade.trades import Fills, gross_r, net_r, with_outcomes
from app.modules.pattern_study.scoring import SECONDS_PER_DAY, STUDY_FRAMES
from app.modules.smc.types import Bar
from app.services.research_data import COLUMNS, PATH_TIMEFRAME, content_digest
from scripts.forward_pattern_net import FOLDER as MODEL_FOLDER
from scripts.forward_pattern_net import ForwardError, read_manifest

ROOT = Path(__file__).resolve().parents[2]
CANDLE_FOLDER = ROOT / "data" / "raw" / "pattern_history"
RESULT_FILE = ROOT / "ml" / "experiments" / "pattern_net_history" / f"{VERSION}.json"
API = "https://api-pub.bitfinex.com/v2/candles/trade:15m:{}/hist"
PAGE_SIZE = 10_000
PAUSE_SECONDS = 2.5
DIGESTS = {
    "tBTCUSD": "d0ee46ad55f7fc8fbba9809ba87d167bc145481c7fcc13c99ce1b759aeaaca03",
    "tETHUSD": "f5631f6ca6f819d082fa7b627e810b594b99597962a6cb2ac56e2a63519041f6",
}
"""下載之後、正式執行之前固定下來的內容雜湊。"""
LABELS = {
    Verdict.SEPARATES: "分得出高低（不代表能獲利）",
    Verdict.DOES_NOT_SEPARATE: "分不出高低（不等於沒有用）",
    Verdict.INSUFFICIENT: "樣本不足",
}
FAKE_CHANCES = {"coin": (0.5, 0.5), "planted": (0.65, 0.4)}
"""假答案裡，高分與低分各自的命中率。"""
FAKE_SEED = 11


class HistoryError(Exception):
    """不能繼續；訊息可以直接告訴使用者。"""


def download(source: Source) -> pl.DataFrame:
    """欄位順序是 [時刻, 開, 收, 高, 低, 量]。"""
    step = int(PATH_TIMEFRAME.delta.total_seconds() * 1000)
    start, end = (int(item.timestamp() * 1000) for item in (source.warmup, LIMIT))
    rows: list[list[float]] = []
    with httpx.Client(timeout=30) as client:
        while start < end:
            query = {"start": start, "end": end - 1, "limit": PAGE_SIZE, "sort": 1}
            response = client.get(API.format(source.symbol), params=query)
            response.raise_for_status()
            page = response.json()
            if not page:
                break
            rows += page
            start = int(page[-1][0]) + step
            time.sleep(PAUSE_SECONDS)
    ordered = [
        (datetime.fromtimestamp(t / 1000, UTC), *map(float, (o, h, low, c, v)))
        for t, o, c, h, low, v in rows
        if t < end
    ]
    return pl.DataFrame(ordered, list(COLUMNS), orient="row").unique("open_time").sort("open_time")


def fetch() -> None:
    CANDLE_FOLDER.mkdir(parents=True, exist_ok=True)
    for source in SOURCES:
        path = CANDLE_FOLDER / f"{source.symbol}.parquet"
        if path.exists():
            raise HistoryError(f"{path.name} 已經存在，不重新下載")
        frame = download(source)
        frame.write_parquet(path)
        expected = PATH_TIMEFRAME.count_between(source.warmup, LIMIT)
        first, last = frame["open_time"][0], frame["open_time"][-1]
        print(source.symbol, f"{first} 到 {last}，{len(frame)} 根，沒有成交或缺漏", end=" ")
        print(f"{expected - len(frame)} 根\n  雜湊", content_digest(frame))


def read(source: Source) -> list[Bar]:
    path = CANDLE_FOLDER / f"{source.symbol}.parquet"
    if not path.is_file():
        raise HistoryError("還沒有資料：請先執行 fetch")
    frame = pl.read_parquet(path)
    if content_digest(frame) != DIGESTS.get(source.symbol):
        raise HistoryError(f"{path.name} 的內容和登記的不同")
    return [Bar(row[0], row[0] + PATH_TIMEFRAME.delta, *row[1:]) for row in frame.iter_rows()]


def collect(fake: str | None) -> Results:
    manifest = read_manifest()
    models = load_models(MODEL_FOLDER, manifest["files"], net_spec.NET)
    trades, scores = [], []
    for source in SOURCES:
        found, fills = find_history(read(source), source.start)
        trades.append(fills)
        scores.append(score(models, found.windows, found.context))
    fills, values = Fills.join(trades), np.concatenate(scores)
    is_high = values > manifest["threshold"]
    if fake is not None:
        chance = np.where(is_high, *FAKE_CHANCES[fake])
        drawn = np.random.default_rng(FAKE_SEED).random(len(values)) < chance
        fills = with_outcomes(fills, drawn.astype(np.float32))
    block_seconds = STUDY_FRAMES[spec.TIMEFRAME][2] * SECONDS_PER_DAY
    years = [datetime.fromtimestamp(moment, UTC).year for moment in fills.opened_at]
    return Results(
        year=np.array(years, dtype=np.int64),
        block=(fills.opened_at // block_seconds).astype(np.int64),
        symbol=np.repeat(np.arange(len(trades)), [len(item.side) for item in trades]),
        side=fills.side,
        net_r=net_r(fills, spec.COSTS),
        gross_r=gross_r(fills),
        net=values,
        simple=np.zeros(len(values)),
        net_high=is_high,
        simple_high=np.zeros(len(values), dtype=bool),
    )


def groups_of(items: Results) -> dict[str, Average | None]:
    low = ~items.net_high
    groups = {"低分": average(items.pick(low))}
    for number, source in enumerate(SOURCES):
        chosen = items.symbol == number
        groups[f"{source.symbol} 高分"] = average(items.pick(chosen & items.net_high))
        groups[f"{source.symbol} 低分"] = average(items.pick(chosen & low))
    for year in np.unique(items.year):
        chosen = items.year == year
        groups[f"{year} 高分"] = average(items.pick(chosen & items.net_high))
        groups[f"{year} 低分"] = average(items.pick(chosen & low))
    return groups


def _text(item: Average | None) -> str:
    if item is None:
        return "沒有交易"
    limits = "—" if item.low is None else f"{item.low:+.3f}～{item.high:+.3f}"
    return (
        f"{item.count} 筆 勝率 {item.win_rate:.1%} 扣成本前 {item.gross:+.3f} "
        f"扣成本後 {item.net:+.3f}（{limits}）"
    )


def show(report: Report, groups: dict[str, Average | None]) -> None:
    print(f"\n結論：{LABELS[judge(report)]}")
    print(f"共 {report.count} 筆；單位是每筆平均 R，括號是 95% 區間")
    gap = report.high_minus_low
    if gap is not None:
        print(
            f"  高分減低分 {gap.value:+.3f}（{gap.low:+.3f}～{gap.high:+.3f}）p={gap.p_value:.3f}"
        )
    print("參考（不影響結論）")
    for name, item in {"高分": report.high, "全部都做": report.everything, **groups}.items():
        print(f"  {name}", _text(item))


def _save(report: Report, groups: dict[str, Average | None]) -> None:
    content: dict[str, Any] = {
        "version": VERSION,
        "trade_fingerprint": spec.fingerprint(),
        "manifest_sha256": digest(MODEL_FOLDER / "manifest.json"),
        "digests": DIGESTS,
        "finished_at": datetime.now(UTC).isoformat(),
        "verdict": judge(report),
        "report": asdict(report),
        "reference": {name: None if x is None else asdict(x) for name, x in groups.items()},
    }
    RESULT_FILE.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(content, ensure_ascii=False, indent=2)
    with RESULT_FILE.open("x", encoding="utf-8") as file:
        file.write(text)


def execute(fake: str | None) -> None:
    if fake is None and RESULT_FILE.exists():
        raise HistoryError(f"{VERSION} 已經跑過，不能重跑")
    items = collect(fake)
    report, groups = report_on(items), groups_of(items)
    if fake is None:
        _save(report, groups)
    show(report, groups)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    actions = parser.add_subparsers(dest="action", required=True)
    actions.add_parser("fetch", help="下載資料")
    check = actions.add_parser("check", help="用假答案檢查，不會看到真正的結果")
    check.add_argument("labels", choices=tuple(FAKE_CHANCES))
    actions.add_parser("run", help="正式執行")
    options = parser.parse_args()
    try:
        if options.action == "fetch":
            fetch()
        else:
            execute(options.labels if options.action == "check" else None)
    except (HistoryError, ForwardError, FrozenModelError, httpx.HTTPError) as exc:
        sys.exit(str(exc))


if __name__ == "__main__":
    main()
