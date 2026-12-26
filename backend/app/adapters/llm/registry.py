"""依設定建立 LLM provider。預設是停用：沒有設定時系統的其他功能照常運作。"""

from app.core.config import Settings
from app.modules.llm.provider import LLMNotConfiguredError, LLMProvider


def create_llm_provider(settings: Settings) -> LLMProvider:
    """沒有設定、或設定不完整時丟出 `LLMNotConfiguredError`。"""
    if settings.llm_provider == "offline":
        from app.adapters.llm.offline import OfflineProvider

        return OfflineProvider()
    if settings.llm_provider == "anthropic":
        key = settings.anthropic_api_key.get_secret_value() if settings.anthropic_api_key else ""
        if not key.strip():
            raise LLMNotConfiguredError("LLM_PROVIDER 是 anthropic，但沒有設定 ANTHROPIC_API_KEY")
        # 只有真的要用時才載入 SDK
        from app.adapters.llm.anthropic_provider import AnthropicProvider

        return AnthropicProvider(
            api_key=key,
            model=settings.llm_model,
            effort=settings.llm_effort,
            knowledge_cutoff=settings.llm_knowledge_cutoff,
        )
    raise LLMNotConfiguredError(
        "沒有啟用 LLM：請設定 LLM_PROVIDER（anthropic，或只供展示與測試的 offline）"
    )
