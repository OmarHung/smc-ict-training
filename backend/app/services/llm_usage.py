"""工作紀錄上的 token 用量：審查、反思與評估共用。"""

from typing import Any

from app.modules.llm.types import TokenPrices, Usage


def usage_of(record: Any) -> Usage:
    return Usage(
        record.input_tokens,
        record.output_tokens,
        record.cache_read_tokens,
        record.cache_write_tokens,
    )


def add_usage(record: Any, usage: Usage) -> None:
    record.input_tokens += usage.input_tokens
    record.output_tokens += usage.output_tokens
    record.cache_read_tokens += usage.cache_read_tokens
    record.cache_write_tokens += usage.cache_write_tokens


def update_cost(record: Any, prices: TokenPrices | None) -> None:
    """離線 provider 沒有費用；沒有設定價格時不估計。"""
    if prices is not None and not record.is_simulated:
        record.estimated_cost_usd = prices.cost(usage_of(record))
