import numpy as np

from app.modules.pattern_detector.data import (
    FRAME,
    RULES,
    TRAIN_END,
    WINDOW,
    label_bars,
    split_rows,
)
from tests.fixtures.bars import ohlc_bars, random_walk_bars


def test_fvg_label_is_at_confirmation_not_at_the_middle_candle() -> None:
    candles = ohlc_bars([(10, 11, 9, 10), (10, 13, 10, 12), (12, 14, 12, 13)], timeframe=FRAME)

    labels, _ = label_bars(candles)

    assert labels[:, 0].tolist() == [False, False, True]
    assert not labels[:, 1].any()


def test_appending_candles_cannot_change_order_block_labels_already_written() -> None:
    candles = random_walk_bars(800, seed=11, timeframe=FRAME)
    prefix, _ = label_bars(candles[:600])
    full, _ = label_bars(candles)

    assert prefix[:, 2:].any()
    np.testing.assert_array_equal(prefix, full[:600])


def test_validation_window_does_not_read_a_training_candle() -> None:
    before = RULES.history_size + WINDOW
    count = before + WINDOW + 3
    times = int(TRAIN_END.timestamp()) + (np.arange(count, dtype=np.int64) - before) * FRAME.seconds
    rows = split_rows(times, np.arange(1, count + 1))

    assert rows["train"][-1] == before - 1
    assert rows["validation"][0] - WINDOW + 1 == before
    assert not len(rows["test"])
