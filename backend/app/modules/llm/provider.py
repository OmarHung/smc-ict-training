"""LLM Provider 的介面。領域程式只認得這個介面，不知道背後是哪一家。

介面是同步的：呼叫它的只有背景工作（worker 是同步的），API 行程不呼叫 LLM。
"""

from datetime import datetime
from typing import Protocol

from app.modules.llm.types import LLMRequest, LLMResponse


class LLMError(Exception):
    """呼叫 LLM 失敗。訊息可以直接告訴使用者（不含金鑰與請求的內容）。"""

    def __init__(self, message: str, *, code: str, is_fatal: bool = False) -> None:
        super().__init__(message)
        self.code = code
        self.is_fatal = is_fatal
        """換下一個 Setup 也一樣會失敗（金鑰無效、模型不存在）：整個工作應該停下來。"""


class LLMNotConfiguredError(LLMError):
    def __init__(self, message: str) -> None:
        super().__init__(message, code="not_configured", is_fatal=True)


class LLMProvider(Protocol):
    @property
    def name(self) -> str:
        """廠商的代號，例如 `anthropic`、`offline`。"""

    @property
    def model(self) -> str: ...

    @property
    def is_simulated(self) -> bool:
        """不是真正的 LLM（離線 provider）。它的結果不可以當作 LLM 能力的證據。"""

    @property
    def knowledge_cutoff(self) -> datetime | None:
        """在這個時刻之後發生的事，模型在訓練時不可能看過；不知道時是 None。"""

    def generate(self, request: LLMRequest, *, timeout_seconds: float) -> LLMResponse:
        """產生一次回應。拒答、截斷等結果以 `StopReason` 回報；呼叫失敗丟出 `LLMError`。"""
