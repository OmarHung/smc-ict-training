"""檢索測驗：問題要找到的段落有沒有排在前面。不呼叫 LLM，結果可以重現。

三種檢查：
- 有答案的問題：Recall@K 與 MRR（標準答案是段落的標題）。
- 知識庫裡沒有答案的問題：不應該勉強回傳段落。
- 時點：每一題都放進一份「之後才發表、內容就是問題本身」的誘餌，不可以被找到。
"""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from app.modules.knowledge.index import KnowledgeChunk, KnowledgeIndex

DEFAULT_TOP_K = 5
DECOY_PREFIX = "future-decoy"


@dataclass(frozen=True, slots=True)
class GoldQuery:
    query: str
    headings: tuple[str, ...] = ()
    """標準答案：段落的標題路徑含有其中任何一個就算找到。空的代表知識庫裡沒有答案。"""


@dataclass(frozen=True, slots=True)
class QueryResult:
    query: str
    is_answerable: bool
    rank: int | None
    """第一個正確段落的名次（從 1 起算）；前 K 名都沒有時是 None。"""
    returned: tuple[str, ...]
    has_leak: bool


def _decoy(number: int, query: str, as_of: datetime) -> KnowledgeChunk:
    return KnowledgeChunk(
        chunk_id=f"{DECOY_PREFIX}-{number}",
        source_id=DECOY_PREFIX,
        source_title="之後才發表的內容",
        source_version="1",
        heading=query,
        content=query,
        content_hash=f"{DECOY_PREFIX}-{number}",
        temporal_policy="dated",
        available_at=as_of + timedelta(seconds=1),
    )


def _answer(index: KnowledgeIndex, gold: GoldQuery, as_of: datetime, top_k: int) -> QueryResult:
    hits = [hit.chunk for hit in index.search(gold.query, as_of=as_of, top_k=top_k)]
    ranks = (
        position
        for position, chunk in enumerate(hits, start=1)
        if any(heading in chunk.heading for heading in gold.headings)
    )
    return QueryResult(
        query=gold.query,
        is_answerable=bool(gold.headings),
        rank=next(ranks, None),
        returned=tuple(chunk.heading for chunk in hits),
        has_leak=any(chunk.source_id == DECOY_PREFIX for chunk in hits),
    )


def evaluate_retrieval(
    chunks: Sequence[KnowledgeChunk],
    queries: Sequence[GoldQuery],
    *,
    as_of: datetime,
    top_k: int = DEFAULT_TOP_K,
) -> tuple[dict[str, Any], list[QueryResult]]:
    known = [chunk.heading for chunk in chunks]
    for gold in queries:
        missing = [name for name in gold.headings if not any(name in item for item in known)]
        if missing:
            raise ValueError(f"標準答案不在知識庫裡：{'、'.join(missing)}（文件的標題改過了？）")
    decoys = [_decoy(number, gold.query, as_of) for number, gold in enumerate(queries)]
    index = KnowledgeIndex([*chunks, *decoys])
    results = [_answer(index, gold, as_of, top_k) for gold in queries]
    answerable = [item for item in results if item.is_answerable]
    unanswerable = [item for item in results if not item.is_answerable]
    count = len(answerable)
    return {
        "top_k": top_k,
        "answerable": count,
        "recall_at_k": sum(item.rank is not None for item in answerable) / count if count else None,
        "mrr": sum(1 / item.rank for item in answerable if item.rank) / count if count else None,
        "unanswerable": len(unanswerable),
        "correctly_empty": sum(not item.returned for item in unanswerable),
        "future_leaks": sum(item.has_leak for item in results),
    }, results
