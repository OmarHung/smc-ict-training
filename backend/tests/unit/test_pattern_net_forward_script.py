"""固定模型、更新帳本的完整流程；行情用假的，不連網路。只在裝了 PyTorch 的訓練環境執行。"""

import json
from datetime import datetime, timedelta
from pathlib import Path

import polars as pl
import pytest

torch = pytest.importorskip("torch", reason="需要 PyTorch：請用 ml/.venv 執行")
pytest.importorskip("pydantic_settings")

from app.modules.pattern_net.spec import NetSpec, Stage  # noqa: E402
from app.modules.pattern_net_trade.events import build_events  # noqa: E402
from app.modules.pattern_net_trade.frozen import FrozenModelError  # noqa: E402
from app.modules.pattern_net_trade.ledger import LedgerConflictError  # noqa: E402
from app.modules.research.catalog import DataWindow  # noqa: E402
from scripts import forward_pattern_net as script  # noqa: E402
from tests.unit.test_pattern_net_trade import QUARTER, make_bars  # noqa: E402

STAGE = Stage(learning_rate=1e-3, batch_size=256, max_epochs=1, patience=1)
SPEC = NetSpec(
    window=32, channels=8, dilations=(1, 2), seeds=(1, 2), pretrain=STAGE, finetune=STAGE
)
BARS = make_bars(96 * 440)
"""2022 年起 440 天：前 360 天當成開發資料，其餘是「新行情」。"""
SPLIT = 96 * 360
END = BARS[SPLIT].open_time


class Clock(datetime):
    current = END

    @classmethod
    def now(cls, tz: object = None) -> datetime:
        return cls.current


def rows(start: datetime, end: datetime) -> pl.DataFrame:
    names = ("open_time", "open", "high", "low", "close", "volume")
    chosen = [bar for bar in BARS if start <= bar.open_time < end]
    return pl.DataFrame(
        [[getattr(bar, n) for n in names] for bar in chosen], list(names), orient="row"
    )


@pytest.fixture
def forward(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    window = DataWindow("test", "測試", BARS[0].open_time, END, (("BTC", "x"),))
    monkeypatch.setattr(script, "DEVELOPMENT", window)
    monkeypatch.setattr(script, "FOLDER", tmp_path / "model")
    monkeypatch.setattr(script, "CANDLE_FOLDER", tmp_path / "candles")
    monkeypatch.setattr(script.net_spec, "NET", SPEC)
    monkeypatch.setattr(script.forward_spec, "MODEL_YEAR", 2023)
    monkeypatch.setattr(script, "pick_device", lambda: torch.device("cpu"))
    monkeypatch.setattr(script, "load_development", lambda *_: BARS[:SPLIT])
    monkeypatch.setattr(script, "fetch", lambda _, start, end: rows(start, end))
    monkeypatch.setattr(script, "datetime", Clock)
    data, fills = build_events(BARS[:SPLIT], BARS[0].open_time, END, window=32)
    monkeypatch.setattr(script, "load_training", lambda: (data, fills, None))
    Clock.current = END
    script.freeze()
    return tmp_path / "model"


def ledger(folder: Path) -> list[dict]:
    content: list[dict] = json.loads((folder / "ledger.json").read_text(encoding="utf-8"))
    return content


def test_updating_in_steps_equals_updating_once(forward: Path) -> None:
    for days in (5, 5.3, 30, 79):
        Clock.current = END + timedelta(days=days)
        script.update()
    stepwise = ledger(forward)
    assert len(stepwise) > 5
    assert all(item["opened_at"] > END.timestamp() for item in stepwise)
    assert all(item["recorded_at"] >= item["opened_at"] for item in stepwise)
    assert len({item["recorded_at"] for item in stepwise}) > 1
    (forward / "ledger.json").unlink()
    script.update()

    def content(items: list[dict]) -> list[dict]:
        return [
            {k: v for k, v in item.items() if k not in ("recorded_at", "score")} for item in items
        ]

    assert content(ledger(forward)) == content(stepwise)


def test_freezing_twice_or_changing_a_model_is_refused(forward: Path) -> None:
    with pytest.raises(script.ForwardError, match="不能重新訓練"):
        script.freeze()
    path = forward / "model_1.pt"
    path.write_bytes(path.read_bytes() + b"x")
    with pytest.raises(FrozenModelError, match="model_1"):
        script.update()


def test_missing_candles_are_not_recorded(forward: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    Clock.current = END + timedelta(days=5)
    monkeypatch.setattr(script, "fetch", lambda _, start, end: rows(start, end - QUARTER))
    with pytest.raises(script.ForwardError, match="缺漏"):
        script.update()
    assert not (forward / "ledger.json").exists()


def test_tampered_ledger_stops_the_update(forward: Path) -> None:
    Clock.current = END + timedelta(days=60)
    script.update()
    items = ledger(forward)
    items[0]["entry"] += 1
    script.write_json(forward / "ledger.json", items)
    with pytest.raises(LedgerConflictError):
        script.update()


def test_changed_rules_are_refused(forward: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(script.forward_spec, "VERSION", "9")
    with pytest.raises(script.ForwardError, match="規則"):
        script.read_manifest()


def test_status_before_the_start(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(script, "FOLDER", tmp_path)
    with pytest.raises(script.ForwardError, match="freeze"):
        script.read_manifest()
