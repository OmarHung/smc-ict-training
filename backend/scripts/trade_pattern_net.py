"""4H 神經網路扣掉成本後還有沒有剩。計畫與及格標準：docs/concepts/PATTERN_NET_TRADE.md。

python -m scripts.trade_pattern_net check coin      # 假答案：扣成本後應該沒有剩
python -m scripts.trade_pattern_net check planted   # 假答案：應該分得出高低
python -m scripts.trade_pattern_net run             # 正式執行，只能跑一次

只讀開發資料，不讀封存資料、不連資料庫。需要 PyTorch。
"""

import argparse
import json
import platform
import sys
from collections.abc import Mapping
from dataclasses import asdict, replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import numpy as np
import polars as pl
import torch

from app.modules.pattern_net import spec as net_spec
from app.modules.pattern_net.checks import FakeLabels, with_fake_labels
from app.modules.pattern_net.dataset import Dataset, combine
from app.modules.pattern_net.evaluation import Gap
from app.modules.pattern_net.trainer import pick_device
from app.modules.pattern_net_trade import spec
from app.modules.pattern_net_trade.evaluation import (
    Average,
    Report,
    Results,
    Verdict,
    average,
    checks,
    judge,
    report_on,
)
from app.modules.pattern_net_trade.events import build_events
from app.modules.pattern_net_trade.experiment import KeepModel, ModelState, Predictions, predict
from app.modules.pattern_net_trade.trades import Exit, Fills, gross_r, net_r, with_outcomes
from app.modules.research.catalog import DEVELOPMENT
from app.services.research_data import ResearchDataError, load_development

ROOT = Path(__file__).resolve().parents[2]
FOLDER = ROOT / "ml" / "experiments" / "pattern_net_trade"
RESULT_FILE = FOLDER / f"{spec.VERSION}.json"
DETAIL_FOLDER = FOLDER / spec.VERSION
FAKE_SEED = 11
LABELS = {
    Verdict.WORTH_FORWARD_TEST: "值得用新行情驗證（不代表能獲利）",
    Verdict.NOT_BETTER_THAN_SIMPLE: "沒有比簡單模型好：不採用神經網路",
    Verdict.NO_EVIDENCE: "扣成本後沒有證據：停止",
    Verdict.INSUFFICIENT: "樣本不足",
}
type Groups = dict[str, Average | None]


def load() -> tuple[Dataset, Fills, np.ndarray]:
    parts = [
        build_events(
            load_development(ROOT / "data", symbol, digest), DEVELOPMENT.start, DEVELOPMENT.end
        )
        for symbol, digest in DEVELOPMENT.digests
    ]
    symbol = np.repeat(np.arange(len(parts)), [len(data.event_row) for data, _ in parts])
    return combine([data for data, _ in parts]), Fills.join([fills for _, fills in parts]), symbol


def collect(
    data: Dataset, values: tuple[np.ndarray, np.ndarray], symbol: np.ndarray, found: Predictions
) -> Results:
    """`values`：全部型態的淨 R 與毛 R。"""
    net, gross = values
    return Results(
        year=data.event_year[found.event],
        block=data.event_block[found.event],
        symbol=symbol[found.event],
        side=data.event_side[found.event],
        net_r=net[found.event],
        gross_r=gross[found.event],
        net=found.net,
        simple=found.simple,
        net_high=found.net_high,
        simple_high=found.simple_high,
    )


def reference(items: Results, fills: Fills, event: np.ndarray) -> Groups:
    """只列出來參考的數字，不影響結論。"""
    high = items.pick(items.net_high)
    groups: Groups = {"低分": average(items.pick(~items.net_high))}
    for number, (name, _) in enumerate(DEVELOPMENT.digests):
        groups[f"高分 {name}"] = average(high.pick(high.symbol == number))
    groups["高分 做多"] = average(high.pick(high.side > 0))
    groups["高分 做空"] = average(high.pick(high.side < 0))
    for name, costs in spec.SCENARIOS.items():
        changed = replace(items, net_r=net_r(fills, costs)[event])
        groups[f"高分 {name}"] = average(changed.pick(changed.net_high))
    return groups


def _average_text(item: Average | None) -> str:
    if item is None:
        return "沒有交易"
    limits = "—" if item.low is None else f"{item.low:+.3f}～{item.high:+.3f}"
    return (
        f"{item.count} 筆 勝率 {item.win_rate:.1%} 扣成本前 {item.gross:+.3f} "
        f"扣成本後 {item.net:+.3f}（{limits}）"
    )


def _gap_text(gap: Gap | None) -> str:
    if gap is None:
        return "不能計算"
    return f"{gap.value:+.3f}（{gap.low:+.3f}～{gap.high:+.3f}）p={gap.p_value:.3f}"


