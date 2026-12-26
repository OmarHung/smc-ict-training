# V2 差異分析（Gap Analysis）

> 稽核日期：2026-12-26。稽核對象：commit `9a97b36`（V1 Phase 1–7 完成）。
> 規格：[`SMC-ICT-Autonomous-Trading-AI-V2.md`](../SMC-ICT-Autonomous-Trading-AI-V2.md)（以下以「§」標示它的章節）。
> 這份文件記錄的是**稽核當時**的狀態；V2 開發之後的現況見 [`IMPLEMENTATION_STATUS.md`](IMPLEMENTATION_STATUS.md)。

## 1. 判斷方式

| 分類 | 意思 |
|---|---|
| `COMPLETED` | 程式存在、有測試、測試通過，而且行為符合 V2 的要求 |
| `PARTIAL` | 有可用的實作，但少了 V2 要求的一部分（列出缺什麼） |
| `MISSING` | 沒有實作 |
| `INCOMPATIBLE` | 有實作，但設計與 V2 的要求互斥，不能只靠新增解決 |
| `NEEDS_VALIDATION` | 程式與自動化測試都有，但缺少只有實際長時間執行或外部環境才能提供的證據 |

依據是程式碼與測試結果，不是文件的宣稱。路徑省略 `backend/`；測試路徑省略 `backend/tests/`。

### 1.1 稽核時執行的檢查

| 檢查 | 結果 |
|---|---|
| 後端 `ruff check app scripts tests alembic` | 通過 |
| 後端 `bandit` | 沒有發現 |
| 後端 `pytest`（全部，6 片並行，見 `scripts/test-backend-parallel.sh`） | 通過：3,548 個測試，沒有失敗也沒有略過；涵蓋率 90% |
| 前端 `pnpm lint`、`pnpm test` | 通過：231 個檔案、3,349 個測試 |
| 資料庫（唯讀查詢） | Alembic `0007`；BTC / ETH 永續 5m 各約 208,600 根、15m 69,542 根（自 2025-01-01），1H 26,170、4H 6,543、1D 1,090（自 2024-01-01）；**沒有 1m** |
| 既有紀錄 | 回測 10 次（全部成功）、交易 2,967 筆、模型 36 個、資料集版本 3 個、模擬帳戶 4 個（全部已停止、沒有錯誤） |
| 外部環境 | 沒有 LLM 金鑰（`.env` 與環境變數都沒有）、沒有 NVIDIA GPU、沒有本機推論服務 |

## 2. 總結

- **V1 的量化核心可以直接重用**：市場資料、規則引擎、Setup、特徵、標籤、資料集、傳統 ML、回測、風險、模擬交易都是
  `COMPLETED` 或 `PARTIAL`。沒有任何一個需要重寫。
- **V2 新增的 LLM 層全部是 `MISSING`**：Provider、RAG、Tool Gateway、Agents、Memory、Reflection、LLM 評估、
  SFT / DPO / RL、Research Lab、Continuous Learning。
- **沒有 `INCOMPATIBLE` 的模組**，但有五個地方與 V2 的字面要求不同，要以 ADR 記錄（見第 6 節）。
- **現況沒有可獲利的策略**：沒有任何模型通過啟用檢查；純規則策略扣除成本後是虧損的（2026-01-15 ～ 12-25：144 筆、
  −13.98%）。V2 的 LLM 層是在這個前提上增加的，不能假設它會改善績效——要用同一個回測引擎證明。

## 3. 逐模組稽核

### 3.1 市場資料（§3）

