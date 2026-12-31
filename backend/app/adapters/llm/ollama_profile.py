"""Ollama 工作的可重播設定識別。建立工作時只讀設定，不連線。"""

from app.core.config import Settings
from app.modules.llm.provider import LLMNotConfiguredError

NAME = "ollama"


def ollama_profile(settings: Settings) -> dict[str, str | int | bool | None]:
    if not settings.ollama_model_digest or not settings.ollama_runtime_version:
        raise LLMNotConfiguredError("請設定 OLLAMA_MODEL_DIGEST 與 OLLAMA_RUNTIME_VERSION")
    if settings.ollama_output_tokens >= settings.ollama_context_tokens:
        raise LLMNotConfiguredError("Ollama 的輸出上限必須小於 context 上限")
    return {
        "adapter_version": 2,
        "model_digest": settings.ollama_model_digest,
        "runtime_version": settings.ollama_runtime_version,
        "knowledge_cutoff": (
            settings.llm_knowledge_cutoff.isoformat() if settings.llm_knowledge_cutoff else None
        ),
        "context_tokens": settings.ollama_context_tokens,
        "output_tokens": settings.ollama_output_tokens,
        "tool_rounds": settings.ollama_tool_rounds,
        "thinking": False,
        "temperature": 0,
        "structured_tool_rounds": "separate",
        **(
            {"multi_agent_context": settings.ollama_multi_agent_context}
            if settings.ollama_multi_agent_context != "native"
            else {}
        ),
        **(
            {"review_evidence": settings.ollama_review_evidence_version}
            if settings.ollama_review_evidence
            else {}
        ),
    }
