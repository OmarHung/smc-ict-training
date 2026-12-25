"""交易方向：Setup、標籤、回測與模擬交易共用的基本型別。"""

from enum import StrEnum


class TradeDirection(StrEnum):
    LONG = "long"
    SHORT = "short"

    @property
    def sign(self) -> int:
        """價格上漲對這個方向有利時為 +1，反之為 -1。"""
        return 1 if self is TradeDirection.LONG else -1

    @property
    def opposite(self) -> "TradeDirection":
        return TradeDirection.SHORT if self is TradeDirection.LONG else TradeDirection.LONG
