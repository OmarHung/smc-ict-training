"""Swing High / Low 偵測（遞增式）。

判定方式（fractal）：某根 K 線的高點嚴格高於左邊 `left` 根、且不低於右邊 `right` 根，
就是 Swing High；Swing Low 相反。左側嚴格、右側允許相等，所以一段等高的平台只會標記第一根。

**確認時間**：右邊的 `right` 根 K 線全部收盤之後才知道它是 Swing，
所以 `confirmed_at` 是第 `right` 根的收盤時間，一定晚於 Swing 發生的時間。
已確認的 Swing 是不可變的事實，之後不會被改寫或移除（不重繪）。
"""

from collections import deque

from app.modules.smc.types import Bar, PendingSwing, Scope, SwingKind, SwingLabel, SwingPoint


def _label(kind: SwingKind, price: float, previous: SwingPoint | None) -> SwingLabel | None:
    if previous is None:
        return None
    if kind is SwingKind.HIGH:
        if price > previous.price:
            return SwingLabel.HH
        return SwingLabel.LH if price < previous.price else SwingLabel.EQH
    if price > previous.price:
        return SwingLabel.HL
    return SwingLabel.LL if price < previous.price else SwingLabel.EQL


class SwingDetector:
    def __init__(self, left: int, right: int, scope: Scope) -> None:
        if left < 1 or right < 1:
            raise ValueError("Swing 的左右根數必須 >= 1")
        self._left = left
        self._right = right
        self._scope = scope
        self._window: deque[Bar] = deque(maxlen=left + right + 1)
        self._last: dict[SwingKind, SwingPoint | None] = {SwingKind.HIGH: None, SwingKind.LOW: None}

    @property
    def scope(self) -> Scope:
        return self._scope

    def last(self, kind: SwingKind) -> SwingPoint | None:
        """最近一個已確認的 Swing。"""
        return self._last[kind]

    def pending(self) -> list[PendingSwing]:
        """還在等右側 K 線收盤的候選（由舊到新）。只供顯示，不可用於分析或特徵。"""
        bars = list(self._window)
        candidates: list[PendingSwing] = []
        for index in range(max(self._left, len(bars) - self._right), len(bars)):
            candidate = bars[index]
            lefts, rights = bars[index - self._left : index], bars[index + 1 :]
            remaining = self._right - len(rights)
            if all(candidate.high > other.high for other in lefts) and all(
                candidate.high >= other.high for other in rights
            ):
                candidates.append(
                    PendingSwing(
                        SwingKind.HIGH, self._scope, candidate.high, candidate.open_time, remaining
                    )
                )
            if all(candidate.low < other.low for other in lefts) and all(
                candidate.low <= other.low for other in rights
            ):
                candidates.append(
                    PendingSwing(
                        SwingKind.LOW, self._scope, candidate.low, candidate.open_time, remaining
                    )
                )
        return candidates

    def update(self, bar: Bar) -> list[SwingPoint]:
        """送入一根已收盤的 K 線；回傳因為這根 K 線而確認的 Swing（0 到 2 個）。"""
        if self._window and bar.open_time <= self._window[-1].open_time:
            raise ValueError("K 線必須依時間順序送入")
        self._window.append(bar)
        if len(self._window) < self._left + self._right + 1:
            return []

        bars = list(self._window)
        candidate = bars[self._left]
        lefts, rights = bars[: self._left], bars[self._left + 1 :]
        confirmed: list[SwingPoint] = []

        is_high = all(candidate.high > other.high for other in lefts) and all(
            candidate.high >= other.high for other in rights
        )
        if is_high:
            confirmed.append(self._confirm(SwingKind.HIGH, candidate.high, candidate, bar))

        is_low = all(candidate.low < other.low for other in lefts) and all(
            candidate.low <= other.low for other in rights
        )
        if is_low:
            confirmed.append(self._confirm(SwingKind.LOW, candidate.low, candidate, bar))
        return confirmed

    def _confirm(self, kind: SwingKind, price: float, pivot: Bar, confirming: Bar) -> SwingPoint:
        swing = SwingPoint(
            kind=kind,
            scope=self._scope,
            price=price,
            time=pivot.open_time,
            confirmed_at=confirming.close_time,
            label=_label(kind, price, self._last[kind]),
        )
        self._last[kind] = swing
        return swing