| V2 項目 | 分類 | 程式碼 | 測試 | 依據 |
|---|---|---|---|---|
| Provider 介面、OKX adapter、rate limit、重試 | COMPLETED | `app/modules/market_data/{provider,resilience}.py`、`app/adapters/exchanges/okx.py` | `unit/test_okx_provider.py`、`test_resilience.py` | Protocol 與 adapter 分離，mock transport 測試分頁與錯誤 |
| 回補、增量同步、冪等寫入 | COMPLETED | `app/services/market_sync.py`、`app/repositories/market_data.py` | `integration/test_market_sync.py`、`test_market_repository.py` | 重複同步不產生重複；未收盤與已收盤分離 |
| 品質檢查（OHLC、對齊、缺洞、離群） | COMPLETED | `app/modules/market_data/validation.py`、`app/services/market_quality.py` | `unit/test_candle_validation.py` | 缺漏只標記，不插值 |
| CSV / Parquet 匯入匯出 | COMPLETED | `app/modules/market_data/candle_files.py`、`scripts/{import,export}_candles.py` | `integration/test_market_import.py`、`test_market_files_cli.py` | — |
| 資料快照（freeze、manifest、hash） | PARTIAL | `app/services/dataset_source.py`（`source_data_version`）、`backtest_source.py`（`data_version`） | `integration/test_backtest_run.py`、`test_dataset_build.py` | 每次使用都記下內容雜湊，能發現資料改變；**沒有把那一份資料另外保存下來**，改變之後無法還原 |
| `available_at`、`revision` 欄位 | PARTIAL | `app/models/market.py` | `leakage/` | 以 `close_time` 當作可用時間（K 線成立）；修訂會覆寫舊值，不保留舊版本 |
| 資金費率 | COMPLETED | `market_sync.py`、`funding_rates` | `unit/test_funding_validation.py` | 公布與實際結算分開使用 |
| Open interest、訂單簿、清算 | PARTIAL | `app/models/market.py` 有資料表 | — | 有儲存結構，沒有任何分析使用；規則只用 OHLCV |
| WebSocket 串流 | MISSING | — | — | 以排程輪詢 REST；對「收盤後才決策」的策略足夠 |

### 3.2 SMC / ICT 規則引擎（§4）

| V2 項目 | 分類 | 程式碼 | 測試 | 依據 |
|---|---|---|---|---|
| Swing、BOS、CHoCH、MSS、Displacement | COMPLETED | `app/modules/smc/{swings,structure,displacement}.py` | `unit/test_smc_{swings,structure,displacement_fvg}.py` | 手算案例 |
| EQH/EQL、BSL/SSL、Sweep、PDH/PWH/PMH | COMPLETED | `smc/{liquidity,windows}.py` | `unit/test_smc_liquidity.py` | 明確標示是由價格推定，不是實際掛單 |
| OB、Mitigation、Breaker、FVG 生命週期 | COMPLETED | `smc/{order_blocks,fvg,zones}.py` | `unit/test_smc_{order_blocks,displacement_fvg}.py` | 狀態變化帶時間，可以重建歷史狀態 |
| Dealing range、Premium / Discount、OTE、時段 | COMPLETED | `smc/{premium_discount,sessions}.py` | `unit/test_smc_sessions.py`、`test_smc_engine.py` | DST 有測試 |
| 多時間框架、因果性 | COMPLETED | `smc/multi_timeframe.py` | `unit/test_smc_multi_timeframe.py`、`leakage/test_smc_engine_leakage.py` | prefix invariance、改變未來不影響過去 |
| 版本化的設定 | COMPLETED | `smc/config.py`（`RULE_VERSION`） | `unit/test_smc_config.py` | 版本進入資料集與回測的識別碼 |
| Setup：Sweep+MSS+FVG、OB、Breaker、OTE、Silver Bullet、Judas | COMPLETED | `app/modules/setups/models/` | `unit/test_setup_*.py`、`leakage/test_setup_leakage.py` | 六個模型，多空各一案例 |
| SMT、AMD、Turtle Soup、Opening Range、Daily/Weekly Profile、ICT 2022 | MISSING | — | — | `docs/strategies/ICT_MODELS.md` 第 9 節已如實列為未實作 |
| 人工標註、偵測器與標註的比較 | MISSING | — | — | 沒有資料表、API 或畫面 |

### 3.3 特徵、標籤、資料集（§5）

| V2 項目 | 分類 | 程式碼 | 測試 | 依據 |
|---|---|---|---|---|
| 特徵（價格、SMC、市場、策略） | COMPLETED | `app/modules/features/extractor.py` | `unit/test_features.py`、`leakage/test_dataset_leakage.py` | 缺 SMT / AMD / OI 特徵（來源不存在） |
| Triple Barrier、含成本的 R、同根判定 | COMPLETED | `app/modules/labels/` | `unit/test_labels_*.py`、`leakage/test_label_leakage.py` | 標籤與回測的一致性另有 `unit/test_backtest_label_consistency.py` |
| 時間切分、purge、embargo、權重 | COMPLETED | `app/modules/datasets/splits.py` | `unit/test_dataset_splits.py` | — |
| 資料集版本、manifest、匯出 | COMPLETED | `app/modules/datasets/`、`app/services/dataset_*.py` | `integration/test_dataset_*.py` | — |
| 封存的 final holdout | PARTIAL | `splits.py` 的 test 段 | — | 有測試段，但沒有「封存、只能用一次」的存取控制。Research Lab 開始之前必須補上 |

