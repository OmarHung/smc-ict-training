"""市場資料來源的例外類別。"""


class MarketDataError(Exception):
    """市場資料模組所有例外的基底類別。"""


class ProviderUnavailableError(MarketDataError):
    """資料來源暫時無法使用（網路中斷、逾時、被限流、伺服器錯誤）。重試後仍失敗才會拋出。"""


class ProviderRequestError(MarketDataError):
    """請求本身有問題或回應無法解析（標的不存在、參數錯誤、格式不符）。重試也不會成功。"""

    def __init__(self, message: str, *, code: str | None = None) -> None:
        super().__init__(message)
        self.code = code


class ProviderProtocolError(MarketDataError):
    """資料來源的行為不符合介面約定（例如分頁游標沒有前進）。"""


class UnsupportedDataError(MarketDataError):
    """這個資料來源不提供、或 adapter 尚未實作該類資料。絕不以假資料代替。"""
