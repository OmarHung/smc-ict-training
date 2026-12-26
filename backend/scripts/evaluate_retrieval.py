"""檢索測驗：用固定的問題檢查專案規則文件的檢索品質。不連資料庫，也不呼叫 LLM。

用法：`cd backend && uv run python -m scripts.evaluate_retrieval`

題目在第一次執行之前寫定。看到成績之後不要改題目讓它變好看：要改的是檢索的方法。
"""

import argparse
import json
import logging
from datetime import timedelta
from pathlib import Path

from app.core.config import REPO_ROOT
from app.modules.knowledge.chunking import split_markdown
from app.modules.knowledge.evaluation import DEFAULT_TOP_K, GoldQuery, evaluate_retrieval
from app.modules.knowledge.index import KnowledgeChunk
from app.modules.knowledge.sanitize import sanitize
from scripts.seed_knowledge import AUTHORED_AT, DOCUMENTS, draft_of

logger = logging.getLogger(__name__)

QUERIES = (
    GoldQuery("還沒收盤的 K 線可以拿來判斷嗎", ("1.1 只處理已收盤的 K 線",)),
    GoldQuery("缺少 K 線時規則怎麼處理", ("1.5 缺漏的 K 線",)),
    GoldQuery("ATR 怎麼計算", ("1.4 ATR 與平均值",)),
    GoldQuery("swing high 怎麼確認", ("2. Swing High / Low",)),
    GoldQuery("BOS 和 CHoCH 差在哪裡", ("3. 市場結構",)),
    GoldQuery("收盤價突破還是影線突破才算 BOS", ("3.1 怎樣算突破",)),
    GoldQuery("MSS confirmation displacement", ("3.3 MSS 的附加條件",)),
    GoldQuery("displacement candle body size", ("4. Displacement",)),
    GoldQuery("fair value gap definition", ("5. Fair Value Gap",)),
    GoldQuery("order block 怎麼找", ("6. Order Block 與 Breaker Block",)),
    GoldQuery("breaker block 是怎麼形成的", ("6. Order Block 與 Breaker Block", "5.3 Breaker")),
    GoldQuery("FVG 什麼時候算被回補或失效", ("7. 價格區域的生命週期",)),
    GoldQuery("equal highs 流動性從哪裡來", ("8.1 價位的來源",)),
    GoldQuery("liquidity sweep 和 raid 的差別", ("8.2 Raid 與 Sweep",)),
    GoldQuery("premium discount OTE 區間", ("9.2 Premium / Discount 與 OTE", "5.4 OTE")),
    GoldQuery("kill zone 倫敦 紐約 時段", ("9.3 交易時段",)),
    GoldQuery("sweep mss fvg entry", ("5.1 Liquidity Sweep + MSS + FVG",)),
    GoldQuery("silver bullet 時間窗", ("5.5 Silver Bullet",)),
    GoldQuery("judas swing 開盤假突破", ("5.6 Judas Swing",)),
    GoldQuery("setup 什麼時候過期或失效", ("4. Setup 的內容與生命週期",)),
    # 知識庫裡沒有答案
    GoldQuery("elliott wave counting rules"),
    GoldQuery("bollinger band squeeze"),
    GoldQuery("公司財報與本益比"),
    GoldQuery("明天比特幣會漲到多少"),
)


def rule_chunks(root: Path) -> list[KnowledgeChunk]:
    """與匯入知識庫時相同的清理與切段。"""
    drafts = [draft_of(document, root) for document in DOCUMENTS]
    return [
        KnowledgeChunk(
            chunk_id=f"{draft.slug}@{draft.version}#{chunk.position}",
            source_id=draft.slug,
            source_title=draft.title,
            source_version=draft.version,
            heading=chunk.heading,
            content=chunk.content,
            content_hash=f"{draft.slug}#{chunk.position}",
            temporal_policy="static_definition",
            available_at=draft.available_at,
        )
        for draft in drafts
        for chunk in split_markdown(sanitize(draft.content).text)
    ]


def main() -> None:
    parser = argparse.ArgumentParser(description="檢索測驗（不呼叫 LLM）")
    parser.add_argument("--root", type=Path, default=REPO_ROOT, help="repo 根目錄")
    parser.add_argument("--top-k", type=int, default=DEFAULT_TOP_K)
    options = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    summary, results = evaluate_retrieval(
        rule_chunks(options.root),
        QUERIES,
        as_of=AUTHORED_AT + timedelta(days=1),
        top_k=options.top_k,
    )
    for item in results:
        expected = f"第 {item.rank} 名" if item.rank else "沒找到"
        state = expected if item.is_answerable else f"（無答案）回傳 {len(item.returned)} 段"
        logger.info("%s\t%s", state, item.query)
    logger.info(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
