"""訓練分辨所有型態是否有效的神經網路。說明與及格標準：docs/concepts/PATTERN_NET_ALL.md。

python -m scripts.train_pattern_net_all check coin --timeframe 4H   # 假答案，可以重複跑
python -m scripts.train_pattern_net_all run                         # 正式訓練，只能跑一次

只讀開發資料，不讀封存資料、不連資料庫。需要 PyTorch（ml/.venv）。
"""

import argparse
import json
import sys
import time
from collections.abc import Sequence
from dataclasses import asdict, replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import numpy as np
import torch

from app.core.timeframes import Timeframe
from app.modules.pattern_net.evaluation import Gap
from app.modules.pattern_net.spec import NET, TEST_YEARS, NetSpec
from app.modules.pattern_net.trainer import pick_device
from app.modules.pattern_net_all import spec
from app.modules.pattern_net_all.dataset import (
    FakeLabels,
    Labelled,
    build,
    join,
    with_fake_labels,
)
from app.modules.pattern_net_all.evaluation import (
    Judgement,
    Key,
    KindReport,
    KindScores,
    Verdict,
    judge,
    report_on,
)
from app.modules.pattern_net_all.experiment import run
from app.modules.pattern_net_all.trainer import Trained
from app.modules.pattern_study.scoring import Effect
from app.modules.research.catalog import DEVELOPMENT
from app.services.research_data import ResearchDataError, load_development

ROOT = Path(__file__).resolve().parents[2]
FOLDER = ROOT / "ml" / "experiments" / "pattern_net_all"
RESULT_FILE = FOLDER / f"{spec.VERSION}.json"
MODELS = FOLDER / spec.VERSION
FAKE_SEED = 11
LABELS = {
    Verdict.HIGH_PROBABILITY: "能高機率分辨（候選，要用新行情驗證）",
    Verdict.USEFUL: "分得出好壞，但不到高機率",
    Verdict.NO_EVIDENCE: "沒有證據",
    Verdict.INSUFFICIENT: "樣本不足，不判斷",
}


def load(timeframe: Timeframe) -> Labelled:
    return join(
        [
            build(
                load_development(ROOT / "data", symbol, digest),
                timeframe,
                DEVELOPMENT.start,
                DEVELOPMENT.end,
                NET.window,
            )
            for symbol, digest in DEVELOPMENT.digests
        ]
    )


def _gap_text(gap: Gap | None) -> str:
    if gap is None:
        return "不能計算"
    value, low, high = (100 * item for item in (gap.value, gap.low, gap.high))
    return f"{value:+.1f}（{low:+.1f}～{high:+.1f}）p={gap.p_value:.3f}"


def _rate_text(top: Effect | None) -> str:
    if top is None:
        return "沒有"
    limits = "" if top.low is None else f"（{top.low:.1%}～{top.high:.1%}）"
    return f"{top.count} 次命中 {top.hit_rate:.1%}{limits}"


def show(key: Key, item: KindReport, judgement: Judgement) -> None:
    report, high, everything = item.report, item.report.high_effect, item.report.all_effect
    marks = " ".join(f"{n}{'○' if ok else '×'}" for n, ok in judgement.checks.items())
    p_value = "—" if judgement.adjusted_p is None else f"{judgement.adjusted_p:.3f}"
    print(f"\n{key[0].value} {key[1].value}：{LABELS[judgement.verdict]}")
    print(f"  {marks}｜測試期 {report.count} 次，修正後 p={p_value}")
    if everything is not None:
        numbers = (everything.hit_rate, everything.expected_rate)
        print("  全部命中 {:.1%}，隨機 {:.1%}".format(*numbers))
    print("  高分減低分", _gap_text(report.net_gap), "｜簡單模型", _gap_text(report.simple_gap))
    if high is not None and high.low is not None and high.high is not None:
        numbers = (100 * high.difference, 100 * high.low, 100 * high.high)
        print("  高分比隨機 {:+.1f}（{:+.1f}～{:+.1f}）".format(*numbers))
    years = " ".join(
        f"{year}:{'—' if gap is None else f'{100 * gap:+.1f}'}"
        for year, gap in report.year_gaps.items()
    )
    print("  逐年", years, f"｜AUC {report.net_auc:.3f}、簡單 {report.simple_auc:.3f}")
    print("  最高兩成", _rate_text(item.net_top), "｜簡單模型", _rate_text(item.simple_top))


