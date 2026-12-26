"""交易記憶的檢索：時間界線、去重、排序不受結果影響。"""

from dataclasses import replace
from datetime import timedelta

import pytest

from app.modules.memory.index import FORCED_EXIT, MemoryIndex
from app.modules.tool_gateway.catalog import build_gateway
from tests.fixtures.agents import RUN_ID, make_context
from tests.fixtures.memory import DECIDED, KNOWN, LATER, episode, reflection


def ids(index: MemoryIndex, query: str = "sweep", **options) -> list[str]:  # type: ignore[no-untyped-def]
    found = index.search(query, **{"as_of": LATER, **options})
    return [item.memory_id for item in found.episodes]


def test_a_case_is_invisible_until_its_outcome_is_known() -> None:
    index = MemoryIndex([episode()])
    before = index.search("sweep", as_of=KNOWN - timedelta(microseconds=1))

    assert before.episodes == ()
    assert before.summary["matched_count"] == 0
    assert ids(index, as_of=KNOWN) == ["mem-a"]


def test_a_reflection_is_invisible_until_it_was_approved() -> None:
    known = episode(reflections=(reflection(text="london 假突破"),))
    early = LATER - timedelta(seconds=1)

    assert known.to_dict(early)["reflections"] == []
    assert "假突破" not in known.situation(early)
    assert known.to_dict(LATER)["reflections"][0]["text"] == "london 假突破"


def test_a_future_reflection_does_not_change_which_record_is_kept() -> None:
    plain = episode("a", setup_id="same")
    reflected = episode("b", setup_id="same", reflections=(reflection(),))
    index = MemoryIndex([plain, reflected])

    assert ids(index, as_of=LATER - timedelta(seconds=1)) == ["mem-a"]
    assert ids(index, as_of=LATER) == ["mem-b"]


def test_the_same_setup_counts_once_and_the_executed_trade_wins() -> None:
    reviewed = [episode(str(i), setup_id="same") for i in range(3)]
    traded = episode("z", setup_id="same", origin="paper", is_hypothetical=False)
    found = MemoryIndex([*reviewed, traded]).search("sweep", as_of=LATER)

    assert [item.memory_id for item in found.episodes] == ["mem-z"]
    assert found.summary["matched_count"] == 1


@pytest.mark.parametrize("query", ["tp_first", "profit win", "1.5", "sl_first loss"])
def test_outcomes_cannot_be_searched_for_and_do_not_change_the_order(query: str) -> None:
    cases = [episode(key, decision_at=DECIDED + timedelta(hours=i)) for i, key in enumerate("abc")]
    flipped = [replace(item, outcome="sl_first", net_r=-1.0) for item in cases]

    assert ids(MemoryIndex(cases), query) == ids(MemoryIndex(flipped), query)
    assert ids(MemoryIndex(cases), query) == ["mem-c", "mem-b", "mem-a"]  # 最近的在前


def test_summary_covers_every_match_not_only_the_listed_ones() -> None:
    cases = [
        episode("a", net_r=2.0),
        episode("b", net_r=-1.0),
        episode("c", net_r=None, outcome="not_filled"),
        episode("d", net_r=5.0, outcome=FORCED_EXIT),
    ]
    found = MemoryIndex(cases).search("sweep", as_of=LATER, top_k=1)

    assert len(found.episodes) == 1
    assert found.summary == {
        "matched_count": 4,
        "resolved_trades": 2,
        "wins": 1,
        "average_net_r": 0.5,
    }


def test_filters_and_relevance() -> None:
    cases = [
        episode("a", sessions=("asia",), decision_at=DECIDED + timedelta(hours=1)),
        episode("b", sessions=("new_york",)),
        episode("c", definition="ote_entry"),
        episode("d", trend="bear_trend"),
    ]
    index = MemoryIndex(cases)

    assert len(index) == 4
    assert ids(index, setup_type="ote_entry") == ["mem-c"]
    assert ids(index, trend="bear_trend") == ["mem-d"]
    assert ids(index, "new_york")[0] == "mem-b"


def test_agents_only_see_cases_known_at_the_moment_they_analyse() -> None:
    base = make_context()
    past = episode("past", available_at=base.as_of)
    future = episode("future", available_at=base.as_of + timedelta(minutes=5), net_r=99.0)
    context = make_context(memory=MemoryIndex([past, future]))
    gateway = build_gateway(context, run_id=RUN_ID)
    arguments = {"query": "sweep", "setup_type": None, "regime": "any", "top_k": 5}

    result = gateway.call("reasoning", "search_memory", arguments)

    assert result.is_ok, result.to_json()
    assert "mem-past" in result.evidence_refs
    assert "future" not in result.to_json()
    assert "99" not in str(result.data["summary"])  # type: ignore[index]


def test_regime_filter_uses_the_trend_names_of_the_rule_engine() -> None:
    known = make_context().as_of
    cases = [episode("a", available_at=known), episode("b", available_at=known, trend="bear_trend")]
    gateway = build_gateway(make_context(memory=MemoryIndex(cases)), run_id=RUN_ID)
    arguments = {"query": "sweep", "setup_type": None, "regime": "bear_trend", "top_k": 5}

    result = gateway.call("reasoning", "search_memory", arguments)

    assert "mem-b" in result.evidence_refs and "mem-a" not in result.evidence_refs


def test_no_memory_is_an_ordinary_answer() -> None:
    gateway = build_gateway(make_context(), run_id=RUN_ID)
    arguments = {"query": "sweep", "setup_type": None, "regime": "any", "top_k": 5}
    result = gateway.call("reasoning", "search_memory", arguments)
    assert "mem-" not in result.to_json()
