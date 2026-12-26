"""交易記憶的檢索：過去的決策案例，以及人工核准過的反思。

時間界線在查詢時檢查，用的是市場的時間：

- 案例：結果在 `as_of` 之前已經出來（`available_at`）才看得到。
- 反思：事後才寫的，寫的人（或模型）已經知道後來的行情，所以只有**核准之後**的分析可以看。
  歷史回測的 `as_of` 早於核准時刻，一定看不到。

同一個 Setup 可能被審查過很多次、也交易過；檢索時只算一次，重複的紀錄不會看起來像多個證據。
結果的好壞不影響排序，並附上全部符合的案例的統計，只看前幾筆才不會被挑選過的例子誤導。
"""

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from app.modules.knowledge.index import KnowledgeChunk, KnowledgeIndex

FORCED_EXIT = "session_end"
"""模擬交易停止時的強制平倉：不是策略自己的結果，不列入勝敗。"""


@dataclass(frozen=True, slots=True)
class Reflection:
    reflection_id: str
    approved_at: datetime
    assessment: str
    text: str
    proposals: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class Episode:
    memory_id: str
    origin: str
    setup_id: str
    symbol: str
    definition: str
    timeframe: str
    direction: str
    trend: str | None
    volatility: str | None
    sessions: tuple[str, ...]
    decision: str
    decision_reason: str
    decision_at: datetime
    available_at: datetime
    outcome: str
    net_r: float | None
    is_hypothetical: bool
    reflections: tuple[Reflection, ...] = ()

    def situation(self, as_of: datetime) -> str:
        """用來比對查詢的文字。不含結果：否則可以用「獲利」之類的詞只挑出賺錢的案例。"""
        parts = [
            self.symbol,
            self.definition,
            self.definition.replace("_", " "),
            self.timeframe,
            self.direction,
            self.trend or "",
            self.volatility or "",
            *self.sessions,
            self.decision,
            self.decision_reason,
            *(item.text for item in self.visible_reflections(as_of)),
        ]
        return " ".join(parts)

    def visible_reflections(self, as_of: datetime) -> tuple[Reflection, ...]:
        return tuple(item for item in self.reflections if item.approved_at <= as_of)

    def to_dict(self, as_of: datetime) -> dict[str, Any]:
        return {
            "memory_id": self.memory_id,
            "origin": self.origin,
            "instrument": self.symbol,
            "setup_type": self.definition,
            "timeframe": self.timeframe,
            "direction": self.direction,
            "trend": self.trend,
            "volatility": self.volatility,
            "sessions": list(self.sessions),
            "decision": self.decision,
            "decision_reason": self.decision_reason,
            "decision_at": self.decision_at,
            "outcome": self.outcome,
            "outcome_available_at": self.available_at,
            "net_r": self.net_r,
            "is_hypothetical": self.is_hypothetical,
            "reflections": [
                {
                    "reflection_id": item.reflection_id,
                    "assessment": item.assessment,
                    "text": item.text,
                    "research_proposals": list(item.proposals),
                }
                for item in self.visible_reflections(as_of)
            ],
        }


@dataclass(frozen=True, slots=True)
class MemoryMatches:
    episodes: tuple[Episode, ...]
    """排在前面的幾筆。"""
    summary: Mapping[str, Any]
    """全部符合條件的案例的統計（不只是列出來的那幾筆）。"""


def _preferred(episode: Episode, as_of: datetime) -> tuple[Any, ...]:
    """同一個 Setup 留哪一筆：看得到反思的優先，其次是模擬交易實際成交的。"""
    return (not episode.visible_reflections(as_of), episode.is_hypothetical, episode.memory_id)


def _summary(episodes: Iterable[Episode]) -> dict[str, Any]:
    found = list(episodes)
    results = [
        item.net_r for item in found if item.net_r is not None and item.outcome != FORCED_EXIT
    ]
    return {
        "matched_count": len(found),
        "resolved_trades": len(results),
        "wins": sum(1 for value in results if value > 0),
        "average_net_r": sum(results) / len(results) if results else None,
    }


class MemoryIndex:
    def __init__(self, episodes: Iterable[Episode] = ()) -> None:
        self._episodes = tuple(sorted(episodes, key=lambda item: item.memory_id))

    def __len__(self) -> int:
        return len(self._episodes)

    def search(
        self,
        query: str,
        *,
        as_of: datetime,
        setup_type: str | None = None,
        trend: str | None = None,
        top_k: int = 5,
    ) -> MemoryMatches:
        unique: dict[str, Episode] = {}
        for episode in self._episodes:
            if (
                episode.available_at > as_of
                or setup_type not in (None, episode.definition)
                or trend not in (None, episode.trend)
            ):
                continue
            kept = unique.get(episode.setup_id)
            if kept is None or _preferred(episode, as_of) < _preferred(kept, as_of):
                unique[episode.setup_id] = episode
        matched = list(unique.values())
        scores = _relevance(query, matched, as_of)
        ranked = sorted(
            matched,
            key=lambda item: (
                -scores.get(item.memory_id, 0.0),
                -item.decision_at.timestamp(),
                item.memory_id,
            ),
        )
        return MemoryMatches(tuple(ranked[:top_k]), _summary(matched))


def _relevance(query: str, episodes: list[Episode], as_of: datetime) -> dict[str, float]:
    """文字相關程度，與知識庫用同一套算法。沒有命中的案例仍然符合條件，只是排在後面。"""
    index = KnowledgeIndex(
        KnowledgeChunk(
            chunk_id=item.memory_id,
            source_id="memory",
            source_title="",
            source_version="",
            heading="",
            content=item.situation(as_of),
            content_hash=item.memory_id,
            temporal_policy="static_definition",
            available_at=item.available_at,
        )
        for item in episodes
    )
    hits = index.search(query, as_of=as_of, top_k=max(len(episodes), 1))
    return {hit.chunk.chunk_id: hit.score for hit in hits}
