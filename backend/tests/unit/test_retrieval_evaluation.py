"""檢索測驗：計分方式，以及專案規則文件的檢索品質不可以退步。"""

import logging
from datetime import timedelta

import pytest

from app.core.config import REPO_ROOT
from app.modules.knowledge.evaluation import GoldQuery, evaluate_retrieval
from scripts import evaluate_retrieval as script
from scripts.seed_knowledge import AUTHORED_AT
from tests.fixtures.agents import knowledge_chunk
from tests.fixtures.bars import BAR_START

LATER = BAR_START + timedelta(days=1)


def test_scores_rank_and_empty_answers() -> None:
    chunks = [
        knowledge_chunk("a", heading="fvg", content="fair value gap"),
        knowledge_chunk("b", heading="sweep", content="liquidity sweep and fvg"),
    ]
    queries = [
        GoldQuery("fvg", ("sweep",)),
        GoldQuery("fair gap", ("fvg",)),
        GoldQuery("liquidity", ("fvg",)),
        GoldQuery("elliott"),
    ]
    summary, results = evaluate_retrieval(chunks, queries, as_of=LATER)

    assert [item.rank for item in results] == [2, 1, None, None]
    assert summary["recall_at_k"] == pytest.approx(2 / 3)
    assert summary["mrr"] == pytest.approx(0.5)
    assert (summary["unanswerable"], summary["correctly_empty"]) == (1, 1)
    assert summary["future_leaks"] == 0


def test_a_leak_would_be_counted(monkeypatch: pytest.MonkeyPatch) -> None:
    """誘餌真的抓得到外洩：拿掉時間限制，每一題都會找到它。"""
    monkeypatch.setattr(
        "app.modules.knowledge.index.KnowledgeChunk.is_available", lambda self, as_of: True
    )
    summary, _ = evaluate_retrieval([knowledge_chunk()], [GoldQuery("sweep")], as_of=LATER)
    assert summary["future_leaks"] == 1


def test_a_renamed_heading_is_an_error_not_a_miss() -> None:
    with pytest.raises(ValueError, match="標準答案不在知識庫裡"):
        evaluate_retrieval([knowledge_chunk()], [GoldQuery("x", ("改名了",))], as_of=LATER)


def test_project_documents_do_not_regress() -> None:
    """門檻略低於第一次的成績（Recall@5 0.85、MRR 0.685）：防止退步，不是品質的證明。"""
    summary, _ = evaluate_retrieval(
        script.rule_chunks(REPO_ROOT), script.QUERIES, as_of=AUTHORED_AT + timedelta(days=1)
    )
    assert summary["recall_at_k"] >= 0.8
    assert summary["mrr"] >= 0.6
    assert summary["correctly_empty"] >= 3
    assert summary["future_leaks"] == 0


def test_script_reports_every_question(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    monkeypatch.setattr("sys.argv", ["evaluate_retrieval"])
    with caplog.at_level(logging.INFO):
        script.main()
    assert all(gold.query in caplog.text for gold in script.QUERIES)
    assert "recall_at_k" in caplog.text
