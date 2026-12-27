"""加入資金與買賣力道的神經網路。說明與及格標準：docs/concepts/PATTERN_NET_FLOW.md。

python -m scripts.train_pattern_net_flow check flow --timeframe 4H   # 假答案，可以重複跑
python -m scripts.train_pattern_net_flow run                         # 正式訓練，只能跑一次

只讀開發資料與 data/raw/market_flow，不讀封存資料、不連資料庫。需要 PyTorch（ml/.venv）。
"""

import argparse
import json
import sys
import time
from collections.abc import Sequence
from dataclasses import asdict, fields, replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import numpy as np
import torch

from app.core.timeframes import Timeframe
from app.modules.pattern_net.evaluation import Gap, Scored
from app.modules.pattern_net.spec import NET, TEST_YEARS, NetSpec
from app.modules.pattern_net.trainer import pick_device
from app.modules.pattern_net_all.evaluation import Judgement, Verdict
from app.modules.pattern_net_all.spec import TIMEFRAMES, Kind
from app.modules.pattern_net_all.trainer import Trained
from app.modules.pattern_net_flow import spec
from app.modules.pattern_net_flow.dataset import (
    FakeLabels,
    Pair,
    build,
    join_pairs,
    with_fake_labels,
)
from app.modules.pattern_net_flow.evaluation import (
    Benefit,
    FlowReport,
    Key,
    KindResult,
    judge,
    judge_benefit,
    report_flow,
)
from app.modules.pattern_net_flow.experiment import run
from app.modules.pattern_net_flow.flow import FlowDataError, load_frames
from app.modules.pattern_study.scoring import Effect
from app.modules.research.catalog import DEVELOPMENT
from app.services.research_data import ResearchDataError, load_development

ROOT = Path(__file__).resolve().parents[2]
FOLDER = ROOT / "ml" / "experiments" / "pattern_net_flow"
RESULT_FILE = FOLDER / f"{spec.VERSION}.json"
MODELS = FOLDER / spec.VERSION
FAKE_SEED = 11
LABELS = {
    Verdict.HIGH_PROBABILITY: "能高機率分辨（候選，要用新行情驗證）",
    Verdict.USEFUL: "分得出好壞，但不到高機率",
    Verdict.NO_EVIDENCE: "沒有證據",
    Verdict.INSUFFICIENT: "樣本不足，不判斷",
}


def load(timeframe: Timeframe) -> Pair:
    return join_pairs(
        [
            build(
                load_development(ROOT / "data", symbol, digest),
                timeframe,
                DEVELOPMENT.start,
                DEVELOPMENT.end,
                NET.window,
                load_frames(ROOT / "data" / "raw" / "market_flow", spec.SYMBOLS[symbol]),
            )
            for symbol, digest in DEVELOPMENT.digests
        ]
    )


def _gap(gap: Gap | None) -> str:
    if gap is None:
        return "不能計算"
    value, low, high = (100 * item for item in (gap.value, gap.low, gap.high))
    return f"{value:+.1f}（{low:+.1f}～{high:+.1f}）p={gap.p_value:.3f}"


def _rate(top: Effect | None) -> str:
    if top is None:
        return "沒有"
    limits = "" if top.low is None else f"（{top.low:.1%}～{top.high:.1%}）"
    return f"{top.count} 次 {top.hit_rate:.1%}{limits}"


def _number(value: float | None, scale: float = 1.0) -> str:
    return "—" if value is None else f"{scale * value:+.2f}"


def show(key: Key, item: FlowReport, judgement: Judgement) -> None:
    report = item.kind.report
    marks = " ".join(f"{n}{'○' if ok else '×'}" for n, ok in judgement.checks.items())
    p_value = "—" if judgement.adjusted_p is None else f"{judgement.adjusted_p:.3f}"
    print(f"\n{key[0].value} {key[1].value}：{LABELS[judgement.verdict]}")
    print(f"  {marks}｜測試期 {report.count} 次，修正後 p={p_value}")
    for name, effect in (("全部", report.all_effect), ("高分", report.high_effect)):
        if effect is not None and effect.low is not None and effect.high is not None:
            numbers = (100 * x for x in (effect.difference, effect.low, effect.high))
            text = "比隨機 {:+.1f}（{:+.1f}～{:+.1f}）".format(*numbers)
            print(f"  {name}成立 {effect.hit_rate:.1%}", text)
    print("  高分減低分", _gap(report.net_gap), "｜簡單模型", _gap(report.simple_gap))
    years = " ".join(f"{y}:{_number(gap, 100)}" for y, gap in report.year_gaps.items())
    print("  逐年", years, "｜近兩年合計", _number(item.recent_gap, 100))
    print("  最高兩成", _rate(item.kind.net_top), "｜簡單模型", _rate(item.kind.simple_top))
    print(f"  平均 R：高分 {_number(item.high_net_r)}、最高兩成 {_number(item.top_net_r)}")
    print("  沒有新資料的模型", _gap(item.versus.simple_gap), end="")
    print("；新版多", _gap(item.versus.net_over_simple), f"｜AUC {report.net_auc:.3f}")


