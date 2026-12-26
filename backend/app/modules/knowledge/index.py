"""知識庫的 lexical 檢索（BM25）。

索引建立在「可以被檢索」的段落上；哪些段落可以進來由呼叫端決定（來源已核准、沒有撤回、
允許用於檢索）。時間的界線在查詢時檢查：`available_at` 晚於 `as_of` 的段落視為不存在，
連統計量（文件頻率、平均長度）都不會用到它們——否則未來加入的內容會影響過去的排序。
"""

import hashlib
import math
import re
import unicodedata
from collections import Counter
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Literal

INDEX_VERSION = "lexical-bm25-1"
_K1 = 1.5
_B = 0.75
_WORD = re.compile(r"[a-z0-9]+(?:[_./-][a-z0-9]+)*")
_CJK = re.compile(r"[\u3400-\u9fff]+")
MIN_QUERY_COVERAGE = 0.2
"""查詢的詞至少要有這個比例出現在段落裡；低於這個比例當作沒有找到，不勉強回傳不相關的內容。"""

TemporalPolicy = Literal["static_definition", "dated"]
"""`static_definition`：定義或方法，內容不隨行情改變，任何 `as_of` 都可以引用。
`dated`：含有某個時間才知道的內容（案例、統計、研究結論），必須遵守 `available_at`。"""


@dataclass(frozen=True, slots=True)
class KnowledgeChunk:
    chunk_id: str
    source_id: str
    source_title: str
    source_version: str
    heading: str
    content: str
    content_hash: str
    temporal_policy: TemporalPolicy
    available_at: datetime

    def is_available(self, as_of: datetime) -> bool:
        return self.temporal_policy == "static_definition" or self.available_at <= as_of


@dataclass(frozen=True, slots=True)
class SearchHit:
    chunk: KnowledgeChunk
    score: float


def tokenize(text: str) -> list[str]:
    """英數字以單字為單位；中文沒有空白，以相鄰的兩個字為單位。"""
    folded = unicodedata.normalize("NFKC", text).lower()
    tokens = _WORD.findall(folded)
    for run in _CJK.findall(folded):
        if len(run) == 1:
            tokens.append(run)
        tokens.extend(run[i : i + 2] for i in range(len(run) - 1))
    return tokens


class KnowledgeIndex:
    def __init__(self, chunks: Iterable[KnowledgeChunk]) -> None:
        unique: dict[str, KnowledgeChunk] = {}
        for chunk in sorted(chunks, key=lambda item: item.chunk_id):
            # 內容相同的段落只留一份：重複的內容不應該看起來像多個獨立的證據
            unique.setdefault(chunk.content_hash, chunk)
        self._chunks = tuple(sorted(unique.values(), key=lambda item: item.chunk_id))
        # 標題的詞算兩次：標題通常就是這一段在講的概念
        self._terms = tuple(
            Counter(tokenize(f"{item.heading} {item.heading} {item.content}"))
            for item in self._chunks
        )

    def __len__(self) -> int:
        return len(self._chunks)

    @property
    def digest(self) -> str:
        """索引內容的雜湊：兩次分析用的是不是同一份知識庫。"""
        parts = [INDEX_VERSION]
        parts.extend(
            f"{item.chunk_id}|{item.content_hash}|{item.temporal_policy}"
            f"|{item.available_at.isoformat()}"
            for item in self._chunks
        )
        return hashlib.sha256("\n".join(parts).encode()).hexdigest()

    def search(self, query: str, *, as_of: datetime, top_k: int = 5) -> list[SearchHit]:
        wanted = sorted(set(tokenize(query)))
        usable = [
            (chunk, terms)
            for chunk, terms in zip(self._chunks, self._terms, strict=True)
            if chunk.is_available(as_of)
        ]
        if not wanted or not usable:
            return []
        average = sum(terms.total() for _, terms in usable) / len(usable)
        weights = {term: _idf(term, [terms for _, terms in usable]) for term in wanted}
        hits = [
            SearchHit(chunk, _score(weights, terms, average))
            for chunk, terms in usable
            if sum(1 for term in wanted if term in terms) / len(wanted) >= MIN_QUERY_COVERAGE
        ]
        hits.sort(key=lambda hit: (-hit.score, hit.chunk.chunk_id))
        return [hit for hit in hits[:top_k] if hit.score > 0]


def _idf(term: str, documents: Sequence[Counter[str]]) -> float:
    containing = sum(1 for terms in documents if term in terms)
    return math.log(1 + (len(documents) - containing + 0.5) / (containing + 0.5))


def _score(weights: dict[str, float], terms: Counter[str], average: float) -> float:
    length = _K1 * (1 - _B + _B * terms.total() / average)
    return sum(
        weight * terms[term] * (_K1 + 1) / (terms[term] + length)
        for term, weight in weights.items()
        if term in terms
    )
