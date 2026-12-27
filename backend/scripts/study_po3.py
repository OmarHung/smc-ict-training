"""檢驗 Power of Three 準不準。定義與標準：docs/concepts/PO3_STUDY.md。

python -m scripts.study_po3 check   # 假答案與隨機事件：確認方法不會誤判，不會看到 PO3 的結果
python -m scripts.study_po3 run     # 正式計算，只能做一次

只讀開發資料，不讀封存資料、不連資料庫。
"""

import argparse
import json
import sys
from collections.abc import Sequence
from dataclasses import asdict, dataclass, replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import numpy as np
from numpy.typing import NDArray

from app.modules.pattern_study.po3 import (
    Po3,
    displacement_sides,
    find_po3,
    in_window,
    local_times,
)
from app.modules.pattern_study.po3_scoring import (
    Market,
    Outcomes,
    Report,
    Verdict,
    checks,
    effect_of,
    judge,
    report_on,
)
from app.modules.pattern_study.scoring import Effect
from app.modules.research.catalog import DEVELOPMENT
from app.modules.smc.types import Bar
from app.services.research_data import ResearchDataError, load_development

VERSION = "1.0.0"
ROOT = Path(__file__).resolve().parents[2]
RESULT_FILE = ROOT / "ml" / "experiments" / "po3" / f"{VERSION}.json"
CHECK_ROUNDS = 200
LABELS = {
    Verdict.PASSED: "通過：是候選（不代表能獲利）",
    Verdict.ONLY_DISPLACEMENT: "只是 Displacement 的功勞：PO3 的條件沒有額外幫助",
    Verdict.NO_EVIDENCE: "沒有證據",
    Verdict.INSUFFICIENT: "樣本不足",
}


@dataclass(frozen=True, slots=True, eq=False)
class Study:
    """一個商品：PO3、對照用的 Displacement，以及可以當隨機時刻的 K 線。"""

    symbol: str
    market: Market
    years: list[int]
    events: list[Po3]
    others: list[tuple[int, int]]
    pool: NDArray[np.int64]


def prepare(symbol: str, bars: Sequence[Bar]) -> Study:
    market, times, sides = Market(bars), local_times(bars), displacement_sides(bars)
    usable = market.allowed(DEVELOPMENT.start.timestamp())
    events = [item for item in find_po3(bars, times, sides) if usable[item.index]]
    pool = np.flatnonzero(usable & in_window(times))
    taken = {item.index for item in events}
    others = [(int(i), int(sides[i])) for i in pool if sides[i] and int(i) not in taken]
    return Study(symbol, market, [item.day.year for item in times], events, others, pool)


def load() -> list[Study]:
    return [
        prepare(symbol, load_development(ROOT / "data", symbol, digest))
        for symbol, digest in DEVELOPMENT.digests
    ]


def _others(studies: Sequence[Study]) -> list[Outcomes]:
    return [item.market.score(item.others, item.pool, item.years) for item in studies]