### 3.4 傳統 ML（§6）

| V2 項目 | 分類 | 程式碼 | 測試 | 依據 |
|---|---|---|---|---|
| LR / RF / XGBoost / LightGBM、分類與迴歸 | COMPLETED | `app/modules/training/` | `unit/test_training_*.py`、`leakage/test_training_leakage.py` | — |
| 校準、指標、SHAP | COMPLETED | `training/{calibration,metrics,explain}.py` | 同上 | 沒有獨立的 calibration 時間段時會說明 |
| MLflow、Model Registry、啟用檢查 | COMPLETED | `training/{tracking,gates}.py`、`app/services/model_api.py` | `integration/test_model_api.py`、`unit/test_training_gates.py` | 沒通過檢查的模型不能啟用；沒有自動啟用 |
| 成交機率、OOD 判定 | MISSING | — | — | 只有 Setup 結果的模型；沒有「輸入離訓練資料太遠就棄權」 |

### 3.5 回測（§15）

| V2 項目 | 分類 | 程式碼 | 測試 | 依據 |
|---|---|---|---|---|
| 事件驅動、同一個引擎供回測與模擬交易 | COMPLETED | `app/modules/backtesting/simulator.py` | `unit/test_backtest_*.py`、`leakage/test_backtest_leakage.py` | 訊號之後的 K 線才可能成交 |
| 限價 / 市價 / 觸價、分批、保本、移動停損、資金費率 | COMPLETED | `backtesting/broker.py` | `unit/test_backtest_{entry,exit,costs}.py` | — |
| 績效、信賴區間、與基準比較、樣本外 | COMPLETED | `backtesting/{metrics,report}.py` | `unit/test_backtest_{metrics,report}.py` | 結論只看樣本外；筆數不足不下結論 |
| 可重現（識別碼、checksum） | COMPLETED | `backtesting/config.py`、`report.py` | `integration/test_backtest_run.py` | — |
| Walk-forward、stress、參數敏感度 | PARTIAL | — | — | 可以自己跑多個回測來做，沒有一次完成的功能 |
| 強制平倉、逐倉 / 全倉 | PARTIAL | `decision/engine.py`（只檢查停損在預估強平價之前） | `unit/test_decision_engine.py` | 沒有模擬；文件有說明 |
| LLM / Agent 變體的比較、recorded replay | MISSING | — | — | 比較的骨架（`Variant`、`compare_with_baseline`）可以重用 |

### 3.6 決策與風險（§16.1）

| V2 項目 | 分類 | 程式碼 | 測試 | 依據 |
|---|---|---|---|---|
| 獨立的風險引擎、部位大小 | COMPLETED | `app/modules/risk_management/` | `unit/test_risk_*.py`、`test_backtest_account_limits.py` | 不 import 模型；拒絕不能被覆寫 |
| 決策引擎（規則 → 模型門檻 → 風險） | COMPLETED | `app/modules/decision/engine.py` | `unit/test_decision_engine.py` | 模型只能否決 |
| 決策模式（可配置 `RULE_BASED` / `ML_ASSISTED` / `LLM_HYBRID`） | PARTIAL | `BacktestSpec.ai_filters` | — | 前兩種實際上已經存在（有沒有 `ai_filters`），但沒有名稱；第三種沒有 |
| 風險 policy 的版本、operator 核准、kill switch | PARTIAL | `RiskLimits` 是每個帳戶設定的一部分；`/paper-trading/stop` | `integration/test_paper_api.py` | 停止帳戶等同單一帳戶的 kill switch；沒有全域的、也沒有 policy 版本表 |

### 3.7 模擬交易（§16.2）

