"""多時間框架：每個時間框架各有一個引擎，K 線依**收盤時間**合併後逐根送入。

多時間框架分析最常見的資料洩漏，是在小週期的某個時刻使用了「已經開盤、但還沒收盤」的
大週期 K 線（例如 09:15 就用了 09:00–10:00 那根 1H 的高低點）。這裡用兩件事防止它：

1. `merge_bars` 以收盤時間排序；同一時刻收盤時，較大的時間框架先處理。
   所以處理一根小週期 K 線時，大週期引擎裡正好只有「此刻已經收盤」的 K 線。
2. `MultiTimeframeEngine` 維護一個共用的時鐘；收盤時間早於時鐘的 K 線一律拒絕，
   不論它屬於哪個時間框架。

大週期的 K 線必須是交易所提供的原始 K 線，不在這裡由小週期重新合成。
"""

import heapq
from collections.abc import Iterable, Iterator, Mapping, Sequence
from datetime import datetime
from typing import Any

from app.core.timeframes import Timeframe
from app.modules.smc.config import SmcConfig
from app.modules.smc.engine import SmcEngine
from app.modules.smc.types import Bar, EngineEvent

_MergeKey = tuple[datetime, float]


def _keyed(timeframe: Timeframe, bars: Iterable[Bar]) -> Iterator[tuple[_MergeKey, Timeframe, Bar]]:
    larger_first = -timeframe.delta.total_seconds()
    for bar in bars:
        yield (bar.close_time, larger_first), timeframe, bar


def merge_bars(series: Mapping[Timeframe, Iterable[Bar]]) -> Iterator[tuple[Timeframe, Bar]]:
    """把各時間框架（各自已依時間排序）的 K 線合併成一條依收盤時間排序的序列。"""
    streams = [_keyed(timeframe, bars) for timeframe, bars in series.items()]
    for _, timeframe, bar in heapq.merge(*streams, key=lambda item: item[0]):
        yield timeframe, bar


def combine_bias(biases: Sequence[str | None]) -> str | None:
    """全部一致才有方向；有任何一個不同或還不知道，就是 neutral；全部都不知道則為 None。

    接受 `Direction` 或它的字串值（儲存在資料庫裡的摘要是字串）。
    """
    known = {str(bias) for bias in biases if bias is not None}
    if not known:
        return None
    if len(known) == 1 and all(bias is not None for bias in biases):
        return next(iter(known))
    return "neutral"


class MultiTimeframeEngine:
    def __init__(self, configs: Mapping[Timeframe, SmcConfig]) -> None:
        if not configs:
            raise ValueError("至少需要一個時間框架")
        self._engines = {timeframe: SmcEngine(config) for timeframe, config in configs.items()}
        self._clock: datetime | None = None

    @property
    def timeframes(self) -> tuple[Timeframe, ...]:
        return tuple(self._engines)

    @property
    def clock(self) -> datetime | None:
        """目前的時間：最近處理的一根 K 線的收盤時間。"""
        return self._clock

    def engine(self, timeframe: Timeframe) -> SmcEngine:
        try:
            return self._engines[timeframe]
        except KeyError:
            raise ValueError(f"沒有設定時間框架 {timeframe.value} 的引擎") from None

    def on_bar(self, timeframe: Timeframe, bar: Bar) -> list[EngineEvent]:
        engine = self.engine(timeframe)
        if bar.close_time - bar.open_time != timeframe.delta:
            # 收盤時間標錯的 K 線（例如整根 1H 的開高低收卻標成 15 分鐘後收盤）會被提早看到
            raise ValueError(
                f"{timeframe.value} K 線的長度不對：開盤 {bar.open_time.isoformat()}、"
                f"收盤 {bar.close_time.isoformat()}，應該相隔 {timeframe.delta}"
            )
        if self._clock is not None and bar.close_time < self._clock:
            raise ValueError(
                f"{timeframe.value} K 線的收盤時間 {bar.close_time.isoformat()} "
                f"早於目前時間 {self._clock.isoformat()}：K 線必須依收盤時間送入"
            )
        events = engine.on_bar(bar)
        self._clock = bar.close_time
        return events

    def snapshot(
        self,
        symbol: str,
        *,
        bias_timeframes: Sequence[Timeframe] | None = None,
        lookback: int = 20,
    ) -> dict[str, Any]:
        """目前時刻的標準化輸出：每個時間框架的摘要，加上整體的 `market_bias`。

        `market_bias` 由 `bias_timeframes`（預設為最大的時間框架）的外部結構趨勢決定。
        每個時間框架的摘要都只包含此刻已收盤的 K 線。
        """
        chosen = tuple(bias_timeframes or (max(self._engines, key=lambda item: item.delta),))
        summaries = {timeframe: self.engine(timeframe).summary(lookback) for timeframe in chosen}
        return {
            "symbol": symbol,
            "timestamp": self._clock.isoformat() if self._clock else None,
            "market_bias": combine_bias([summaries[timeframe].bias for timeframe in chosen]),
            "timeframes": {
                timeframe.value: engine.summary(lookback).to_dict()
                for timeframe, engine in self._engines.items()
            },
        }
