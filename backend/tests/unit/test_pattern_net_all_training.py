"""加入型態資訊的網路與訓練流程。只在裝了 PyTorch 的訓練環境執行。"""

import json
import sys
from dataclasses import replace
from pathlib import Path

import numpy as np
import pytest

torch = pytest.importorskip("torch", reason="需要 PyTorch：請用 ml/.venv 執行")

from app.modules.pattern_net.folds import split_by_year  # noqa: E402
from app.modules.pattern_net_all.dataset import Labelled  # noqa: E402
from app.modules.pattern_net_all.experiment import run  # noqa: E402
from app.modules.pattern_net_all.spec import KINDS, PASS_RULE, Kind  # noqa: E402
from app.modules.pattern_net_all.trainer import AllTrainer, Scaler  # noqa: E402
from scripts import train_pattern_net_all as script  # noqa: E402
from tests.unit.test_pattern_net_training import CPU, SPEC, STAGE, YEAR, synthetic  # noqa: E402

LONG = replace(SPEC, finetune=replace(STAGE, max_epochs=30, patience=5))


def by_number(seed: int = 1) -> Labelled:
    """答案只和型態的數字有關：FVG 數字大才會中，OB 相反，K 線圖形沒有用。"""
    data = synthetic(seed, count=9000)
    count = len(data.event_row)
    rng = np.random.default_rng(seed)
    kinds = np.zeros((count, len(KINDS)), dtype=bool)
    is_fvg = rng.random(count) < 0.5
    kinds[is_fvg, KINDS.index(Kind.FVG)] = True
    kinds[~is_fvg, KINDS.index(Kind.ORDER_BLOCK)] = True
    number = rng.normal(size=count)
    up = (rng.random(len(data.up)) < 0.5).astype(np.float32)
    features = np.stack([number, np.where(is_fvg, 3.0, np.nan)], axis=1).astype(np.float32)
    hit = ((number > 0) == is_fvg).astype(np.float32)
    data = replace(data, up=up, down=1 - up, event_hit=hit, event_features=features)
    return Labelled(data, kinds)


def test_learns_different_rules_for_different_patterns() -> None:
    seen: list[tuple[int, int]] = []
    keep = lambda year, seed, trained: seen.append((year, seed))  # noqa: E731
    result = run(by_number(), LONG, [YEAR], CPU, PASS_RULE, keep)
    assert set(result) == {Kind.FVG, Kind.ORDER_BLOCK} and seen == [(YEAR, 1)]
    for item in result.values():
        assert item.scored.hit[item.scored.net_high].mean() > 0.85
        assert item.scored.hit[~item.scored.net_high].mean() < 0.15


def test_missing_numbers_are_marked_not_guessed() -> None:
    items = by_number()
    scaler = Scaler.fit(items.data.event_features)
    extras = scaler.extras(items)
    known = extras[:, len(KINDS) + 1] == 1
    assert np.array_equal(known, items.kinds[:, KINDS.index(Kind.FVG)])
    assert (extras[~known, -1] == 0).all() and np.isfinite(extras).all()
    assert abs(extras[:, len(KINDS) + 2].mean()) < 0.01


@pytest.mark.leakage
def test_the_test_year_does_not_affect_the_model() -> None:
    items = by_number()
    data = items.data
    bars = split_by_year(data.time, data.horizon_seconds, YEAR).test
    events = split_by_year(data.time[data.event_row], data.horizon_seconds, YEAR).test
    changed = replace(
        data,
        up=np.where(bars, 1 - data.up, data.up),
        down=np.where(bars, 1 - data.down, data.down),
        event_hit=np.where(events, 1 - data.event_hit, data.event_hit),
        event_features=np.where(events[:, None], 9.0, data.event_features).astype(np.float32),
    )
    first = AllTrainer(items, SPEC, CPU).train(YEAR, 1)
    second = AllTrainer(replace(items, data=changed), SPEC, CPU).train(YEAR, 1)
    assert np.array_equal(first.scores[~events], second.scores[~events])
    assert np.array_equal(first.scaler.mean, second.scaler.mean)
    assert all(torch.equal(first.state[name], second.state[name]) for name in first.state)


def test_official_run_saves_everything_and_refuses_a_second_time(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(script, "ROOT", tmp_path)
    monkeypatch.setattr(script, "RESULT_FILE", tmp_path / "2.0.0.json")
    monkeypatch.setattr(script, "MODELS", tmp_path / "2.0.0")
    monkeypatch.setattr(script, "NET", SPEC)
    monkeypatch.setattr(script, "TEST_YEARS", (YEAR,))
    monkeypatch.setattr(script, "load", lambda timeframe: by_number())
    monkeypatch.setattr(script, "pick_device", lambda: CPU)
    monkeypatch.setattr(sys, "argv", ["train", "run"])
    script.main()
    saved = json.loads((tmp_path / "2.0.0.json").read_text(encoding="utf-8"))
    assert saved["fingerprint"] == script.spec.fingerprint()
    assert set(saved["results"]) == {"1H fvg", "1H order_block", "4H fvg", "4H order_block"}
    assert saved["results"]["4H order_block"]["verdict"] == "insufficient"
    names = {item.name for item in (tmp_path / "2.0.0").iterdir()}
    assert names == {"1H-2023-1.pt", "4H-2023-1.pt", "1H-test.npz", "4H-test.npz"}
    assert "最高兩成" in capsys.readouterr().out
    with pytest.raises(SystemExit):
        script.main()