| V2 項目 | 分類 | 程式碼 | 測試 | 依據 |
|---|---|---|---|---|
| 帳戶、訊號、委託、部位、交易、損益 | COMPLETED | `app/modules/paper_trading/`、`app/services/paper_tick.py` | `integration/test_paper_*.py`、`leakage/test_paper_leakage.py` | 每次從頭重算並與已存的比對，不一致就停下 |
| 長時間實跑 | NEEDS_VALIDATION | 同上 | — | 4 個帳戶都是短時間執行後停止；沒有連續數天的紀錄 |
| 沒有實盤 | COMPLETED | `app/core/startup.py`、`trading_accounts.mode = 'paper'` 的 CHECK | `unit/test_config.py` | `LIVE_TRADING_ENABLED=true` 拒絕啟動 |

### 3.8 LLM、知識、Agent（§7–§11）

| V2 項目 | 分類 | 依據 |
|---|---|---|
| LLM Provider 介面、Prompt 版本、用量與成本 | MISSING | 全 repo 沒有任何 LLM 呼叫 |
| RAG：來源治理、切分、檢索、引用、撤回 | MISSING | 沒有知識庫資料表；PostgreSQL 映像沒有 pgvector（有 `pg_trgm` 與 FTS） |
| Tool Gateway：strict schema、allowlist、as_of 注入、稽核 | MISSING | — |
| 10 個 Agent、Orchestrator、AgentReport | MISSING | — |
| 決策理由的保存與追溯 | PARTIAL | 規則 / 模型 / 風險的每一項檢查都有保存（`trading_signals`、`Decision.checks`）；沒有 LLM 的部分 |
| Trading Memory、Reflection | MISSING | 原始資料（訊號、交易、當下的 Setup）已經有，可以作為來源 |
| LLM 評估套件 | MISSING | — |

### 3.9 訓練、研究、持續學習（§12–§14、§19）

| V2 項目 | 分類 | 依據 |
|---|---|---|
| SFT 資料工廠、LoRA / QLoRA、DPO | MISSING | 需要先有審核過的 Agent 紀錄；正式訓練需要 GPU |
| RL 環境與 policy | MISSING | 回測引擎可以作為環境的核心 |
| Research Lab、策略 DSL、預先登記 | MISSING | `SetupDefinition` 的 JSON（嚴格解析、有上下界）可以作為 DSL 的基礎 |
| 漂移偵測、重新訓練、champion / challenger | MISSING | V1 Phase 8 尚未開始。Model Registry 與啟用檢查可以重用 |

### 3.10 平台（§2.1、§17、§18、§19.3）

| V2 項目 | 分類 | 程式碼 | 依據 |
|---|---|---|---|
| Migration、背景工作、重試、中斷復原 | COMPLETED | `alembic/`、`app/services/job_runner.py` | `integration/test_job_runner.py`、`test_database_foundation.py` |
| API envelope、rate limit、稽核 | COMPLETED | `app/core/`、`app/services/audit.py` | `unit/test_api_foundation.py`、`test_rate_limit.py` |
| RBAC（viewer … admin） | PARTIAL | `app/core/security.py` | 只有一把管理金鑰；讀取不需要登入。單人本機使用可以接受，多人使用不行 |
| 工作取消、BLOCKED 狀態 | PARTIAL | `app/core/jobs.py` | 有時間上限與重試，沒有取消 |
| 前端 1、2、5–6、8–9（Overview、Chart、資料集、模型、回測、Paper） | COMPLETED | `frontend/src/features/` | 前端測試 |
| 前端 3、4、7、10（AI Analysis、Knowledge、Research、Monitoring） | MISSING | — | — |
| CLI | PARTIAL | `scripts/` 有匯入匯出 | V2 列的 `agent replay`、`research run`、`train` 等沒有 |
| CI | MISSING | — | 沒有 workflow；測試以本機指令執行 |
| 瀏覽器 E2E 測試 | MISSING | — | 有元件層級的流程測試，沒有真正的瀏覽器測試 |
| 威脅模型、ADR、狀態文件 | MISSING | — | 由 V2 階段 1 建立 |

## 4. 可以重用、需要擴充、需要重構、需要新增