def show(report: Report, groups: Groups) -> None:
    print(f"\n結論：{LABELS[judge(report, spec.PASS_RULE)]}")
    print(f"測試期 {report.count} 筆；單位是每筆平均 R，括號是 95% 區間")
    passed = {key: "符合" if ok else "不符合" for key, ok in checks(report, spec.PASS_RULE).items()}
    years = " ".join(
        f"{year}:{'—' if value is None else f'{value:+.3f}'}"
        for year, value in report.high_by_year.items()
    )
    print(f"  1 {passed[1]}｜高分", _average_text(report.high))
    print(f"  2 {passed[2]}｜高分減低分", _gap_text(report.high_minus_low))
    print(f"  3 {passed[3]}｜高分逐年", years)
    print(f"  4 {passed[4]}｜比簡單模型的高分多", _gap_text(report.over_simple))
    print("參考（不影響結論）")
    print("  全部都做", _average_text(report.everything))
    print("  簡單模型高分", _average_text(report.simple_high))
    for name, item in groups.items():
        print(f"  {name}", _average_text(item))


def _progress(year: int, seed: int, epochs: tuple[int, int], state: ModelState) -> None:
    print(f"  {year} 種子 {seed}：停在第 {epochs} 輪", flush=True)


def _keep_model(year: int, seed: int, epochs: tuple[int, int], state: ModelState) -> None:
    _progress(year, seed, epochs, state)
    DETAIL_FOLDER.mkdir(parents=True, exist_ok=True)
    torch.save(state, DETAIL_FOLDER / f"model_{year}_{seed}.pt")


def _save_trades(items: Results, fills: Fills, event: np.ndarray) -> None:
    columns: dict[str, Any] = {
        "symbol": [DEVELOPMENT.digests[int(number)][0] for number in items.symbol],
        "opened_at": [datetime.fromtimestamp(t, UTC) for t in fills.opened_at[event]],
        "closed_at": [datetime.fromtimestamp(t, UTC) for t in fills.closed_at[event]],
        "exit_reason": [Exit(int(reason)).name.lower() for reason in fills.reason[event]],
        "atr": fills.unit[event],
        "entry": fills.entry[event],
        "exit": fills.exit[event],
    }
    names = ("side", "gross_r", "net_r", "net", "simple", "net_high", "simple_high")
    columns.update({name: getattr(items, name) for name in names})
    pl.DataFrame(columns).write_parquet(DETAIL_FOLDER / "trades.parquet")


def _save(report: Report, groups: Mapping[str, Average | None]) -> None:
    content: dict[str, Any] = {
        "version": spec.VERSION,
        "fingerprint": spec.fingerprint(),
        "model_fingerprint": net_spec.fingerprint(),
        "finished_at": datetime.now(UTC).isoformat(),
        "torch": torch.__version__,
        "device": pick_device().type,
        "system": platform.system(),
        "verdict": judge(report, spec.PASS_RULE),
        "checks": checks(report, spec.PASS_RULE),
        "report": asdict(report),
        "reference": {name: None if x is None else asdict(x) for name, x in groups.items()},
    }
    text = json.dumps(content, ensure_ascii=False, indent=2)
    with RESULT_FILE.open("x", encoding="utf-8") as file:
        file.write(text)


def execute(fake: FakeLabels | None) -> None:
    device = pick_device()
    print("裝置", device, torch.cuda.get_device_name(0) if device.type == "cuda" else "")
    print("指紋", spec.fingerprint())
    data, fills, symbol = load()
    net = net_spec.NET
    keep: KeepModel = _keep_model
    if fake is not None:
        data = with_fake_labels(data, fake, FAKE_SEED)
        fills = with_outcomes(fills, data.event_hit)
        net, keep = replace(net, seeds=net.seeds[:1]), _progress
    print(f"{spec.TIMEFRAME.value} {len(data.time)} 根 K 線、{len(data.event_hit)} 次型態")
    found = predict(data, net, net_spec.TEST_YEARS, device, keep)
    items = collect(data, (net_r(fills, spec.COSTS), gross_r(fills)), symbol, found)
    report, groups = report_on(items), reference(items, fills, found.event)
    if fake is None:
        # 先存檔再顯示：看到結果之後就不會因為存檔失敗而需要重跑
        _save_trades(items, fills, found.event)
        _save(report, groups)
    show(report, groups)
    if fake is None:
        print("\n結果已存到", RESULT_FILE.relative_to(ROOT))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    actions = parser.add_subparsers(dest="action", required=True)
    check = actions.add_parser("check", help="用假答案檢查方法，不會看到真正的結果")
    check.add_argument("labels", type=FakeLabels, choices=list(FakeLabels))
    actions.add_parser("run", help="正式執行")
    options = parser.parse_args()
    if options.action == "run" and RESULT_FILE.exists():
        sys.exit(f"{spec.VERSION} 已經跑過：{RESULT_FILE.relative_to(ROOT)}。同一版不能重跑。")
    try:
        execute(options.labels if options.action == "check" else None)
    except ResearchDataError as exc:
        sys.exit(str(exc))


if __name__ == "__main__":
    main()
