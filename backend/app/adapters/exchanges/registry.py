"""交易所 adapter 註冊表。新增交易所：實作 `MarketDataProvider` 後在這裡註冊。"""

from collections.abc import Callable
from functools import lru_cache

from app.adapters.exchanges.okx import OkxProvider
from app.modules.market_data.provider import MarketDataProvider

_FACTORIES: dict[str, Callable[[], MarketDataProvider]] = {
    OkxProvider.code: OkxProvider,
}


class UnknownExchangeError(LookupError):
    """沒有對應 adapter 的交易所代碼。"""


def supported_exchanges() -> tuple[str, ...]:
    return tuple(sorted(_FACTORIES))


@lru_cache
def get_provider(exchange_code: str) -> MarketDataProvider:
    """取得交易所 adapter。同一行程內共用同一個實例，節流狀態才會一致。"""
    factory = _FACTORIES.get(exchange_code.lower())
    if factory is None:
        supported = ", ".join(supported_exchanges())
        raise UnknownExchangeError(f"尚未支援交易所 {exchange_code!r}（目前支援：{supported}）")
    return factory()