def show_benefit(timeframe: Timeframe, item: Benefit) -> None:
    label = "有用" if item.is_useful else "沒有證據顯示有用"
    print(f"\n{timeframe.value} 新資料：{label}（修正後 p={item.adjusted_p:.3f}）")
    print("  全部型態合計：新版", _gap(item.report.net_gap), "｜沒有新資料", end=" ")
    print(_gap(item.report.simple_gap), "｜新版多", _gap(item.report.net_over_simple))
    print(f"  AUC 新版 {item.report.net_auc:.3f}、沒有新資料 {item.report.simple_auc:.3f}")


def _keeper(timeframe: Timeframe, folder: Path | None) -> Any:
    started = time.monotonic()

    def keep(name: str, year: int, seed: int, trained: Trained) -> None:
        seconds = time.monotonic() - started
        print(f"  {timeframe.value} {name} {year} 種子 {seed}：{trained.epochs}，{seconds:.0f} 秒")
        if folder is not None:
            content = {
                "state": trained.state,
                "mean": torch.from_numpy(trained.scaler.mean),
                "std": torch.from_numpy(trained.scaler.std),
            }
            torch.save(content, folder / f"{timeframe.value}-{name}-{year}-{seed}.pt")

    return keep


def _save_tested(
    timeframe: Timeframe, tested: dict[Kind, KindResult], pooled: Scored, folder: Path
) -> None:
    """測試期每一次的分數與結果，之後查核用。"""
    arrays = {f"all.{f.name}": getattr(pooled, f.name) for f in fields(Scored)}
    for kind, item in tested.items():
        for part, scored in (("simple", item.scores.scored), ("plain", item.versus)):
            for f in fields(Scored):
                arrays[f"{kind.value}.{part}.{f.name}"] = getattr(scored, f.name)
        arrays[f"{kind.value}.net_top"] = item.scores.net_top
        arrays[f"{kind.value}.net_r"] = item.net_r
    np.savez_compressed(folder / f"{timeframe.value}-test.npz", **arrays)


def train(
    timeframes: Sequence[Timeframe], net: NetSpec, fake: FakeLabels | None, folder: Path | None
) -> tuple[dict[Key, FlowReport], dict[Timeframe, Benefit]]:
    device = pick_device()
    print("裝置", device, "指紋", spec.fingerprint())
    reports: dict[Key, FlowReport] = {}
    pooled: dict[Timeframe, Scored] = {}
    for timeframe in timeframes:
        pair = load(timeframe)
        if fake is not None:
            pair = with_fake_labels(pair, fake, FAKE_SEED)
        print(timeframe.value, f"{len(pair.plain.kinds)} 個時刻，另外 {pair.unanswered} 個沒有結果")
        tested, together = run(pair, net, TEST_YEARS, device, _keeper(timeframe, folder))
        if folder is not None:
            _save_tested(timeframe, tested, together, folder)
        pooled[timeframe] = together
        reports.update({(timeframe, kind): report_flow(item) for kind, item in tested.items()})
    return reports, judge_benefit(pooled)


def _save(
    reports: dict[Key, FlowReport],
    judged: dict[Key, Judgement],
    benefits: dict[Timeframe, Benefit],
) -> None:
    content: dict[str, Any] = {
        "version": spec.VERSION,
        "fingerprint": spec.fingerprint(),
        "finished_at": datetime.now(UTC).isoformat(),
        "torch": torch.__version__,
        "device": pick_device().type,
        "benefit": {key.value: asdict(item) for key, item in benefits.items()},
        "results": {
            f"{key[0].value} {key[1].value}": {**asdict(judged[key]), **asdict(item)}
            for key, item in reports.items()
        },
    }
    text = json.dumps(content, ensure_ascii=False, indent=2)
    with RESULT_FILE.open("x", encoding="utf-8") as file:
        file.write(text)
    print("\n結果已存到", RESULT_FILE.relative_to(ROOT))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    actions = parser.add_subparsers(dest="action", required=True)
    check = actions.add_parser("check", help="用假答案檢查方法，不會看到真正的結果")
    check.add_argument("labels", type=FakeLabels, choices=list(FakeLabels))
    check.add_argument("--timeframe", type=Timeframe, choices=TIMEFRAMES)
    actions.add_parser("run", help="正式訓練")
    options = parser.parse_args()
    fake = options.labels if options.action == "check" else None
    chosen = getattr(options, "timeframe", None)
    timeframes = (chosen,) if chosen else TIMEFRAMES
    net = NET if fake is None else replace(NET, seeds=NET.seeds[:1])
    folder = None
    if fake is None:
        if RESULT_FILE.exists():
            sys.exit(f"{spec.VERSION} 已經跑過，同一版不能重跑")
        folder = MODELS
        folder.mkdir(parents=True, exist_ok=True)
    try:
        reports, benefits = train(timeframes, net, fake, folder)
    except (ResearchDataError, FlowDataError) as exc:
        sys.exit(str(exc))
    judged = judge(reports)
    if fake is None:
        _save(reports, judged, benefits)
    for key, item in reports.items():
        show(key, item, judged[key])
    for timeframe, benefit in benefits.items():
        show_benefit(timeframe, benefit)


if __name__ == "__main__":
    main()
