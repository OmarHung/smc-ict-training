"""網路與訓練流程。只在裝了 PyTorch 的訓練環境執行（後端環境會略過）。"""

from dataclasses import replace
from datetime import UTC, datetime

import numpy as np
import pytest

torch = pytest.importorskip("torch", reason="需要 PyTorch：請用 ml/.venv 執行")

from app.modules.pattern_net.dataset import CHANNELS, CONTEXT, Dataset  # noqa: E402
from app.modules.pattern_net.experiment import run  # noqa: E402
from app.modules.pattern_net.folds import split_by_year  # noqa: E402
from app.modules.pattern_net.network import PatternNet  # noqa: E402
from app.modules.pattern_net.spec import NetSpec, Stage  # noqa: E402
from app.modules.pattern_net.trainer import Trainer  # noqa: E402

CPU = torch.device("cpu")
STAGE = Stage(learning_rate=3e-3, batch_size=256, max_epochs=6, patience=3)
SPEC = NetSpec(window=16, channels=8, dilations=(1, 2), seeds=(1,), pretrain=STAGE, finetune=STAGE)
YEAR = 2023


def synthetic(seed: int = 1, count: int = 6000) -> Dataset:
    """最後一根往上收就會漲；每三根 K 線有一次型態，方向隨機。"""
    rng = np.random.default_rng(seed)
    windows = rng.normal(size=(count, len(CHANNELS), SPEC.window)).astype(np.float32)
    up = (windows[:, 0, -1] > 0).astype(np.float32)
    first = datetime(2021, 1, 1, tzinfo=UTC).timestamp()
    last = datetime(2023, 12, 31, tzinfo=UTC).timestamp()
    time = np.linspace(first, last, count)
    row = np.arange(0, count, 3)
    side = rng.choice(np.array([1, -1]), len(row))
    return Dataset(
        windows=windows,
        context=np.zeros((count, len(CONTEXT)), dtype=np.float32),
        up=up,
        down=1 - up,
        time=time,
        event_row=row,
        event_side=side,
        event_hit=np.where(side > 0, up[row], 1 - up[row]).astype(np.float32),
        event_expected=np.full(len(row), 0.5, dtype=np.float32),
        event_block=row // 60,
        event_year=np.array([datetime.fromtimestamp(t, UTC).year for t in time[row]]),
        event_features=rng.normal(size=(len(row), 2)).astype(np.float32),
        horizon_seconds=3600.0,
    )


def test_network_has_the_documented_size() -> None:
    model = PatternNet(NetSpec())
    output = model(torch.zeros(3, len(CHANNELS), 128), torch.zeros(3, len(CONTEXT)))
    assert output.shape == (3,)
    assert 20_000 < sum(item.numel() for item in model.parameters()) < 40_000


def test_learns_a_real_rule_in_both_directions() -> None:
    seen: list[int] = []
    result = run(synthetic(), SPEC, [YEAR], CPU, lambda year, seed, epochs: seen.append(seed))
    assert set(result.year.tolist()) == {YEAR} and seen == [1]
    assert result.hit[result.net_high].mean() > 0.9
    assert result.hit[~result.net_high].mean() < 0.1


@pytest.mark.leakage
def test_answers_from_the_test_year_do_not_affect_the_model() -> None:
    data = synthetic()
    bars = split_by_year(data.time, data.horizon_seconds, YEAR).test
    events = split_by_year(data.time[data.event_row], data.horizon_seconds, YEAR).test
    changed = replace(
        data,
        up=np.where(bars, 1 - data.up, data.up),
        down=np.where(bars, 1 - data.down, data.down),
        event_hit=np.where(events, 1 - data.event_hit, data.event_hit),
    )
    short = replace(SPEC, pretrain=replace(STAGE, max_epochs=1), finetune=STAGE)
    first, _ = Trainer(data, short, CPU).predict_events(YEAR, 1)
    second, _ = Trainer(changed, short, CPU).predict_events(YEAR, 1)
    assert np.array_equal(first, second)


def test_unanswered_bars_are_skipped() -> None:
    data = synthetic(count=1500)
    missing = np.arange(len(data.up)) % 5 == 0
    data = replace(
        data, up=np.where(missing, np.nan, data.up), down=np.where(missing, np.nan, data.down)
    )
    scores, _ = Trainer(data, SPEC, CPU).predict_events(YEAR, 1)
    assert np.isfinite(scores).all()