| 類別 | 模組 |
|---|---|
| **直接重用**（不修改） | 市場資料、規則引擎、Setup 模型、特徵、標籤、資料集、訓練、Registry、風險引擎、撮合、績效、`job_runner`、稽核 |
| **擴充**（向後相容的新增） | `DecisionEngine.decide`（多一項選填的檢查）、`BacktestSpec`（多一個選填欄位）、`simulate`（多一個選填的審查關卡）、`backtest_store`（多一種 variant）、回測 API（多兩個輸出欄位）、`config.py`（LLM 設定） |
| **重構** | **沒有**必要的重構。V1 的純運算模組已經與資料庫、API 分離，新的層可以用 adapter 接上 |
| **新增** | `modules/llm`、`modules/knowledge`、`modules/tool_gateway`、`modules/agents`、`adapters/llm`、對應的 service / worker / API；之後是 memory、reflection、evaluation、research |

新增模組之間的相依（箭頭代表「依賴」）：

```
回測 / 模擬交易 ──讀已保存的審查結果──▶ review set（資料庫）
                                          ▲
                    services/review_run ──┤
                       │        │         │
                       ▼        ▼         │
                    agents ─▶ tool_gateway ─▶ V1 模組（smc / setups / training / decision / risk）
                       │            └──────▶ knowledge
                       ▼
                      llm（介面）◀── adapters/llm（Anthropic、離線）
```

LLM 層依賴 V1；V1 的純運算模組不依賴 LLM 層。

## 5. 資料庫與 API

- **Migration**：新增 `0008`，只建立新的資料表、在 `backtest_results` 加一個可以是 NULL 的欄位，並把一條 CHECK 放寬。
  不改寫、不刪除任何既有的列。可以 downgrade（前提是沒有 LLM 變體的回測結果）。細節見遷移計畫第 5 節。
- **API**：`/api/v1` 既有的路徑、輸入與輸出都不變；只新增路徑與選填欄位。前端的 zod schema 不是 strict，會忽略多的欄位。
- **識別碼與 checksum**：沒有使用 LLM 的設定，`to_dict()`、fingerprint、結果 checksum 必須與 V1 逐位元相同，
  這一點要有測試鎖住。

## 6. 與 V2 字面要求不同的地方（以 ADR 記錄）

| V2 的寫法 | 採用的做法 | 原因 |
|---|---|---|
| 回測時由 LLM 即時決策，或使用 recorded cache | 只用**預先錄製、完整保存**的審查結果重播（ADR-0002） | LLM 的輸出不能逐字重現；V1 的回測以 checksum 保證可重現 |
| `prompts/` 在 repo 根目錄 | `backend/app/prompts/`（ADR-0004） | Docker 的 build context 是 `backend/`；放在外面，映像裡會沒有 prompt |
| pgvector + embedding | 先用 lexical 檢索（ADR-0003） | V2 允許「初期可用簡單 lexical baseline」；換資料庫映像會影響既有資料卷 |
| `domain/`、`modules/ict` 等目錄 | 沿用 V1 的目錄 | 只搬檔案沒有好處，風險卻是全面的 |
| 金額使用 NUMERIC | K 線是 NUMERIC；回測與模擬帳本是 float | 改變型別會改變既有結果的 checksum；目前的誤差遠小於 tick |

## 7. 技術債與風險

| 項目 | 影響 | 處理 |
|---|---|---|
| 沒有真正的 LLM 環境 | 無法判斷 LLM 是否改善決策 | Provider 以官方 SDK 實作並用 stub 測試；真實連線測試標為 SKIP，不宣稱已驗證 |
| **LLM 的知識可能包含回測期間的行情** | 歷史回測可能高估 LLM | 設定要宣告模型的知識截止日；沒有宣告或在它之前的 Setup 不算樣本外，不下結論 |
| Prompt injection（知識庫、工具結果） | Agent 被誘導 | 清洗、角色 allowlist、伺服器注入 as_of、LLM 只能否決，並有對抗測試 |
| LLM 成本失控 | 費用 | 每次審查有 Setup 數、token、工具次數與時間上限；超過就棄權 |
| 只有一把管理金鑰 | 無法分權 | 列為已知限制；多人使用之前必須先做 RBAC |
| 資料修訂覆寫舊值 | 舊的審查結果可能對應不到目前的資料 | 審查結果綁定 `source_data_version`，不同就拒絕使用 |
| 沒有 CI | 回歸只靠自律 | 提供並行測試腳本；CI 需要使用者決定平台 |
| 沒有封存的 holdout | Research Lab 可能過度配適 | Research Lab 的前置條件，見遷移計畫 |