def _keeper(timeframe: Timeframe, folder: Path | None) -> Any:
    started = time.monotonic()

    def keep(year: int, seed: int, trained: Trained) -> None:
        seconds = time.monotonic() - started
        print(f"  {timeframe.value} {year} 種子 {seed}：停在 {trained.epochs}，{seconds:.0f} 秒")
        if folder is not None:
            content = {
                "state": trained.state,
                "mean": torch.from_numpy(trained.scaler.mean),
                "std": torch.from_numpy(trained.scaler.std),
            }
            torch.save(content, folder / f"{timeframe.value}-{year}-{seed}.pt")

    return keep


def _save_tested(timeframe: Timeframe, tested: dict[spec.Kind, KindScores], folder: Path) -> None:
    """測試期每一次的分數與結果，之後查核用。"""
    arrays = {}
    for kind, item in tested.items():
        for name, value in asdict(item.scored).items():
            arrays[f"{kind.value}.{name}"] = value
        arrays[f"{kind.value}.net_top"] = item.net_top
        arrays[f"{kind.value}.simple_top"] = item.simple_top
    np.savez_compressed(folder / f"{timeframe.value}-test.npz", **arrays)


def train(
    timeframes: Sequence[Timeframe], net: NetSpec, fake: FakeLabels | None, folder: Path | None
) -> dict[Key, KindReport]:
    device = pick_device()
    print("裝置", device, "指紋", spec.fingerprint())
    reports: dict[Key, KindReport] = {}
    for timeframe in timeframes:
        items = load(timeframe)
        if fake is not None:
            items = with_fake_labels(items, fake, FAKE_SEED)
        print(timeframe.value, f"{len(items.data.time)} 根 K 線、{len(items.kinds)} 個時刻")
        keep = _keeper(timeframe, folder)
        tested = run(items, net, TEST_YEARS, device, spec.PASS_RULE, keep)
        if folder is not None:
            _save_tested(timeframe, tested, folder)
        reports.update({(timeframe, kind): report_on(item) for kind, item in tested.items()})
    return reports


def _save(reports: dict[Key, KindReport], judged: dict[Key, Judgement]) -> None:
    content: dict[str, Any] = {
        "version": spec.VERSION,
        "fingerprint": spec.fingerprint(),
        "finished_at": datetime.now(UTC).isoformat(),
        "torch": torch.__version__,
        "device": pick_device().type,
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
    check.add_argument("--timeframe", type=Timeframe, choices=spec.TIMEFRAMES)
    actions.add_parser("run", help="正式訓練")
    options = parser.parse_args()
    fake = options.labels if options.action == "check" else None
    chosen = getattr(options, "timeframe", None)
    timeframes = (chosen,) if chosen else spec.TIMEFRAMES
    net = NET if fake is None else replace(NET, seeds=NET.seeds[:1])
    folder = None
    if fake is None:
        if RESULT_FILE.exists():
            sys.exit(f"{spec.VERSION} 已經跑過，同一版不能重跑")
        folder = MODELS
        folder.mkdir(parents=True, exist_ok=True)
    try:
        reports = train(timeframes, net, fake, folder)
    except ResearchDataError as exc:
        sys.exit(str(exc))
    judged = judge(reports, spec.JUDGED, spec.PASS_RULE)
    if fake is None:
        _save(reports, judged)
    for key, item in reports.items():
        show(key, item, judged[key])


if __name__ == "__main__":
    main()
