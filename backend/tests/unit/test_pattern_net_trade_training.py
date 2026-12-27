"""交易檢查的訓練流程。只在裝了 PyTorch 的訓練環境執行（後端環境會略過）。"""

import json
import sys
from dataclasses import replace
from pathlib import Path

import numpy as np
import polars as pl
import pytest

torch = pytest.importorskip("torch", reason="需要 PyTorch：請用 ml/.venv 執行")

from app.modules.pattern_net.experiment import run  # noqa: E402
from app.modules.pattern_net.network import PatternNet  # noqa: E402
from app.modules.pattern_net_trade.experiment import predict  # noqa: E402
from app.modules.pattern_net_trade.trades import Exit, Fills, with_outcomes  # noqa: E402
from scripts import trade_pattern_net as script  # noqa: E402
from tests.unit.test_pattern_net_training import CPU, SPEC, YEAR, synthetic  # noqa: E402


def test_scores_are_the_same_as_the_original_experiment() -> None:
    """留下模型不會改變訓練：同一份資料的分數與高低分，要和 1.0.0 的程式相同。"""
    data = synthetic()
    kept: dict[tuple[int, int], dict] = {}

    def keep(year: int, seed: int, epochs: tuple[int, int], state: dict) -> None:
        kept[year, seed] = state

    found = predict(data, SPEC, [YEAR], CPU, keep)
    original = run(data, SPEC, [YEAR], CPU, lambda *_: None)
    assert np.array_equal(found.net, original.net)
    assert np.array_equal(found.simple, original.simple)
    assert np.array_equal(found.net_high, original.net_high)
    assert np.array_equal(found.simple_high, original.simple_high)
    model = PatternNet(SPEC)
    model.load_state_dict(kept[YEAR, 1])
    model.eval()
    row = data.event_row[found.event][data.event_side[found.event] > 0]
    with torch.no_grad():
        logits = model(torch.from_numpy(data.windows[row]), torch.from_numpy(data.context[row]))
    expected = found.net[data.event_side[found.event] > 0]
    assert torch.sigmoid(logits).numpy() == pytest.approx(expected, abs=1e-5)


def test_unanswered_patterns_get_a_score_but_teach_nothing() -> None:
    data = synthetic()
    unknown = np.arange(len(data.event_hit)) % 10 == 0
    blank = replace(data, event_hit=np.where(unknown, np.nan, data.event_hit).astype(np.float32))
    dropped = {
        name: getattr(data, name)[~unknown]
        for name in data.__dataclass_fields__
        if name.startswith("event_")
    }
    found = predict(blank, SPEC, [YEAR], CPU, lambda *_: None)
    without = predict(replace(data, **dropped), SPEC, [YEAR], CPU, lambda *_: None)
    assert np.isfinite(found.net).all() and np.isfinite(found.simple).all()
    answered = ~unknown[found.event]
    assert found.net[answered] == pytest.approx(without.net, abs=1e-6)
    assert np.array_equal(found.net_high[answered], without.net_high)
    assert np.array_equal(found.simple_high[answered], without.simple_high)


@pytest.fixture
def fake_run(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    data = synthetic()
    count = len(data.event_row)
    base = Fills(
        side=data.event_side,
        unit=np.full(count, 10.0),
        entry=np.full(count, 1000.0),
        exit=np.full(count, 1000.0),
        reason=np.full(count, int(Exit.TIMEOUT)),
        opened_at=data.time[data.event_row],
        closed_at=data.time[data.event_row] + 900,
    )
    fills = with_outcomes(base, data.event_hit)
    monkeypatch.setattr(script, "load", lambda: (data, fills, np.arange(count) % 2))
    monkeypatch.setattr(script, "pick_device", lambda: CPU)
    monkeypatch.setattr(script.net_spec, "NET", SPEC)
    monkeypatch.setattr(script.net_spec, "TEST_YEARS", (YEAR,))
    monkeypatch.setattr(script, "ROOT", tmp_path)
    monkeypatch.setattr(script, "FOLDER", tmp_path)
    monkeypatch.setattr(script, "RESULT_FILE", tmp_path / "result.json")
    monkeypatch.setattr(script, "DETAIL_FOLDER", tmp_path / "detail")
    return tmp_path


def test_run_saves_everything_once(
    fake_run: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(sys, "argv", ["trade_pattern_net", "run"])
    script.main()
    content = json.loads((fake_run / "result.json").read_text(encoding="utf-8"))
    trades = pl.read_parquet(fake_run / "detail" / "trades.parquet")
    assert content["report"]["count"] == len(trades)
    high = trades.filter(pl.col("net_high"))
    assert high["net_r"].mean() == pytest.approx(content["report"]["high"]["net"])
    assert (fake_run / "detail" / f"model_{YEAR}_1.pt").is_file()
    assert "結論" in capsys.readouterr().out
    with pytest.raises(SystemExit, match="不能重跑"):
        script.main()


def test_check_leaves_no_files(fake_run: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sys, "argv", ["trade_pattern_net", "check", "coin"])
    script.main()
    assert list(fake_run.iterdir()) == []