def check(studies: Sequence[Study]) -> None:
    """PO3 的位置只配假答案；真正的答案只用在隨機挑選的時刻與 Displacement。"""
    rng = np.random.default_rng(11)
    count = sum(len(item.events) for item in studies)
    print(f"PO3 {count} 次、其他 Displacement {sum(len(item.others) for item in studies)} 次")
    others = Outcomes.join(_others(studies))
    blocks = np.concatenate(
        [item.market.moments[[e.index for e in item.events]] // (7 * 86400) for item in studies]
    ).astype(np.int64)
    years = np.concatenate([[item.years[e.index] for e in item.events] for item in studies])
    sides = np.concatenate([[e.side for e in item.events] for item in studies])
    coin = replace(
        others,
        hit=(rng.random(len(others.hit)) < 0.5).astype(float),
        expected=np.full(len(others.hit), 0.5),
    )
    for name, chance in (("丟硬幣", 0.5), ("埋入 65%", 0.65), ("埋入 60%", 0.60)):
        found = []
        for _ in range(CHECK_ROUNDS):
            hit = (rng.random(count) < chance).astype(float)
            fake = Outcomes(hit, np.full(count, 0.5), blocks, years.astype(np.int64), sides)
            found.append(judge(report_on(fake, coin)))
        share = sum(item is Verdict.PASSED for item in found) / CHECK_ROUNDS
        print(f"  {name}：{CHECK_ROUNDS} 次裡 {share:.1%} 通過")
    second = third = 0
    for _ in range(CHECK_ROUNDS):
        picks = [rng.choice(item.pool, len(item.events)) for item in studies]
        chosen = [[(int(i), int(rng.choice([-1, 1]))) for i in group] for group in picks]
        random = Outcomes.join(
            [
                s.market.score(group, s.pool, s.years)
                for s, group in zip(studies, chosen, strict=True)
            ]
        )
        second += checks(report_on(random, coin))[2]
        mask = np.zeros(len(others.hit), dtype=bool)
        mask[rng.choice(len(mask), count, replace=False)] = True
        third += checks(report_on(others.pick(mask), others.pick(~mask)))[3]
    print(f"  隨機時刻當成 PO3：{second / CHECK_ROUNDS:.1%} 誤判標準 2（應該約 2.5%）")
    print(f"  隨機的 Displacement 當成 PO3：{third / CHECK_ROUNDS:.1%} 誤判標準 3（應該約 2.5%）")


def _effect_text(item: Effect | None) -> str:
    if item is None:
        return "沒有事件"
    limits = "—"
    if item.low is not None and item.high is not None:
        limits = f"{100 * item.low:+.1f}～{100 * item.high:+.1f}"
    p_value = "—" if item.p_value is None else f"{item.p_value:.3f}"
    return (
        f"{item.count} 次 命中 {item.hit_rate:.1%} 隨機 {item.expected_rate:.1%} "
        f"差 {100 * item.difference:+.1f}（{limits}）p={p_value}"
    )


def show(report: Report, groups: dict[str, Effect | None], reached: float) -> None:
    passed = {key: "符合" if ok else "不符合" for key, ok in checks(report).items()}
    print(f"\n結論：{LABELS[judge(report)]}")
    print("單位是百分點，括號是 95% 區間")
    print(f"  1 {passed[1]}｜有結果的次數；另外 {report.unanswered} 次 24 小時內沒有結果")
    print(f"  2 {passed[2]}｜PO3", _effect_text(report.effect))
    print("     其他 Displacement", _effect_text(report.others))
    gap = report.over_others
    if gap is not None:
        value, low, high = (100 * item for item in (gap.value, gap.low, gap.high))
        text = f"{value:+.1f}（{low:+.1f}～{high:+.1f}）p={gap.p_value:.3f}"
        print(f"  3 {passed[3]}｜比其他 Displacement 多", text)
    years = " ".join(f"{year}:{100 * value:+.1f}" for year, value in report.by_year.items())
    print(f"  4 {passed[4]}｜逐年", years)
    recent = "—" if report.recent is None else f"{100 * report.recent:+.1f}"
    print(f"  5 {passed[5]}｜2023 年以後", recent)
    print("參考（不影響結論）")
    for name, item in groups.items():
        print(f"  {name}", _effect_text(item))
    print(f"  24 小時內到達盤整區間另一端：{reached:.1%}")


def run(studies: Sequence[Study]) -> None:
    scored = [
        item.market.score([(e.index, e.side) for e in item.events], item.pool, item.years)
        for item in studies
    ]
    items = Outcomes.join(scored)
    report = report_on(items, Outcomes.join(_others(studies)))
    known = items.answered
    groups = {
        "做多": effect_of(known.pick(known.side > 0)),
        "做空": effect_of(known.pick(known.side < 0)),
        **{s.symbol: effect_of(o.answered) for s, o in zip(studies, scored, strict=True)},
    }
    reached = [s.market.reaches(e.index, e.side, e.target) for s in studies for e in s.events]
    share = float(np.mean(reached))
    content: dict[str, Any] = {
        "version": VERSION,
        "digests": dict(DEVELOPMENT.digests),
        "finished_at": datetime.now(UTC).isoformat(),
        "verdict": judge(report),
        "checks": checks(report),
        "report": asdict(report),
        "reference": {name: None if x is None else asdict(x) for name, x in groups.items()},
        "reached_other_side": share,
    }
    RESULT_FILE.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(content, ensure_ascii=False, indent=2)
    with RESULT_FILE.open("x", encoding="utf-8") as file:
        file.write(text)
    show(report, groups, share)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("check", "run"))
    action = parser.parse_args().action
    if action == "run" and RESULT_FILE.exists():
        sys.exit(f"{VERSION} 已經計算過，不能重做")
    try:
        studies = load()
    except ResearchDataError as exc:
        sys.exit(str(exc))
    if action == "check":
        check(studies)
    else:
        run(studies)


if __name__ == "__main__":
    main()
