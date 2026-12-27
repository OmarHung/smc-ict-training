"""訓練看 K 線的小型神經網路。說明與及格標準：docs/concepts/PATTERN_NET.md。

python -m scripts.train_pattern_net check coin      # 假答案：應該沒有證據
python -m scripts.train_pattern_net check planted   # 假答案：應該抓得到
python -m scripts.train_pattern_net run             # 正式訓練，只能跑一次

只讀開發資料，不讀封存資料、不連資料庫。需要 PyTorch（見說明文件）。
"""

import argparse
import json
import platform
import sys
import time
from collections.abc import Sequence
from dataclasses import asdict, replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import torch

from app.core.timeframes import Timeframe
from app.modules.pattern_net import spec
from app.modules.pattern_net.checks import FakeLabels, with_fake_labels
from app.modules.pattern_net.dataset import Dataset, build, combine
from app.modules.pattern_net.evaluation import Gap, Report, Verdict, evaluate, judge
from app.modules.pattern_net.experiment import run
from app.modules.pattern_net.trainer import pick_device
from app.modules.research.catalog import DEVELOPMENT, PATTERNS
from app.services.research_data import ResearchDataError, load_development

ROOT = Path(__file__).resolve().parents[2]
RESULT_FILE = ROOT / "ml" / "experiments" / "pattern_net" / f"{spec.VERSION}.json"
CHECK_SEEDS = spec.NET.seeds[:1]
FAKE_SEED = 11
LABELS = {
    Verdict.CANDIDATE: "候選：分得出高低，也比簡單模型好",
    Verdict.SIMPLE_IS_ENOUGH: "分得出高低，但沒有比簡單模型好：不需要神經網路",
    Verdict.NO_EVIDENCE: "沒有證據顯示模型有用",
    Verdict.INSUFFICIENT: "樣本不足",
}


def load(timeframe: Timeframe) -> Dataset:
    return combine(
        [
            build(
                load_development(ROOT / "data", symbol, digest),
                timeframe,
                PATTERNS[spec.PATTERN],
                DEVELOPMENT.start,
                DEVELOPMENT.end,
                spec.NET.window,
            )
            for symbol, digest in DEVELOPMENT.digests
        ]
    )


def _gap_text(gap: Gap | None) -> str:
    if gap is None:
        return "不能計算"
    value, low, high = (100 * item for item in (gap.value, gap.low, gap.high))
    return f"{value:+.1f}（{low:+.1f}～{high:+.1f}）p={gap.p_value:.3f}"


def show(timeframe: Timeframe, report: Report, verdict: Verdict, adjusted_p: float) -> None:
    print(f"\n{timeframe.value}：{LABELS[verdict]}（修正後 p={adjusted_p:.3f}）")
    print(f"  測試期 {report.count} 次，高分占 {report.high_share:.0%}；以下單位是百分點")
    print("  神經網路：高分減低分", _gap_text(report.net_gap))
    print("  簡單模型：高分減低分", _gap_text(report.simple_gap))
    print("  神經網路比簡單模型多", _gap_text(report.net_over_simple))
    years = " ".join(
        f"{year}:{'—' if gap is None else f'{100 * gap:+.1f}'}"
        for year, gap in report.year_gaps.items()
    )
    print("  逐年", years)
    for name, effect in (("高分", report.high_effect), ("全部", report.all_effect)):
        if effect is not None and effect.low is not None and effect.high is not None:
            numbers = (100 * item for item in (effect.difference, effect.low, effect.high))
            print("  {}比隨機 {:+.1f}（{:+.1f}～{:+.1f}）".format(name, *numbers))
    print(f"  AUC 神經網路 {report.net_auc}、簡單模型 {report.simple_auc}")


def train(
    timeframes: Sequence[Timeframe], net: spec.NetSpec, fake: FakeLabels | None
) -> list[Report]:
    device = pick_device()
    print("裝置", device, torch.cuda.get_device_name(0) if device.type == "cuda" else "")
    reports = []
    for timeframe in timeframes:
        data = load(timeframe)
        if fake is not None:
            data = with_fake_labels(data, fake, FAKE_SEED)
        print(timeframe.value, f"{len(data.time)} 根 K 線、{len(data.event_hit)} 次型態")
        started = time.monotonic()

        def progress(year: int, seed: int, epochs: tuple[int, int], begun: float = started) -> None:
            seconds = time.monotonic() - begun
            print(f"  {year} 種子 {seed}：停在第 {epochs} 輪，累計 {seconds:.0f} 秒", flush=True)

        reports.append(evaluate(run(data, net, spec.TEST_YEARS, device, progress)))
    return reports


def _save(reports: Sequence[Report], verdicts: Sequence[tuple[Verdict, float]]) -> None:
    content: dict[str, Any] = {
        "version": spec.VERSION,
        "fingerprint": spec.fingerprint(),
        "finished_at": datetime.now(UTC).isoformat(),
        "torch": torch.__version__,
        "device": pick_device().type,
        "system": platform.system(),
        "results": {
            timeframe.value: {"verdict": verdict, "adjusted_p": p, **asdict(report)}
            for timeframe, report, (verdict, p) in zip(
                spec.TIMEFRAMES, reports, verdicts, strict=True
            )
        },
    }
    RESULT_FILE.parent.mkdir(parents=True, exist_ok=True)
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
    if options.action == "run" and RESULT_FILE.exists():
        sys.exit(f"{spec.VERSION} 已經跑過：{RESULT_FILE.relative_to(ROOT)}。同一版不能重跑。")
    fake = options.labels if options.action == "check" else None
    chosen = getattr(options, "timeframe", None)
    timeframes = (chosen,) if chosen else spec.TIMEFRAMES
    net = spec.NET if fake is None else replace(spec.NET, seeds=CHECK_SEEDS)
    try:
        reports = train(timeframes, net, fake)
    except ResearchDataError as exc:
        sys.exit(str(exc))
    verdicts = judge(reports, spec.PASS_RULE)
    for timeframe, report, (verdict, p) in zip(timeframes, reports, verdicts, strict=True):
        show(timeframe, report, verdict, p)
    if fake is None:
        _save(reports, verdicts)


if __name__ == "__main__":
    main()
