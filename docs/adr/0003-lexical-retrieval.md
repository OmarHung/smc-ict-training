# ADR-0003：先用 lexical 檢索，不導入向量資料庫

狀態：採用（2026-12-26）

知識來源目前只有兩份自己撰寫的規則文件，段落數以百計。BM25（中文以相鄰兩字為單位）在行程內建立索引就夠用，
結果決定性、可以重現，也不需要 embedding 服務或更換 PostgreSQL 映像。

`KnowledgeIndex.search(query, as_of=, top_k=)` 是替換點。出現以下情況時再評估 pgvector：來源超過數千段、
或固定的檢索測試集證明 lexical 找不到應該找到的段落。
