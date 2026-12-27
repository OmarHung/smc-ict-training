# V2 遷移計畫（Migration Plan）

> 建立於 2026-12-26，根據 [`V2_GAP_ANALYSIS.md`](V2_GAP_ANALYSIS.md)。
> 進度見 [`IMPLEMENTATION_STATUS.md`](IMPLEMENTATION_STATUS.md)；長期 Roadmap 見 [`DEVELOPMENT_ROADMAP.md`](DEVELOPMENT_ROADMAP.md)。

## 1. 不變的事

1. V1 的模組、資料、模型、回測結果與模擬交易紀錄全部保留。
2. 既有的決策方式不變：沒有使用 LLM 的設定，識別碼與結果逐位元相同（有測試鎖住）。
3. 只有歷史回測與模擬交易，沒有實盤。任何階段都不會自動啟用模型或策略。
4. LLM **只能否決，不能促成**交易：價位、部位大小與風險限制都由既有的程式決定。

## 2. 三種決策模式

| 模式 | 意思 | 設定 |
|---|---|---|
| `RULE_BASED` | 規則 → 風險 | 沒有 `ai_filters`，也沒有 `llm_reviews`（V1 的預設） |
| `ML_ASSISTED` | 規則 → 模型門檻 → 風險 | `ai_filters` |
| `LLM_HYBRID` | 規則 → Agent 審查 → 風險 | `llm_reviews` |

- 模式由設定的內容**推導**，不是另一個可能互相矛盾的開關。設定可以附上選填的 `decision_mode`，與內容不符就拒絕。
- 一次回測可以同時比較幾個模式：基準一定是 `RULE_BASED`，其餘各是一個 variant，並標明自己的模式。
- 三種模式共用同一批市場資料、Setup、成本模型、撮合與風險引擎，唯一的差別是中間那一道關卡：

```
Setup（規則引擎）
  │  setup_rules → market_conditions → risk_reward → stop_loss
  ▼
RULE_BASED：（無）   ML_ASSISTED：model_filter   LLM_HYBRID：llm_review
  │
  ▼  position_size → risk_limits（既有、獨立的風險引擎）
BUY / SELL / WAIT / REJECT
```

### 2.1 LLM_HYBRID 的資料流

1. **審查（review set，背景工作）**：對一份回測設定裡每一個通過規則的 Setup，以它成立的時刻為 `as_of` 建立不可變的
   快照，執行 Agent，保存完整的紀錄（prompt 摘要、工具呼叫、報告、token、最後的候選決策）。
2. **關卡（決定性程式）**：驗證 Agent 的候選決策——方向、Setup、風險預覽、Critic 的結論——得到 `approve` 或
   `wait` / `reject` / `abstain`。
3. **重播（回測）**：回測以 `llm_reviews: [{review_set_id}]` 引用審查，不呼叫 LLM。沒有紀錄就是沒有通過。

審查與回測的設定（除了 `llm_reviews`）以及市場資料版本必須完全相同，否則拒絕。

## 3. 介面

| 介面 | 位置 | 作用 |
|---|---|---|
| `LLMProvider` | `app/modules/llm/provider.py` | 一次「訊息 + 工具 + 輸出 schema → 回應」。領域程式不知道是哪一家 |
| Adapter | `app/adapters/llm/` | Anthropic（官方 SDK）與離線 provider（決定性，只供測試與展示） |
| `ToolGateway` | `app/modules/tool_gateway/` | V1 能力的唯一入口：strict schema、角色 allowlist、伺服器注入 `as_of`、預算、稽核 |
| `KnowledgeIndex` | `app/modules/knowledge/` | 檢索。之後可以換成 pgvector 而不影響 Agent |
| `ReviewGate` | `app/modules/backtesting/simulator.py` | 回測引擎看到的只有「這個 Setup 審查過了嗎」 |

V1 模組不需要修改就能被工具使用：工具是薄的 adapter，計算仍由 V1 的程式完成。

## 4. 階段

每個階段的共同驗收條件：既有測試全部通過、新功能有測試、既有資料相容、文件更新、一個可以單獨回復的 commit。

