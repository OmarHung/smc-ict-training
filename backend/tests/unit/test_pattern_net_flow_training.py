"""3.0.0 的網路與訓練流程。只在裝了 PyTorch 的訓練環境執行。"""

import json
import sys
from dataclasses import replace
from pathlib import Path

import numpy as np
import pytest

torch = pytest.importorskip("torch", reason="需要 PyTorch：請用 ml/.venv 執行")

from app.modules.pattern_net.dataset import CHANNELS as CHART  # noqa: E402
from app.modules.pattern_net.folds import split_by_year  # noqa: E402
from app.modules.pattern_net_all.dataset import Labelled  # noqa: E402
from app.modules.pattern_net_flow import flow  # noqa: E402
from app.modules.pattern_net_flow.dataset import Pair  # noqa: E402
from app.modules.pattern_net_flow.experiment import run  # noqa: E402
from app.modules.pattern_net_flow.trainer import FlowTrainer  # noqa: E402
from scripts import train_pattern_net_flow as script  # noqa: E402
from tests.unit.test_pattern_net_all_training import by_number  # noqa: E402
from tests.unit.test_pattern_net_training import CPU, SPEC, YEAR  # noqa: E402


def make_pair(seed: int = 1) -> Pair:
    """答案只和最後一根的主動買賣量有關，K 線與型態的數字都沒有用。"""
    plain = by_number(seed)
    data = plain.data
    rng = np.random.default_rng(seed + 5)
    shape = (len(data.time), len(flow.CHANNELS), SPEC.window)
    extra = rng.normal(size=shape).astype(np.float32)
    up = (extra[:, 0, -1] > 0).astype(np.float32)
    hit = np.where(data.event_side > 0, up[data.event_row], 1 - up[data.event_row])
    data = replace(data, up=up, down=1 - up, event_hit=hit.astype(np.float32))
    rich = replace(data, windows=np.concatenate([data.windows, extra], axis=1))
    return Pair(Labelled(rich, plain.kinds), Labelled(data, plain.kinds), 0)


def test_only_the_model_with_new_data_learns_from_it() -> None:
    seen: list[str] = []
    keep = lambda name, year, seed, trained: seen.append(name)  # noqa: E731
    results, pooled = run(make_pair(), SPEC, [YEAR], CPU, keep)
    assert seen == ["flow", "plain"] and len(results) == 2
    assert pooled.hit[pooled.net_high].mean() > 0.9 and pooled.hit[~pooled.net_high].mean() < 0.1
    assert abs(pooled.hit[pooled.simple_high].mean() - 0.5) < 0.1
    for item in results.values():
        assert len(item.net_r) == len(item.versus.hit) == len(item.scores.net_top)
        assert np.array_equal(item.versus.net, item.scores.scored.net)


def test_falling_patterns_see_the_flow_upside_down() -> None:
    items = make_pair().rich
    trainer = FlowTrainer(items, SPEC, CPU)
    row = torch.tensor([5, 5])
    seen: list[torch.Tensor] = []

    def model(windows: torch.Tensor, context: torch.Tensor, extras: torch.Tensor) -> torch.Tensor:
        seen.append(windows)
        return windows[:, 0, 0]

    trainer._logits(model, row, torch.tensor([1, -1]))
    normal, flipped = seen[0][:, len(CHART) :]
    signs = torch.from_numpy(flow.CHANNEL_SIGN)[:, None]
    assert torch.equal(flipped, normal * signs)
    assert torch.equal(seen[0][1, 2], seen[0][0, 3])  # 上影線與下影線互換


@pytest.mark.leakage
def test_the_test_year_does_not_affect_the_model() -> None:
    items = make_pair().rich
    data = items.data
    bars = split_by_year(data.time, data.horizon_seconds, YEAR).test
    events = split_by_year(data.time[data.event_row], data.horizon_seconds, YEAR).test
    changed = replace(
        data,
        windows=np.where(bars[:, None, None], 7.0, data.windows).astype(np.float32),
        up=np.where(bars, 1 - data.up, data.up),
        event_hit=np.where(events, 1 - data.event_hit, data.event_hit),
    )
    first = FlowTrainer(items, SPEC, CPU).train(YEAR, 1)
    second = FlowTrainer(replace(items, data=changed), SPEC, CPU).train(YEAR, 1)
    assert np.array_equal(first.scores[~events], second.scores[~events])


def test_official_run_saves_everything_and_refuses_a_second_time(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(script, "ROOT", tmp_path)
    monkeypatch.setattr(script, "RESULT_FILE", tmp_path / "3.0.0.json")
    monkeypatch.setattr(script, "MODELS", tmp_path / "3.0.0")
    monkeypatch.setattr(script, "NET", SPEC)
    monkeypatch.setattr(script, "TEST_YEARS", (YEAR,))
    monkeypatch.setattr(script, "load", lambda timeframe: make_pair())
    monkeypatch.setattr(script, "pick_device", lambda: CPU)
    monkeypatch.setattr(sys, "argv", ["train", "run"])
    script.main()
    saved = json.loads((tmp_path / "3.0.0.json").read_text(encoding="utf-8"))
    assert saved["fingerprint"] == script.spec.fingerprint()
    assert set(saved["benefit"]) == {"1H", "4H"} and len(saved["results"]) == 4
    assert len(list((tmp_path / "3.0.0").iterdir())) == 6
    assert "新資料：" in capsys.readouterr().out
    with pytest.raises(SystemExit):
        script.main()