| # | 階段 | 內容 | 驗收條件 | 依賴 |
|---|---|---|---|---|
| 1 | 架構相容性 | `DecisionMode`、`llm_review` 檢查、`llm_reviews` 設定、`ReviewGate` | V1 設定的 fingerprint 與結果 checksum 不變；審查通過也不能繞過規則與風險 | — |
| 2 | LLM Provider | 介面、Anthropic adapter、離線 provider、設定 | 拒答、截斷、逾時、格式錯誤都有明確的結果；沒有金鑰時系統照常啟動 | — |
| 3 | RAG | 來源治理、切分、檢索、引用、撤回 | 未核准、已撤回、`as_of` 之後的內容檢索不到；注入的指令不會進入 prompt 的系統區 | — |
| 4 | Tool Gateway | 工具、權限、預算、稽核 | 未授權、多餘欄位、未來時間、超出預算全部被拒絕而且留下紀錄 | 3 |
| 5 | 多 Agent 協作 | 角色、報告 schema、狀態機、single-agent 對照 | 缺資料就棄權；捏造的引用、錯誤的 run / as_of 被擋下 | 2、4 |
| 6 | 推理引擎 | Reasoning、Critic、Decision 的 prompt 與決定性關卡 | Critic 阻擋、風險預覽失敗、方向不符一律不核准 | 5 |
| 7 | Hybrid 決策 | review set 背景工作、API、回測重播、與基準比較 | 同一份審查重播兩次 checksum 相同；資料版本不同就拒絕 | 1、6 |
| 7b | LLM 旁觀模擬交易 | 每個新 Setup 在到期前由 LLM 判斷一次並存下來，不影響帳戶 | 帳戶內容與沒有旁觀時完全相同；逾期記成錯過、不補問 | 7 |
| 8 | Trading Memory | 審查與結果的記憶，依時間檢索 | 結果還沒成熟的記憶檢索不到 | 7 |
| 9 | Reflection | 已結束交易的檢討，需要人工審核 | 不改寫原始紀錄；不影響正式規則 | 8 |
| 10 | LLM 評估 | 引用正確性、schema、棄權、交易面比較 | 固定的測試集，結果可重現；品質與獲利分開報告 | 7 |
| 11 | SFT 資料工廠 | 匯出審核過的訓練樣本 | 時間切分、去重、授權檢查 | 9、10 |
| 12 | LoRA / QLoRA | 訓練 CLI | 極小模型的 smoke run；**正式訓練需要 GPU** | 11 |
| 13 | DPO | 偏好資料與訓練 | 同上 | 12 |
| 14 | RL | Gymnasium 環境、action mask | 沒有未來資料、違規動作無法成交 | 1 |
| 15 | Research Lab | 策略 DSL、預先登記、預算、封存 holdout | Agent 看不到 holdout、不能部署 | 10 |
| 16 | Continuous Learning | 漂移、重新訓練、champion / challenger、回復 | 一律需要人工核准 | 10 |

相對於原本優先順序的調整：LLM_HYBRID 的模擬交易從第 7 階段獨立出來（7b）。模擬交易每次從頭重算並與已存的比對，
LLM 的輸出不能重現，所以必須先固定紀錄，風險比回測重播高，應該在回測驗證之後才做。

7b 後來改成**旁觀**：原本的設計是在 tick 內讓 LLM 過濾進場，但還沒有證據顯示 LLM 有幫助，而且會讓正在驗收的帳戶
依賴 LLM。旁觀得到同樣的證據（判斷在結果出現之前就存下來），帳戶完全不變。有證據之後再決定要不要讓 LLM 參與進場。

## 5. 資料庫遷移（`0008`）

| 動作 | 內容 | 對既有資料的影響 |
|---|---|---|
| 新增 | `knowledge_sources`、`knowledge_chunks` | 無 |
| 新增 | `llm_review_sets`、`agent_runs`、`agent_steps`、`tool_calls` | 無 |
| 加欄位 | `backtest_results.review_set_id`（NULL，FK RESTRICT） | 既有的列是 NULL |
| 放寬 | `is_baseline = (model_id IS NULL)` → `is_baseline = (model_id IS NULL AND review_set_id IS NULL)` | 既有的列一定成立 |

- `downgrade`：先確認沒有任何 LLM 變體的結果；有的話停下並說明，不默默刪除。
- 部署順序：備份 → `alembic upgrade head` → 換新映像。**V1 的映像不能直接用在 `0008` 的資料庫上**
  （它的 `migrate` 找不到這個 revision，健康檢查也會回報不一致），所以要先 downgrade。

### `0009`（階段 8、9）

只新增 `memory_episodes` 與 `memory_reflections`，不改動既有的列。被記住的審查與模擬帳戶從此不能直接刪除（RESTRICT）。
`downgrade` 遇到反思或審查案例會停下說明；模擬交易的案例由排程重新產生，不擋降級。

### `0010`（階段 10）

新增 `llm_evaluations`，並在 `llm_review_sets` 加上 `disabled_sources`（預設 `[]`，既有的審查都是「沒有關掉任何來源」）。
`downgrade` 遇到評估或關掉來源的審查會停下說明。

### `0011`（階段 7b）

在 `llm_review_sets` 加上 `account_id`（NULL，FK RESTRICT；既有的審查都是 NULL）與一個 partial unique index
（一個帳戶同時只有一份 `observing` 的旁觀）。`downgrade` 遇到旁觀會停下說明。

### `0012`（階段 16 的監控）

`monitoring_checks`、`monitoring_alerts`：兩張新的表，不碰既有的資料，沒有外鍵。`downgrade` 直接刪除。

### `0013`（階段 15）

`research_experiments`、`research_holdout_runs`：兩張新的表，不碰既有的資料，沒有外鍵。`downgrade` 遇到研究紀錄會停下說明。

### `0014`（階段 16 的型態準度）

`pattern_health_results`：一張新的表，不碰既有的資料，沒有外鍵。`downgrade` 直接刪除；內容可以由行情重新計算。

## 6. 回復

| 情況 | 做法 |
|---|---|
| 不想使用 LLM | 不設定 `LLM_PROVIDER`（預設 `disabled`）。其他功能完全不受影響 |
| 某個階段有問題 | `git revert` 那個階段的 commit |
| 要回到 V1 | 先用 V2 的映像執行 `alembic downgrade 0007`（有評估、反思、審查案例或 LLM 變體的回測時會停下來說明），再換回 `main` 的映像 |

## 7. 不在這次範圍

實盤、交易所憑證、自動啟用模型或策略、從零訓練語言模型。
