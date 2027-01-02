# Development Roadmap

> 本文件記錄**實際進度**。狀態欄只有在「程式碼完成 + 測試通過 + 實際執行驗證過」之後才會標示為 ✅。
> 尚未動工的項目一律標示 ⬜，不會把規劃寫成已完成。

最後更新：2026-12-26（Phase 1 ～ Phase 7 完成並驗證；之後補了「訓練資料之前的期間算樣本外」與往回測，見第 5 節最後；Phase 8 只完成監控與警示）

狀態圖例：✅ 已完成並驗證　🟡 進行中　⬜ 尚未開始

---

## 1. 起始狀態與差異分析

專案啟動時（2026-12-25）repository 是**完全空白**的：沒有程式碼、沒有文件、沒有 git 紀錄、沒有環境設定。
因此規格書中的所有項目都屬於「待建立」，不存在需要沿用或重構的既有架構。

| 規格要求 | 起始狀態 | 目前狀態 |
|---|---|---|
| Repository 結構、Docker Compose、PostgreSQL、Redis | 無 | ✅ Phase 1 |
| FastAPI、SQLAlchemy、Alembic、Health Check | 無 | ✅ Phase 1 |
| Next.js 前端骨架、Basic Dashboard | 無 | ✅ Phase 1 |
| 市場資料收集（OKX adapter、回補、增量同步、品質檢查） | 無 | ✅ Phase 2 |
| SMC / ICT 規則引擎、多時間框架分析 | 無 | ✅ Phase 3 |
| Setup 偵測、特徵工程、標籤、資料集 | 無 | ✅ Phase 4 |
| ML 訓練、評估、SHAP、MLflow、Model Registry | 無 | ✅ Phase 5（訓練流程完成；真實資料上沒有模型通過啟用檢查） |
| Event-driven 回測、績效分析、基準比較、決策引擎、風險引擎 | 無 | ✅ Phase 6（回測引擎完成；真實資料上純規則策略扣除成本後虧損，沒有模型被證明能改善它） |
| Paper Trading（沿用 Phase 6 的決策引擎、風險引擎與撮合） | 無 | ✅ Phase 7（只有模擬，沒有實盤；成交在已收盤的 K 線上決定，不是逐筆即時撮合） |
| 持續學習、漂移偵測、重新訓練、Rollback | 無 | ✅ Phase 8（不會自動重新訓練或更換模型） |

### 開發環境實測結果（2026-12-25）

- macOS (Apple Silicon)、Docker 29 + Compose v5、Python 3.12（uv 管理）、Node 24 + pnpm 10。
- 本機 5432 已被既有 PostgreSQL 占用 → Compose 對外連接埠預設改為 **5433**（Postgres）、**6380**（Redis），且只綁定 `127.0.0.1`。
- OKX 公開市場資料 API 可直接連線（不需要 API Key），已實際取得 `BTC-USDT-SWAP` 合約規格。
- 檔案讀寫使用 polars 2.2（CSV / Parquet）。

---

## 2. 技術選型決策

| 項目 | 決定 | 理由 |
|---|---|---|
| Python 版本 | 3.12 | 規格要求 3.11+；3.12 對 LightGBM / XGBoost / SHAP 的 wheel 支援最穩定 |
| 套件管理 | uv（`uv.lock` 鎖定版本） | 可重現的安裝；Docker 內用 `uv sync --frozen` |
| API 資料庫存取 | async（`AsyncSession` + psycopg 3） | endpoint 不阻塞 event loop |
| 背景工作資料庫存取 | sync（`Session` + psycopg 3） | Celery 工作是 CPU / 批次導向，同步程式碼較單純 |
| 交易所連線 | 自行以 httpx 實作 OKX REST adapter | 完全掌握 rate limit、分頁與錯誤處理，且容易以 mock transport 測試；Provider Interface 保留加入 CCXT adapter 的空間 |
| 時序儲存 | 一般 PostgreSQL 資料表 | TimescaleDB 為選用；K 線的唯一鍵已包含時間欄位，未來可直接轉成 hypertable |
| 規則引擎形式 | **逐根 K 線遞增更新的狀態機**（非向量化批次運算） | 引擎在任何時刻都只看得到「已收盤」的 K 線，結構上不可能偷看未來；回測、資料集產生、Paper Trading 共用同一份程式碼 |
| 價格欄位型別 | `NUMERIC(30,12)` 儲存、讀出為 `float` | 精確儲存，數值運算維持效能 |
| 前端對後端 | Next.js server-side proxy（`/api/v1/*`） | 瀏覽器拿不到管理金鑰，也不直接連後端 |
| 格式化 / lint | black + isort + ruff + bandit | 依專案規範 |

---

## 3. 各階段任務與驗收

### Phase 1 — Project Foundation ✅

| 任務 | 狀態 |
|---|---|
| Repository 結構（backend / frontend / ml / data / docs / infra） | ✅ |
| Docker Compose：postgres、redis、migrate、backend、worker、frontend（+ 選用的 prometheus / grafana） | ✅ |
| 環境設定（pydantic-settings、`.env.example`、啟動前設定檢查） | ✅ |
| SQLAlchemy 2.x（sync + async engine）、命名規則、共用欄位 | ✅ |
| Alembic 與第一版 migration（exchanges、trading_symbols、system_events、audit_logs） | ✅ |
| FastAPI `create_app()`、統一回應 envelope、全域錯誤處理 | ✅ |
| Liveness `/health`、Readiness `/api/v1/health`（實際檢查 DB / migration / Redis / worker） | ✅ |
| `/api/v1/system/info`、Prometheus `/metrics` | ✅ |
| 管理金鑰驗證（`X-API-Key`，fail closed）、Rate limit | ✅ |
| Celery worker 與 `system.ping` 工作 | ✅ |
| 實盤下單防護：`LIVE_TRADING_ENABLED=true` 時拒絕啟動 | ✅ |
| Next.js 骨架、設計系統、Basic Dashboard、server-side proxy | ✅ |
| 測試：單元 + 整合（migration 往返、model/migration 一致性） | ✅ |

**驗收標準**：可以使用 Docker Compose 啟動整個系統，並正常完成資料庫連線及 API Health Check。
**驗收結果**：見本文件第 5 節「驗證紀錄」。

### Phase 2 — Market Data Engine ✅

| 任務 | 狀態 |
|---|---|
| Provider Interface（`MarketDataProvider`）與能力宣告（`DataCapability`） | ✅ |
| OKX adapter：K 線、合約規格、Funding Rate、Open Interest（快照 + 歷史）、Order Book、Ticker | ✅ |
| Rate limit 管理、重試（指數退避）、斷線後從進度游標恢復 | ✅ |
| 歷史回補、增量同步、同步進度追蹤（`data_sync_jobs`） | ✅ |
| 資料驗證：重複、缺漏、排序、OHLC 合理性、時間對齊、未收盤 K 線區分 | ✅ |
| 已收盤 K 線不可覆寫；收盤時間未到一律視為未收盤 | ✅ |
| 資料品質報告（`data_quality_reports`） | ✅ |
| CSV / Parquet / TradingView 匯入、匯出（命令列） | ✅ |
| 離線示範資料集（`data/raw/demo/`，真實 OKX 資料） | ✅ |
| API：`/market/symbols`、`/market/candles`、`/market/sync`、`/market/sync-jobs`、`/market/coverage`、`/market/quality-reports`、`/market/capabilities` | ✅ |
| 稽核紀錄（建立同步工作、檔案匯入） | ✅ |
| 前端：資料收集頁（`/market`）、K 線圖（`/market/chart`） | ✅ |

**驗收標準**：可以指定交易標的及日期區間，下載、儲存及查詢歷史 K 線。
**驗收結果**：已達成（後端與前端），見第 5 節「驗證紀錄」。

**規格書有列、但這個階段沒有做的項目**（如實列出，不視為完成）：

| 項目 | 現況 | 原因 / 之後的安排 |
|---|---|---|
| Liquidation Data | 未實作（`capabilities` 回報不支援） | 屬於選用資料；需要時再加入 adapter |
| Long / Short Ratio | 未實作（同上） | OKX 有對應的 endpoint，尚未接入 |
| Tick / Trade Data | 未實作 | 資料量大，目前的規則與特徵設計不需要 |
| Open Interest 歷史、Ticker / Bid / Ask | adapter 可取得並有測試，**尚未接到同步流程與資料表** | Phase 4 與 Phase 7 都沒有接入：特徵沒有用 OI；模擬交易在已收盤的 K 線上撮合，不使用即時報價 |
| Order Book | 只能手動觸發抓一筆快照 | Phase 7 沒有做連續收集（模擬交易不使用委託簿） |
| 自動排程的增量同步 | **只做了一部分**（Phase 7）：進行中的模擬交易每分鐘自動補它用到的商品與時間框架的 K 線與資金費率。沒有一般性的排程同步，其他資料仍需手動（或自行以 cron）呼叫 API | 需要時再加 |
| WebSocket 即時資料 | 未實作。Phase 7 用的是每分鐘輪詢已收盤的 K 線 | 需要逐筆即時撮合時再加 |
| 1m K 線 | 程式支援，但**尚未實際下載**（約 52 萬根 / 年 / 標的） | 需要時自行回補 |
| 透過 API 上傳檔案匯入 | 未實作，只有命令列工具 | 檔案上傳會擴大攻擊面，目前沒有需求 |

### Phase 3 — SMC / ICT Rule Engine ✅

| 任務 | 狀態 |
|---|---|
| Swing High / Low：左右根數可設定、Internal / External 兩個層級、HH / HL / LH / LL / EQH / EQL、已確認與未確認分開 | ✅ |
| BOS / CHoCH / MSS：三者各自獨立判定與記錄；突破確認方式可設定（收盤 / 影線、最小突破距離、Displacement） | ✅ |
| Displacement：ATR 倍數、實體比例、收盤位置、成交量、連續根數、相對動能、是否留下 FVG | ✅ |
| FVG / Inverse FVG：大小、中點、填補比例、回測、失效、有效期；第三根收盤後才成立 | ✅ |
| Order Block / Breaker Block：Internal / External、回測、失效、反轉 | ✅ |
| Liquidity：BSL / SSL、Equal Highs / Lows、PDH / PDL / PWH / PWL / PMH / PML、時段高低點、內部 / 外部；Raid 與 Sweep 分開，條件可設定 | ✅ |
| Dealing Range、Equilibrium、Premium / Discount、OTE | ✅ |
| Sessions、Kill Zones、Macro 時間窗、Midnight Open / Daily Open（以當地時間定義，自動處理日光節約時間） | ✅ |
| 多時間框架：依收盤時間合併、共用時鐘、標準化輸出 | ✅ |
| 規則設定、規則版本與識別碼；由 JSON 還原並嚴格驗證 | ✅ |
| 以合成 K 線建立可預期結果的測試、資料洩漏測試（含真實 OKX K 線） | ✅ |
| 分析結果寫入資料庫（`analysis_runs` 與十張結果資料表）、背景執行 | ✅ |
| API：`/analysis/run`、`/analysis/runs`、`/analysis/runs/{id}`、`/analysis/structure`、`/analysis/liquidity`、`/analysis/order-blocks`、`/analysis/fvg`、`/analysis/premium-discount`、`/analysis/sessions`、`/analysis/snapshot` | ✅ |
| `POST /analysis/runs/{id}/retry`：重新執行沒有完成的分析；worker 啟動時標記被中斷的分析；單次分析的時間上限 | ✅ |
| 稽核紀錄（建立分析、重新執行） | ✅ |
| 文件：`docs/concepts/SMC_RULES.md`（規則的實際定義與參數） | ✅ |
| 前端：分析頁（建立分析、分析紀錄與重新執行、多時間框架快照） | ✅ |
| 前端：K 線圖疊加 Swing、BOS / CHoCH / MSS、FVG、Order Block / Breaker、流動性、Premium / Discount、交易時段、Kill Zone / Macro；圖層個別開關、點選標記查看明細 | ✅ |

**驗收標準**：使用已知的合成 K 線案例可以產生預期的結構分析結果，並可繪製在前端圖表。
**驗收結果**：已達成。合成 K 線案例產生預期的結果（自動化測試）；真實 OKX K 線的分析結果可以繪製在前端圖表（在瀏覽器實際操作確認）。見第 5 節「驗證紀錄」。

**規格書有列、但這個階段沒有做的項目**（如實列出，不視為完成）：

| 項目 | 現況 | 原因 / 之後的安排 |
|---|---|---|
| ICT 進場模型：Judas Swing、Power of Three / AMD、SMT Divergence、Turtle Soup、Silver Bullet、Opening Range、Daily / Weekly Profile、ICT 2022 Model | Phase 3 沒有做。**Phase 4 實作了 Judas Swing 與 Silver Bullet**；其餘仍未實作 | 見 Phase 4 的「沒有做的項目」與 [`ICT_MODELS.md`](strategies/ICT_MODELS.md) |
| `GET /analysis/setups` | Phase 3 沒有做；**Phase 4 已實作** | |
| 以共用時鐘逐根執行的多時間框架結果寫入資料庫 | `MultiTimeframeEngine` 的結構結果仍然沒有存下來；API 的 `/analysis/snapshot` 是把各時間框架**各自獨立**的最新分析放在一起 | Phase 4 的 Setup 偵測以共用時鐘逐根執行，存下來的是 Setup（含它的依據），不是每個時刻的多時間框架狀態 |
| 尚未確認的 Swing 的 API 與圖表顯示 | 引擎可以查詢（`pending_swings`），API 與資料庫都不提供 | 未確認的結果不可以進入分析流程；有顯示需求時再加 |
| 增量分析（接續上一次的狀態） | 每次分析都從範圍內的第一根 K 線重新計算。Phase 7 的模擬交易也是每次從帳戶開始的那一刻（含暖機）重算，沒有接續狀態 | 重算讓結果與回測一致、不怕中斷；代價是運算量，所以帳戶有期限 |
| 刪除、清除分析結果 | 沒有 API，也沒有自動清除 | Phase 8 |
| 1m K 線的分析 | 程式支援，但**沒有實際執行過**（資料庫裡沒有 1m 資料） | 需要時先回補 1m K 線 |
| 成交量分布、Tick、委託簿相關的判定 | 未實作；所有規則只用 OHLCV | 目前沒有對應的資料 |
| 圖表上的 Entry、Stop Loss、Take Profit | Phase 3 沒有做；**Phase 4 已實作**（K 線圖的 Setup 圖層） | |
| 圖表上的開盤價（Daily Open、Midnight Open）、Displacement 標記 | API 有資料，圖表沒有畫 | 需要時再加 |
| 結果查詢的分頁 | 沒有游標分頁；超過筆數上限時回應會標示 `truncated`，要分段查詢 | 需要時再加 |
| 前端的端對端（E2E）自動化測試 | 沒有；前端有單元與元件測試，瀏覽器操作是手動驗證的 | 之後的階段視需要加入 |

### Phase 4 — Setup & Dataset Engine ✅

| 任務 | 狀態 |
|---|---|
| Setup 定義（設定檔）：必要 / 加分 / 排除條件各自獨立、進場 / 停損 / 停利 / 失效規則、HTF Bias；由 JSON 還原並嚴格驗證；定義的版本與識別碼 | ✅ |
| Setup Engine：以共用時鐘逐根執行多個時間框架的規則引擎，再評估 Setup；15m 的判斷只用當下已收盤的 1H / 4H | ✅ |
| 六個進場模型（plugin，各有獨立的規則、參數與測試）：Sweep + MSS + FVG、Order Block Retest、Breaker Retest、OTE Entry、Silver Bullet、Judas Swing | ✅ |
| 六份內建定義；Setup 的結果包含進場區域、進場價、停損、停利、風報比、每個條件的成立與否、依據（evidence） | ✅ |
| 特徵：Setup 成立當下擷取，91 個（價格行為、結構、流動性、區域、Premium / Discount、時間與時段、大週期趨勢、成交量、資金費率、條件）；方向正規化；不補值；特徵版本 | ✅ |
| Triple Barrier 標籤：TP First / SL First / Time Expired / Cancelled / Invalid Setup / Incomplete；限價成交規則；跳空；手續費與滑價；最大有利 / 不利幅度；每筆標籤保留判定依據 | ✅ |
| 同一根 K 線同時碰到停損與停利：先查小週期資料（必須完整涵蓋且與該 K 線一致），否則保守視為停損；任何情況都不假設停利先到 | ✅ |
| 市場狀態（規則式）：趨勢（多頭 / 空頭 / 盤整）與波動（高 / 一般 / 低） | ✅ |
| 資料集：建置配方、版本、篩選（方向、時段、市場狀態）、時間序切分（不隨機洗牌）、purge + embargo、walk-forward（摘要）、重疊樣本的權重、類別權重 | ✅ |
| 可重現性：配方識別碼、輸入資料的雜湊、內容的雜湊；同樣的輸入得到同樣的內容 | ✅ |
| 資料集品質檢查（14 項）與統計 | ✅ |
| 寫入資料庫（`feature_datasets`、`dataset_versions`、`detected_setups`、`feature_records`、`labels`）、背景建置、重新建置、時間與 K 線根數上限 | ✅ |
| API：`POST /datasets/build`、`POST /datasets/{id}/retry`、`GET /datasets`、`GET /datasets/{id}`、`GET /datasets/{id}/statistics`、`GET /datasets/{id}/samples`、`GET /datasets/{id}/export`（CSV / Parquet）、`GET /analysis/setups`、`GET /analysis/setup-definitions` | ✅ |
| 稽核紀錄（建立資料集、重新建置） | ✅ |
| 資料洩漏測試（合成資料）：Setup、特徵、標籤、切分、內容雜湊 | ✅ |
| 文件：`ICT_MODELS.md`、`FEATURE_ENGINEERING.md`、`LABEL_GENERATION.md` | ✅ |
| 前端：資料集頁（建立、版本清單與重新建置、品質檢查、統計、樣本、匯出） | ✅ |
| 前端：K 線圖的 Setup 圖層（進場區域、進場價、停損、停利；點選查看條件與依據） | ✅ |

**驗收標準**：可以使用歷史資料建立可重現、可檢查的訓練資料集。
**驗收結果**：已達成。以真實的 OKX K 線建立資料集，獨立建置兩次內容雜湊相同；每個版本附有品質檢查、統計與可追溯到 Setup 依據的樣本。
見第 5 節「驗證紀錄」。

**重要的結果**（如實記錄）：在目前的真實資料上，六個內建定義扣除成本後的平均結果**全部是負的**
（見 [`LABEL_GENERATION.md`](training/LABEL_GENERATION.md) 第 8 節）。這個階段交付的是「可以重現、可以檢查的資料集」，
不是有效的策略；定義的參數沒有調整過，也不應該在同一份資料上調到好看為止。

**規格書有列、但這個階段沒有做的項目**（如實列出，不視為完成）：

| 項目 | 現況 | 原因 / 之後的安排 |
|---|---|---|
| SMT Divergence、Power of Three / AMD、Turtle Soup、Opening Range、Daily / Weekly Profile、ICT 2022 Model | **未實作** | 規格書把前六個模型列為第一階段。SMT Divergence 需要跨商品比較，目前每個商品各自獨立執行 |
| 即時的 Setup 偵測 | Phase 4 沒有做；**Phase 7 已實作於模擬交易**（每個偵測到的 Setup 與決策存在 `trading_signals`）。`/analysis/setups` 仍然只讀資料集的內容 | |
| Open Interest、買賣價差、訂單簿相關的特徵 | 未實作 | 資料庫裡沒有這些資料的歷史（Phase 2 的未完成項目） |
| 資金費率特徵只有近期有值 | 資料庫裡的資金費率從 2026-09-22 才開始 | 交易所只提供近期的歷史；之後持續同步就會累積 |
| 跨商品的特徵 | 未實作 | |
| 1m K 線 | **沒有下載**。5m 的 Setup 遇到同一根 K 線先後不明時只能保守判定（實測占成交樣本的 0.5%） | 需要時回補 1m |
| 特徵的標準化、特徵篩選 | 資料集不做（要用訓練集的統計量，在這裡做會造成洩漏） | Phase 5：Logistic Regression 訓練時以訓練集的統計量補值與標準化；特徵篩選仍未實作 |
| Walk-forward 每一筆樣本在各折的去向 | 只記錄每一折的筆數與時間範圍，沒有存每一筆 | **Phase 5 沒有使用 walk-forward**（見 Phase 5 的未完成項目）；之後要用時以同一個函式重新計算 |
| 以模型判斷市場狀態 | 未實作，只有規則式 | 規格書：第一階段使用規則式 |
| 重新取樣（oversampling / undersampling） | 未實作；提供類別權重與樣本權重 | 屬於訓練階段的決定 |
| 標籤裡的資金費率成本、移動停損、分批出場 | 未實作 | Phase 6 的回測 |
| 每個定義各自的最長持有時間 | 所有定義共用一個 `max_holding_bars` | 需要時再加 |
| 配方層級的「額外參考時間框架」 | 沒有。沒有任何定義使用 1D 時，`htf_trend_1D` 特徵是空的 | 需要時再加 |
| 刪除資料集、自動清除 | 沒有 API，也沒有自動清除 | Phase 8 |
| 資料集的自動更新 | 沒有。有新的 K 線之後要手動再建一個版本 | Phase 8 的持續學習 |
| 樣本查詢的游標分頁 | 用 `limit` / `offset` | 資料量變大時再改 |
| 前端的端對端（E2E）自動化測試 | 沒有；瀏覽器操作是手動驗證的 | 之後的階段視需要加入 |

### Phase 5 — ML Training ✅

| 任務 | 狀態 |
|---|---|
| 訓練設定：task、演算法、超參數的範圍與預設值、校準方式、類別權重、樣本權重、亂數種子；由 JSON 還原並嚴格驗證；設定的識別碼與訓練流程的版本 | ✅ |
| 訓練樣本：只用有成交的樣本、只取資料集記錄的特徵清單（清單裡出現標籤欄位的名稱就拒絕）、沿用資料集的時間切分並再檢查一次時間順序、樣本數下限 | ✅ |
| Setup 分類（停利 / 停損 / 逾時的機率）：Logistic Regression Baseline、Random Forest、XGBoost、LightGBM | ✅ |
| Expected R 迴歸（淨 R、MFE、MAE、持有 K 線數）：Random Forest、XGBoost、LightGBM | ✅ |
| 機率校準（sigmoid / isotonic，用驗證集配適）；Brier Score、Log Loss、Calibration Curve、ECE，校準前後並列 | ✅ |
| 每個指標都附基準（分類：訓練集的類別比例，有校準的模型再讓它經過同樣的校準；迴歸：訓練集的平均）；改善的信賴區間（區塊拔靴法，亂數種子固定）；結論與警告由數字產生 | ✅ |
| Setup 排序：排序分數、停利機率、Expected R、風險分數、信心；測試集上取分數最高的 20% 的實際淨 R（`lift` 與 `selected`） | ✅（分類與 Expected R 各自排序，沒有合成單一分數） |
| 模型解釋（SHAP）：整體特徵重要性、依 Setup 定義、虧損的交易、每筆預測；註明不是因果關係 | ✅ |
| 啟用檢查：測試集樣本數、明確比基準好、停利機率有校準、分數的方向沒有被校準反過來、校準誤差在範圍內、評估方法的版本、套件版本、模型檔的檢查碼；啟用時重新檢查，沒有略過的參數；每種 task 最多一個使用中 | ✅ |
| Model Registry：模型版本、資料集版本、特徵版本、訓練參數、訓練 / 驗證 / 測試指標、模型檔、訓練時間；寫入資料庫（`training_jobs`、`model_registry`、`model_artifacts`、`model_evaluations`、`prediction_records`） | ✅ |
| MLflow：每次訓練成功之後記錄參數、指標、標籤、評估報告與模型檔（副本；失敗不影響訓練） | ✅ |
| 背景訓練、進度（階段）、重新執行、時間與樣本數上限、中斷的處理；訓練是確定性的 | ✅ |
| API：`GET /training/options`、`POST /training/jobs`、`POST /training/jobs/{id}/retry`、`GET /training/jobs`、`GET /training/jobs/{id}`、`GET /models`、`GET /models/{id}`、`GET /models/{id}/metrics`、`GET /models/{id}/predictions`、`POST /models/{id}/activate`、`POST /models/{id}/deactivate` | ✅ |
| 稽核紀錄（建立與重新執行訓練、啟用、被拒絕的啟用、停用） | ✅ |
| 資料洩漏測試：標籤欄位進不了模型的輸入、測試集的答案不影響模型與校準器、有時間重疊的切分會被拒絕 | ✅ |
| 文件：`ML_TRAINING.md` | ✅ |
| 前端：模型訓練頁（建立訓練任務、進度、比較模型版本、評估報告、校準曲線、模型解釋、預測、啟用 / 停用） | ✅ |

**驗收標準**：可以透過 API 或前端建立訓練任務、完成訓練、查看模型評估報告。

**驗收結果**：已達成。透過 API 與前端表單各自建立訓練工作、由 worker 完成訓練、在前端查看評估報告
（在真實的容器與瀏覽器實際操作確認）。見第 5 節「驗證紀錄」。

**重要的結果**（如實記錄）：在目前的真實資料上訓練的七個模型，**沒有任何一個通過啟用檢查**：
測試集都不到 200 筆，而且沒有證據顯示它們比基準好（改善的 95% 信賴區間都包含 0）。
五個分類模型校準前在訓練集的 ROC AUC 是 0.71 ～ 0.99，在測試集是 0.50 ～ 0.53。
依模型的分數挑出來的 Setup，實際的平均淨 R 仍然是負的。
詳見 [`ML_TRAINING.md`](training/ML_TRAINING.md) 第 13 節。這個階段交付的是「可以如實評估模型的訓練流程」，不是有效的模型；
超參數沒有調整過，也不應該在同一份測試集上調到好看為止。

**規格書有列、但這個階段沒有做的項目**（如實列出，不視為完成）：

| 項目 | 現況 | 原因 / 之後的安排 |
|---|---|---|
| Deep Learning 模型 | 未實作 | 規格書：第一階段不需要 |
| 超參數搜尋 | 未實作。每個模型使用呼叫端給的超參數（或保守的預設值） | 在只有一份測試集的情況下搜尋，等於用測試集調參數；要先有 walk-forward 評估 |
| Walk-forward / 交叉驗證的重複評估 | 未實作。每個模型只在一組固定的訓練 / 驗證 / 測試切分上評估一次 | 資料集已經記錄 walk-forward 的摘要；訓練端還沒有使用 |
| 特徵篩選 | 未實作。模型使用資料集版本的全部特徵 | 需要時再加（要只用訓練集決定） |
| 把分類與 Expected R 的輸出合成單一排序分數 | 未實作。規格 11.3 的五個輸出分別來自兩種模型；Phase 7 的模擬交易一個策略最多用一個模型的門檻 | 需要時再定義 |
| Expected R 模型的風險分數與信心 | 沒有（預測紀錄裡是空值） | 迴歸模型沒有機率輸出 |
| 即時預測 | Phase 5 沒有做；**Phase 7 已實作於模擬交易**：新的 Setup 由策略設定指定的模型打分數（存在 `trading_signals.score`，連同當時的特徵）。**「使用中的模型」仍然只是標記**，模擬交易不會自動採用它 | 自動採用與切換屬於 Phase 8（模型升級與 Rollback） |
| MLflow 的 Model Registry | 沒有使用。哪個模型是使用中的只看本系統的 `model_registry` | 兩邊各有一份會不一致 |
| MLflow 記錄失敗之後的補記 | 沒有。當下沒有記錄成功的模型，之後不會自動重試 | 需要時再加 |
| 刪除模型或訓練工作、自動清除 | 沒有 API，也沒有自動清除 | Phase 8 |
| 模型漂移偵測、重新訓練 | 已由 Phase 8 完成 | Phase 8 |
| 前端的端對端（E2E）自動化測試 | 沒有；瀏覽器操作是手動驗證的 | 之後的階段視需要加入 |

### Phase 6 — Backtesting ✅

| 任務 | 狀態 |
|---|---|
| 回測設定（spec）：商品、日期範圍、Setup 定義、撮合與成本、部位管理、帳戶、風險限制、決策規則、AI 過濾；由 JSON 還原並嚴格驗證；設定的識別碼與各模組的版本 | ✅ |
| Event-driven 回測引擎：同一時刻的事件依固定順序處理（收盤的 K 線 → 資金費率 → 到期出場 → 風險狀態 → 失效 → 新的 Setup）；新單只能在之後開盤的 K 線成交 | ✅ |
| Long / Short；Market / Limit / Stop Order；Stop Loss、Take Profit、Partial Take Profit、Break Even、Trailing Stop、Order Expiration、持倉期限 | ✅（保本與移動停損是每根撮合 K 線收盤時更新、下一根生效，不是即時移動） |
| Trading Fee（maker / taker）、Slippage、Spread、Funding Fee（依實際結算時間與實際結算的費率） | ✅（資金費率只在資料庫有紀錄的期間計入） |
| Partial Fill | ✅（只有進場單：一根 K 線最多成交那一根成交量的指定比例，其餘取消。出場假設全部成交） |
| Trading Constraints：進場是否真的可以成交、停損 / 停利的穿價與跳空、同一根 K 線同時碰到停損與停利（算停損）、限價單的成交條件、手續費不重複計算、槓桿與保證金、最小下單量與 Tick Size | ✅ |
| 回測一定包含交易成本（手續費或滑價設成 0 會被拒絕）；每一份績效都標明已扣除成本，未扣成本的數字只當對照 | ✅ |
| Position Sizing：Fixed Fractional / Fixed Risk Per Trade；依權益、風險比例、進場價、停損、合約規格（面值、數量精度、最小下單量）計算；預估成本計入風險；成交價偏離時縮小部位 | ✅ |
| 獨立的 Risk Engine：Maximum Daily Loss、Maximum Drawdown、Maximum Open Positions、Maximum Total Exposure、Maximum Leverage、Consecutive Loss Protection、Correlated Position Risk；帳戶層級的限制成立時取消還沒成交的進場單 | ✅（相關部位用假設的分組，不是量測的相關性） |
| Trading Decision Engine：Setup Rule → Market Condition → Risk / Reward → Stop Loss → 模型門檻 → Position Size → Risk Limits；輸出 BUY / SELL / WAIT / REJECT 與每一項檢查的結果；模型只能否決 | ✅ |
| Backtest Metrics：Total Return、Net Profit、Win Rate、Profit Factor、Expectancy、Average R、Maximum Drawdown、Sharpe / Sortino / Calmar、Total Trades、Long / Short Performance、Average Holding Time、Monthly Returns、Consecutive Wins / Losses、Fee / Slippage / Funding Contribution；勝率與平均 R 附信賴區間；算不出來的指標是空值加原因 | ✅ |
| 分組績效（方向、商品、Setup 定義、交易時段、趨勢、波動、月份、出場原因）、權益曲線與回撤 | ✅ |
| Baseline Comparison：純規則基準一定會跑；規則 + AI 過濾（同一回測最多 4 個模型）；挑選的提升（selection lift）與信賴區間；結論只根據樣本外；樣本內的交易明確標示 | ✅（不同市場時期 / 交易時段用分組績效呈現，沒有另外算「模型在某個時段有沒有改善」的信賴區間） |
| 模型的適用條件：規則、Setup、特徵的版本與 Setup 定義、規則設定必須與模型的資料集相同，否則拒絕；進出場方式與標籤不同時提醒 | ✅ |
| 可重現：沒有隨機成分；每個結果有檢查碼，設定有識別碼，市場資料有版本雜湊 | ✅ |
| 資料表 `backtest_jobs`、`backtest_results`、`backtest_trades`、`backtest_equity_curves`、`backtest_metrics`（migration 0006） | ✅ |
| 背景執行、進度（階段）、重新執行、K 線數與時間上限、進行中的回測數量上限、中斷的處理；失敗不留下結果 | ✅ |
| API：`GET /backtests/options`、`POST /backtests`、`POST /backtests/{id}/retry`、`GET /backtests`、`GET /backtests/{id}`、`GET /backtests/{id}/trades`、`GET /backtests/{id}/trades/{sequence}`、`GET /backtests/{id}/equity`、`GET /backtests/{id}/metrics` | ✅ |
| 稽核紀錄（建立與重新執行回測）；Host 標頭的允許清單（後端與前端 proxy，防 DNS rebinding） | ✅ |
| 資料洩漏測試：之後的 K 線、資金費率、失效事件、模型分數都不能改變之前的交易與權益；`end` 之後的資料完全不影響 | ✅ |
| 文件：`BACKTESTING.md`、`RISK_MANAGEMENT.md` | ✅ |
| 前端：回測頁（選擇 Setup 定義、標的、日期範圍、撮合時間框架；設定手續費、滑價、風險比例；執行回測；交易明細、Equity Curve、Drawdown；並排比較策略） | ✅ |

**驗收標準**：可以對指定日期、標的及策略進行可重現回測，輸出逐筆交易及完整績效報告。

**驗收結果**：已達成。透過 API 與前端表單各自建立回測、由 worker 執行完成、在前端查看績效報告、權益曲線與逐筆交易
（在真實的容器與瀏覽器實際操作確認）；同一份設定在真實資料上重跑，檢查碼完全相同。見第 5 節「驗證紀錄」。

**重要的結果**（如實記錄）：在目前的真實資料上（BTC 與 ETH、2026-01-15 ～ 2026-12-25、六個內建定義、預設成本），
**純規則策略扣除成本後是虧損的**：144 筆交易、報酬率 −13.98%（未扣成本 +4.09%）、平均 R −0.138
（95% 區間 −0.444 ～ +0.171），並在 2026-04-24 觸發最大回撤限制。
**沒有任何模型被證明能改善它**：在模型沒看過的期間（2026-10-29 之後），三個模型的挑選的提升的信賴區間都跨過 0。
有一個策略在包含樣本內的回測裡是 +220%，但 179 筆裡有 135 筆是模型訓練時看過的期間，系統對它的結論是「資料不足」。
詳見 [`BACKTESTING.md`](backtesting/BACKTESTING.md) 第 12 節。這個階段交付的是「可以如實量測策略的回測引擎」，不是有效的策略。

**之後補的一次回測**（2026-12-26，Phase 7 之後）：把 +220% 那個策略放到模型訓練資料之前的一年（2025-04-01 ～ 2026-03-25，全部是模型沒看過的期間）：216 筆交易、報酬率 **−14.27%**（純規則 525 筆、−20.16%），
挑選的提升 +0.081 R（95% 區間 −0.166 ～ +0.323），結論是「看不出差別」。+220% 來自模型看過答案。
見第 5 節最後的紀錄與 `BACKTESTING.md` 第 12.4 節。

**規格書有列、但這個階段沒有做，或做了簡化的項目**（如實列出，不視為完成）：

| 項目 | 現況 | 原因 / 之後的安排 |
|---|---|---|
| 強制平倉（爆倉） | 沒有模擬。決策時檢查停損在預估強平距離之前；權益歸零時回測提前結束並提醒 | 需要維持保證金率的階梯資料 |
| 出場的部分成交 | 沒有。出場一律假設全部成交，超過成交量上限時只計數並提醒 | K 線資料沒有委託簿深度 |
| 進場單沒成交的部分 | 直接取消，不會留到下一根 | 簡化；之後視需要加入 |
| 即時移動的停損 | 沒有。保本與移動停損每根撮合 K 線收盤更新一次，下一根生效；報告記錄受影響的次數 | 一根 K 線之內看不出先後 |
| 反向（幣本位）合約 | 不支援，會被拒絕 | 損益不是線性的；目前的標的都是 U 本位 |
| 同一商品多個部位、加碼、對沖 | 不支援：同一商品同時只有一個部位或一張進場單 | 簡化 |
| `WAIT` 的 Setup 之後重新評估 | 沒有（Phase 7 也沒有做：模擬交易與回測是同一個引擎） | 需要時再定義 |
| 逐個 Setup 的決策明細 | 沒有儲存，只有每一種結果的次數 | 資料量；需要時再加 |
| 相關部位的實際相關性 | 沒有量測；用固定的分組（預設全部同一組） | 需要時再加 |
| 參數最佳化、walk-forward 的重複回測、蒙地卡羅 | 未實作 | 在同一段資料上反覆調參數不是證據；要先有更長的資料 |
| 多重比較的校正 | 沒有。一次比較多個模型或門檻時，誤判的機率會提高 | 文件裡明確提醒 |
| 「模型在某個時段 / 時期有沒有改善」的信賴區間 | 沒有；只有各策略自己的分組績效 | 分組之後樣本更少 |
| 刪除回測的 API | 沒有 | Phase 8 |
| `trading_strategies` 資料表 | Phase 6 沒有建立（策略由回測設定裡的 Setup 定義表示）；**Phase 7 已建立** `trading_strategies` 與 `strategy_versions`，目前只有模擬交易使用，回測仍然把設定存在自己的工作裡 | |
| 前端表單開放的設定 | 只有主要的欄位（定義、標的、範圍、撮合時間框架、進場方式、成本、帳戶、主要的風險限制、AI 過濾）；`fill_rule`、`max_holding_bars`、分批 / 保本 / 移動停損、決策規則等要用 API | 表單的複雜度 |
| 前端的端對端（E2E）自動化測試 | 沒有；瀏覽器操作是手動驗證的 | 之後的階段視需要加入 |
| 委託簿深度、限價單排隊、API 延遲 | 沒有模擬 | 沒有這些資料 |

### Phase 7 — Paper Trading ✅

| 任務 | 狀態 |
|---|---|
| Live Market Data：排程每分鐘把進行中的模擬交易用到的 K 線與資金費率補到最新（只用公開的市場資料 API）；已收盤的 K 線不覆寫、未收盤的不當成確認的資料（收盤與否用時間判斷，不相信資料來源的標示）、還沒結算的資金費率不儲存；落後很多時分幾輪補完；資料來源連不上時如實記錄並在下一輪重試 | ✅（每分鐘輪詢已收盤的 K 線，**不是** WebSocket 或逐筆行情） |
| Real-time Analysis 與 Setup Detection：在最新的已收盤 K 線上執行同一份規則引擎與 Setup 引擎（多時間框架、共用時鐘） | ✅（每次處理從帳戶開始的那一刻含暖機重算；沒有另外的即時分析服務，分析頁仍然是手動建立的） |
| AI Prediction：策略設定指定的模型替每個新的 Setup 打分數；分數與當時的特徵逐筆保存，之後沿用不重算；模型只能否決 | ✅（一個策略最多一個模型；不會自動採用「使用中的模型」） |
| Trading Decision 與 Risk Engine：與回測相同的決策引擎（七項檢查）與獨立的風險引擎（單日虧損、最大回撤、持倉數、總曝險、槓桿、連續虧損、相關部位） | ✅ |
| Simulated Orders 與模擬成交：限價 / 市價 / 觸價進場、停損、停利、分批停利、保本、移動停損、持倉期限、掛單過期；手續費、滑價、點差、資金費率 | ✅（**與回測是同一段撮合程式**；成交只在已收盤的撮合 K 線上決定） |
| Position Management、SL / TP 管理、PnL 計算：還持有的部位（市價、未實現損益、目前的停損）、已出場的交易（損益拆分、每一次成交、出場原因）、餘額的每一筆變動 | ✅ |
| 帳戶快照：Account Balance、Equity、Unrealized / Realized / Daily PnL、保證金、Risk Exposure、風險引擎的狀態與不可以開新倉的原因 | ✅ |
| 績效報告：與回測相同的指標與算法，範圍是開始到目前；已扣除成本；小樣本標示 | ✅ |
| 成交模型與回測一致：模擬交易每次處理都以回測的事件迴圈從頭重算（結束時不平倉）；停止之後的帳戶與同一段範圍的回測，交易與權益完全相同（有測試） | ✅ |
| 資料完整到哪一刻（`as_of`）：策略用到的每個時間框架的 K 線、每一次資金費率結算都到齊才往前；在等什麼會寫明 | ✅（資金費率的結算間隔是由最近幾次推算的） |
| 已經記錄的歷史不被改寫：每次處理核對歷史的雜湊，不一致時帳戶變成 `failed`、內容保持原樣 | ✅ |
| 每一筆保留 Strategy Version、Rule / Setup / Feature / Engine Version、Model Version、Entry Conditions、Prediction、Risk Parameters、Execution Assumptions：不可變的策略版本 + 逐筆的訊號（含沒有進場的） | ✅ |
| 交易歷史管理：訊號、進場單、部位、交易明細、權益曲線的查詢與分頁 | ✅（沒有刪除、匯出、手動修改） |
| 停止（部位以最後一根的收盤價平倉、進場單取消）、到期自動停止、權益歸零時停止；重啟與中斷之後不需要復原 | ✅ |
| 暫時的問題（資料來源、模型載入、非預期的錯誤）不讓帳戶停下來，也不留下寫了一半的內容 | ✅ |
| 資料表 `trading_strategies`、`strategy_versions`、`trading_accounts`、`trading_signals`、`trading_orders`、`trading_positions`、`trading_transactions`、`trading_equity_points`（migration 0007）；`mode` 只能是 `paper` | ✅ |
| 背景執行：Celery beat（`scheduler` 服務）每分鐘送出一輪、worker 依序處理每個帳戶；同一個帳戶同時只有一個執行者；一輪的時間上限；同時進行的數量與每個帳戶的期限上限 | ✅（與其他背景工作共用 worker） |
| API：`GET /paper-trading/options`、`POST /paper-trading/start`、`POST /paper-trading/stop`、`GET /paper-trading/sessions`、`GET /paper-trading/sessions/{id}`、`GET /paper-trading/positions`、`GET /paper-trading/trades`、`GET /paper-trading/trades/{sequence}`、`GET /paper-trading/performance`、`GET /paper-trading/signals`、`GET /paper-trading/signals/{setup_id}`、`GET /paper-trading/orders`、`GET /paper-trading/transactions`、`GET /paper-trading/equity` | ✅ |
| 稽核紀錄（開始與停止模擬交易）；開始與停止需要管理金鑰 | ✅ |
| 資料洩漏測試：現在之後的資料不被使用、未收盤的 K 線不被信任、還沒結算的資金費率不被儲存、之後的行情不改變已記錄的歷史、開始之前不會交易 | ✅ |
| Monitoring：每個帳戶的狀態、處理到哪一刻、在等什麼、連續失敗的次數與錯誤訊息可由 API 與頁面查詢；每一輪的結果在 worker 的日誌 | ✅（失敗與停住的主動告警之後由 Phase 8 的監控提供；`model_monitoring` 與漂移偵測尚未實作） |
| 文件：`PAPER_TRADING.md` | ✅ |
| 前端：模擬交易頁（Account Balance、Equity、Open / Closed Positions、Unrealized / Realized / Daily PnL、Risk Exposure、Active Strategy、Active Model；開始與停止；訊號與決策；自動更新） | ✅ |

**驗收標準**：可以在不連接實盤下單功能的情況下，持續執行完整交易流程。

**驗收結果**：已達成。在真實的容器裡用 OKX 的公開市場資料實際執行了一個多小時：排程每分鐘觸發、行情自動補到最新、
每根 5 分鐘 K 線收盤之後帳戶往前推進、偵測到 Setup、模型否決、模擬下單與成交、停止時平倉，訊號與決策逐筆記錄；
開始與停止都從 API 與前端做過。系統沒有任何下單的程式碼。
實際執行的時間與觀察到的內容見第 5 節「驗證紀錄」。

**重要的事實**（如實記錄）：

- 模擬交易交付的是「在最新的行情上持續執行完整流程並如實記錄」的機制，**不是有效的策略**。內建的純規則策略在歷史資料上
  扣除成本後是虧損的，沒有任何模型通過啟用檢查（Phase 5、Phase 6 的結論），模擬交易用的是同一套規則與模型。
- 實機驗證只執行了很短的時間（見驗證紀錄）：它驗證的是機制，**不能說明策略賺不賺錢**。
- 這不是逐筆即時的撮合：成交在已收盤的撮合 K 線（預設 5 分鐘）上決定，加上每分鐘輪詢，紀錄比實際的時間晚。

**規格書有列、但這個階段沒有做，或做了簡化的項目**（如實列出，不視為完成）：

| 項目 | 現況 | 原因 / 之後的安排 |
|---|---|---|
| 逐筆即時的市場資料（WebSocket、Ticker、委託簿） | 沒有。每分鐘輪詢已收盤的 K 線 | 撮合模型是 K 線層級的（與回測一致）；逐筆資料要先有逐筆的撮合模型 |
| 即時（K 線之內）的成交、停損與停利 | 沒有。成交在撮合 K 線收盤之後才決定，一根之內的先後往不利的方向假設 | 與回測使用一致的執行假設（規格要求） |
| 獨立的即時分析服務 / 即時更新的分析頁 | 沒有。分析在模擬交易每次處理時重算，結果只以訊號的形式保存；分析頁與 K 線圖不會自動更新 | 需要時再加 |
| 自動採用「使用中的模型」、模型切換 | 沒有。模型由策略設定明確指定；沒有通過啟用檢查的模型可以用（會標示） | 目前沒有任何模型通過啟用檢查；自動採用與切換屬於 Phase 8 |
| 同一個策略同時用多個模型、純規則的對照 | 一個模擬交易最多一個模型，沒有內建的純規則對照 | 要對照請另外開一個純規則的模擬交易，或用回測 |
| 接續上一次的狀態（不從頭重算） | 沒有。每次處理都從帳戶開始的那一刻重算 | 重算保證與回測一致、不怕中斷；所以帳戶有期限（最多 90 天）與數量上限 |
| 專用的 worker / 佇列 | 沒有。與資料同步、訓練、回測共用 worker | 長時間的工作會讓模擬交易的處理延後（結果不變）；需要時再拆 |
| `failed` 帳戶的修復與繼續 | 沒有。部位停在最後一次處理的樣子；要繼續請開新的模擬交易 | 歷史不一致時不應該自動選一邊 |
| 手動下單、手動平倉、修改停損、暫停 | 沒有 | 模擬交易執行的是策略，不是手動交易 |
| 主動通知與告警 | 帳戶失敗、長時間沒有前進、行情中斷：已由 Phase 8 的監控提供（可選擇送到 Slack / Discord）；進場與出場沒有通知 | — |
| 資金費率的下一次結算時間 | 由最近幾次結算的間隔推算，不是向交易所查詢 | 資料來源的介面目前不提供；間隔臨時改變時帳戶會偵測到不一致並停下來 |
| 強制平倉、出場的部分成交、同一商品多個部位等 | 沒有（回測引擎的所有簡化都適用） | 見 Phase 6 的清單 |
| 刪除帳戶、匯出交易紀錄的 API | 沒有 | Phase 8 |
| 前端表單開放的設定 | 與回測表單相同的主要欄位；其餘的設定要用 API | 表單的複雜度 |
| 前端的端對端（E2E）自動化測試 | 沒有；瀏覽器操作是手動驗證的 | 之後的階段視需要加入 |
| 長時間（數天以上）的實機執行 | 沒有驗證過。自動化測試用假的資料來源模擬了多天的行情；實機只執行了很短的時間 | 需要時間累積 |

### Phase 8 — Continuous Learning & Monitoring ✅

- 監控與警示（模擬交易、行情、策略表現）：**已完成**
- 型態效果衰退的監控：**已完成**
- 特徵 / 預測漂移偵測：**已完成**（[`MODEL_DRIFT.md`](concepts/MODEL_DRIFT.md)）
- 重新訓練、模型比較、升級門檻、Rollback：**已完成**（[`MODEL_LIFECYCLE.md`](concepts/MODEL_LIFECYCLE.md)）
- 排程只負責提醒，不會自動重新訓練：這是刻意的
- 沒有做：Grafana 儀表板、舊紀錄的自動清除

**驗收標準**：可持續收集新的交易結果、產生新的資料集，並透過驗證流程評估新模型。

---

### V2 — LLM 推理、多 Agent 與自主研究 🟡

V2 是在上面已完成的階段上**增量**加入，不重做 Phase 1 ～ 7。差異分析見 [`V2_GAP_ANALYSIS.md`](V2_GAP_ANALYSIS.md)、
設計與驗收條件見 [`V2_MIGRATION_PLAN.md`](V2_MIGRATION_PLAN.md)，**每個階段的實際狀態只記在**
[`IMPLEMENTATION_STATUS.md`](IMPLEMENTATION_STATUS.md)。Phase 8 併入 V2 的第 16 階段（Continuous Learning）。

順序：架構相容性 → LLM Provider → RAG → Tool Gateway → 多 Agent → 推理引擎 → Hybrid 決策（回測）→
LLM_HYBRID 模擬交易 → Trading Memory → Reflection → LLM 評估 → SFT 資料 → LoRA / QLoRA → DPO → RL →
Research Lab → Continuous Learning。

---

## 4. 需要使用者提供或決定的事項

| 項目 | 是否必要 | 說明 |
|---|---|---|
| `POSTGRES_PASSWORD`、`ADMIN_API_KEY`、`GRAFANA_ADMIN_PASSWORD` | 必要 | 寫在 `.env`（不提交）。`.env.example` 有產生方式 |
| OKX API Key | **不需要** | 本系統只使用公開市場資料 API，不需要也不應該設定交易權限的金鑰 |
| 歷史資料範圍 | 建議決定 | 目前已下載：5m / 15m / 1H / 4H / 1D 都自 2020-01-01（BTC、ETH 永續；2026-12-27 回補到 2020 年，資金費率仍然只有 2026-09-22 之後）。沒有缺漏；交易所原始資料在 2020～2023 年有 109 根 15m（0.02%）與三根 5m 合併的價格略有出入，差距最多 0.69%，照原樣保留。可自行指定回補區間；資料量會直接影響模型可靠度 |
| TimescaleDB | 選用 | 資料量很大（多年 1m K 線）時再考慮 |

---

## 5. 驗證紀錄

### Phase 1（2026-12-25）

後端：

```
$ cd backend && uv run pytest --cov=app
51 passed — 覆蓋率 94%
$ uv run ruff check app scripts tests alembic     → All checks passed!
$ uv run bandit -r app scripts -c pyproject.toml  → 無發現
```

Docker Compose 實際啟動：

```
$ docker compose up -d
postgres   Up (healthy)
redis      Up (healthy)
migrate    Exited (0)      ← alembic upgrade head + 初始參考資料
backend    Up (healthy)
worker     Up              ← celery@… ready

$ curl http://127.0.0.1:8000/api/v1/health
status=ok  database=ok (PostgreSQL 16.16)  migrations=ok (revision 0001 head)  redis=ok  worker=ok
```

啟動過程中實際發現並修正的問題：

1. SQLAlchemy 2.1 的 async 模組需要明確宣告 `sqlalchemy[asyncio]`（否則缺少 greenlet）。
2. 正式映像檔（不含開發依賴）缺少 kombu Redis transport 需要的 `packaging`，導致 worker 啟動失敗 → 列為明確依賴。
3. Docker Compose 會對未啟用 profile 的服務做變數插值 → `GRAFANA_ADMIN_PASSWORD` 列為必填，而不是退回預設密碼。

前端（2026-12-26）：

```
$ cd frontend && pnpm lint          → 無錯誤
$ pnpm typecheck                    → 通過
$ pnpm test                         → 30 個檔案、260 個測試通過
$ pnpm build                        → `/` 靜態、`/api/v1/[...path]` 動態

$ docker compose up -d              → frontend Up（127.0.0.1:3000，容器使用者 node）
GET  /                              → 200；HTML 內搜尋不到管理金鑰
GET  /api/v1/health（經 proxy）      → status=ok
POST /api/v1/market/sync（跨站）     → 403 CROSS_SITE_REQUEST_BLOCKED
POST /api/v1/market/sync（同源）     → 202（管理金鑰由 proxy 在伺服器端附加）
POST 後端 :8000（不帶金鑰）           → 401
```

另以瀏覽器實際開啟總覽頁：四個元件狀態、設定、模組路線圖都來自後端的真實回應，console 無錯誤。

前端的已知限制（詳見 `docs/operations/DEPLOYMENT.md` 第 8 節）：沒有使用者登入；
連得到前端連接埠的人都能透過 proxy 送出帶管理金鑰的寫入請求，因此連接埠只綁定 `127.0.0.1`。

### Phase 2（2026-12-25 ～ 2026-12-26）

#### 自動化測試

```
$ cd backend && uv run pytest --cov=app
429 passed — 覆蓋率 96%（2026-12-26；其中 104 個是進行中的 Phase 3 規則引擎單元測試，其餘 325 個屬於 Phase 1–2）
$ uv run ruff check app scripts tests             → All checks passed!
$ uv run bandit -r app scripts -c pyproject.toml  → 無發現
```

`app/workers/` 已納入覆蓋率計算（Celery task 以直接呼叫的方式測試，不需要 broker）。

測試涵蓋的行為（都使用假的資料來源或 mock transport，不需要網路）：

- 回補：完整下載、重跑不重複、中斷後從游標繼續、早於上市日時自然停止。
- 增量同步：從最後一根已收盤 K 線接續、把先前未收盤的 K 線更新成最終值、失敗後不留空洞、
  資料來源每次少給時不留空洞、重新確認更早之前沒被確認到的 K 線。
- 重複執行防護：工作已在執行時不會被執行第二次；執行結束（成功或失敗）後鎖會釋放。
- 未收盤：正在形成的 K 線存成未收盤；來源誤標為已收盤但收盤時間未到者仍存成未收盤。
- 不可變：已收盤的 K 線不被後續同步或匯入覆寫。
- 驗證：不合理的 OHLC、非有限數值、負值（成交量、張數、quote 成交量、成交筆數）、超出可儲存範圍、
  時間未對齊都會被拒絕並列入報告。
- 缺漏偵測：區間頭尾與中間的缺漏、區間邊界未對齊的情況。
- OKX adapter：分頁參數、回應解析、`code != "0"` 的錯誤、HTTP 429 / 5xx 的重試、rate limit。
- API：權限（401 / 503）、參數驗證（422）、找不到（404）、派送失敗（503，第一次失敗後不再嘗試）、
  清單去重與上限、稽核紀錄、錯誤訊息不外洩內部細節。
- 檔案：CSV / Parquet / TradingView 格式、epoch 單位判斷、時區與日光節約時間、無法解析的資料列、往返一致。
- 匯入的防護：時間框架不符（兩個方向）、未來的 K 線、任何一列被拒絕時整檔不匯入、
  沒有 `is_closed` 欄位時最後一根存成未收盤、`--as-of`、反向合約的張數換算。
- 資料庫連線固定使用 UTC（即使資料庫的預設時區不是 UTC）。
- 示範資料集：SHA-256 未變、可完整匯入、區間內沒有缺漏。

#### 以真實的 OKX 資料實際執行（Docker Compose）

```
migrate：0001 → 0002
POST /api/v1/market/sync（不帶金鑰）→ 401
POST /api/v1/market/sync（backfill）→ 建立 14 個工作，全部 succeeded（attempts=1、rejected=0）
```

| 標的 | 時間框架 | 區間起點 | K 線數 |
|---|---|---|---|
| BTC-USDT-SWAP / ETH-USDT-SWAP（各） | 1D | 2024-01-01 | 1,090 |
| 同上 | 4H | 2024-01-01 | 6,538 |
| 同上 | 1H | 2024-01-01 | 26,152 |
| 同上 | 15m | 2026-01-01 | 34,432 |
| 同上 | 5m | 2026-01-01 | 103,295 |

- 合計 343,014 根 K 線；10 個 K 線回補工作從送出到全部完成 2 分 26 秒。
- 另外同步了合約規格（BTC：面值 0.01 BTC、tick 0.1；ETH：面值 0.1 ETH、tick 0.01）與各 282 筆資金費率（OKX 只保留約 3 個月）。
- 品質報告：10 份全部 `pass`（缺漏 0、重複 0、不合理 0；每個序列各有 1 根尚未收盤的 K 線）。

後續檢查：

| 檢查 | 結果 |
|---|---|
| 重新執行增量同步（10 個工作） | 總筆數不變（343,014）；每個工作 `inserted=0, updated=1`（只更新尚未收盤的那一根） |
| 主鍵重複的群組數 | 0 |
| 跨時間框架一致性：把 15m 聚合成 1H，與交易所提供的 1H 比對 | BTC、ETH 各 8,607 個小時，OHLC 與成交量**全部相同** |
| 對已有資料的資料庫匯入示範 CSV（720 列） | `inserted=0, updated=0, rejected=0`，品質 `pass` |
| `GET /market/candles`（指定區間） | 回傳正確的 K 線與 `meta` |
| `POST /market/sync` 帶 `mode=import` | 422 |

程式碼審查修正之後，重建映像再驗證一次（2026-12-26）：

| 檢查 | 結果 |
|---|---|
| `GET /api/v1/health` | database / migrations / redis / worker 全部 `ok` |
| `POST /market/sync`（incremental；請求中刻意放入重複的標的與時間框架） | 建立 10 個工作（重複項目已去除），全部 `succeeded`、`rejected=0` |
| 上述工作的品質報告 | 10 份全部 `pass`，沒有 `stale_unclosed` |
| `POST /market/sync`（incremental 帶 `start`） | 422 |
| 資料庫：收盤時間已過卻仍未收盤的 K 線數 / 主鍵重複的群組數 | 0 / 0（共 343,048 根，其中 10 根正在形成中） |
| 佇列連不上時的派送（把 broker 指到關閉的連接埠實測） | 單次約 6 秒回報失敗（修正前約 19 秒，且會逐一嘗試每個工作） |

#### 前端：資料收集頁與 K 線圖（2026-12-26）

```
$ cd frontend && pnpm lint          → 無錯誤
$ pnpm typecheck                    → 通過
$ pnpm test                         → 65 個檔案、653 個測試通過
$ pnpm test:coverage                → 敘述 97.76%、分支 97.58%、函式 98.37%、行 97.67%
$ pnpm build                        → `/`、`/market`、`/market/chart` 靜態；`/api/v1/[...path]` 動態

$ docker compose up -d --build frontend
GET /、/market、/market/chart                       → 200
GET /api/v1/market/coverage、/market/candles（經 proxy）→ 200，內容與後端一致
```

以瀏覽器（獨立的測試 profile）實際開啟重建後的容器：

| 檢查 | 結果 |
|---|---|
| `/market`：覆蓋範圍、同步表單、同步工作、品質報告、標的、能力 | 都顯示後端的真實資料（2 個標的、10 組時間框架、343,048 根） |
| `/market/chart`：BTC-USDT-SWAP 1H | 畫出 1,000 根 K 線與成交量；圖例的 O/H/L/C 與成交量和 API 回應逐欄相同 |
| 往左拖曳 | 再載入 1,000 根（請求帶 `end=<目前最舊那根的開盤時間>`） |
| 顯示未收盤的 K 線 | 以不同顏色標示，並有說明文字；預設不顯示 |
| 送出增量同步（帶金鑰的伺服器） | 202，清單中的工作由執行中變成完成 |
| 送出增量同步（伺服器沒有設定金鑰） | 401，表單顯示錯誤訊息，沒有建立工作 |
| 回補表單空白送出 | 四個欄位同時顯示錯誤，沒有送出請求 |
| 後端連不上 | 每個區塊顯示錯誤與重試，沒有任何數字或圖 |
| 寬度 390 | 沒有整頁橫向捲動，表格在卡片內捲動 |
| console | 沒有錯誤或警告 |

**只有自動化測試涵蓋、沒有在瀏覽器實際操作到的情況**（如實列出）：

- 回補請求（會下載大量資料，沒有從畫面送出過）。
- 後端回 422（增量帶 `start`、`start` 晚於現在）與 503（派送失敗）時的畫面。
- warn / fail 的品質報告明細、失敗工作的錯誤訊息、「尚未同步」的標的——線上資料全部是 pass / succeeded。
- BTC 1H 以外的標的與時間框架、捲到最早一根資料時的狀態。
- 圖表的實際繪製沒有自動化測試（元件測試使用假的圖表實例）。
- 其他瀏覽器、鍵盤操作、螢幕閱讀器、淺色主題。

**前端目前的限制**：

- 圖表不會自動更新，需要按「重新整理」；未收盤 K 線的數值是最近一次同步時的值，不是即時報價。
- 標的與時間框架的選擇沒有寫進網址，重新整理後回到預設。
- 品質報告明細最多顯示後端儲存的 200 個缺漏、50 個問題，畫面沒有標示是否被截斷。
- 持續往左捲動時，載入的 K 線全部留在記憶體中，沒有上限。
- 圖表左下角的 TradingView 標誌是 lightweight-charts 授權要求的標示；它是對外連結，不點擊就不會送出任何資料。

#### 實作過程中確認的 OKX API 行為（2026-12-25 實測，已寫進 adapter 與測試）

- `history-candles` 單次最多 300 根，由新到舊排序；回應包含尚未收盤的最新一根（`confirm=0`）。
- 只給 `before` 會回傳「最新的資料」而不是「緊接在後的資料」，所以回補必須用 `after` 往更早翻頁。
- `bar=1D` 是 UTC+8 對齊（UTC 16:00 開盤）；要 UTC 00:00 對齊必須用 `1Dutc`。
- 錯誤是 HTTP 200 加上 `code != "0"`（例如 51001：標的不存在）。
- SWAP 的 `baseCcy` / `quoteCcy` 是空字串，要從 `uly` 推導。
- 資金費率歷史只有約 3 個月。

#### 過程中發現並修正的問題

1. **設定物件的 `repr` 會印出資料庫密碼**（`database_url` 是 pydantic 的 computed field）。測試失敗時 pytest 會印出 fixture 的 `repr`，密碼因此出現在輸出中。
   修正：`database_url` 改為一般屬性；`DATABASE_URL`、`REDIS_URL`、Celery 的連線字串改為 `SecretStr`；新增測試確保 `repr` / `model_dump` 不含任何憑證。已輪替開發環境的資料庫密碼。
2. 增量同步原本由新到舊翻頁，失敗後重跑可能留下沒被發現的空洞 → 改為由舊到新。
3. 同步工作的 `finished_at` 記錄的是開始時刻 → 改為實際結束的時刻。
4. `find_gaps` 在區間結尾未對齊時少算最後一根 → 修正並加上測試。
5. 覆蓋率工具預設不追蹤 greenlet 切換之後的程式碼，async 服務層的覆蓋率被低估 → 設定 `concurrency = ["greenlet", "thread"]`。
6. 同步 API 的 `mode` 原本可以傳入 `snapshot`，會建立一個執行時才失敗的工作 → 只接受 `backfill` / `incremental`。

#### 獨立程式碼審查（2026-12-26）

Phase 2 的後端由另一個審查者（不參與實作、只讀程式碼並在測試資料庫的交易內做實驗）審查，
結果沒有 CRITICAL，有 2 項 HIGH、7 項 MEDIUM、7 項 LOW。每一項都對照程式碼確認屬實後修正，並補上測試：

| 等級 | 問題 | 修正 |
|---|---|---|
| HIGH | 匯入沒有 `is_closed` 欄位的檔案時，匯出當下還在形成的最後一根 K 線會被存成已收盤，之後無法修正 | 新增 `--as-of`（檔案的資料截止時間）；沒有提供時最後一根存成未收盤，之後的同步會確認它 |
| HIGH | 用錯時間框架或時間格式匯入時，只要有一列有效就會寫入並回報成功，留下永久的錯誤 K 線 | 間隔與時間框架不符、出現未來的 K 線時整檔拒絕；預設任何一列被拒絕就不匯入（`--allow-rejected` 才略過）；epoch 限制在 2000–2100 年 |
| MEDIUM | 增量同步假設資料來源每次都給滿一整段，來源少給時會留下之後不再被發現的空洞 | 每一段都確認最舊的一根接得上起點，接不上就繼續往回要 |
| MEDIUM | 比「最後一根已收盤 K 線」更早的未收盤 K 線永遠不會被重新確認，品質報告仍是 `pass` | 增量起點取兩者較早者；收盤時間已過仍未確認的 K 線讓報告變成 `warn`（`stale_unclosed`） |
| MEDIUM | 品質報告把整個區間的 K 線載入記憶體（一分鐘線數年會耗盡記憶體） | 改為串流讀取，只取需要的兩個欄位 |
| MEDIUM | Redis 連不上時，每個工作的派送各等約 19 秒，而且逐一嘗試 | 派送不等待 result backend、不重試；第一次失敗後其餘工作直接標記為 `failed` |
| MEDIUM | 同步失敗的原始例外文字（可能含 SQL 與參數）可以透過不需要金鑰的 GET 讀到 | 只保留市場資料模組自己定義的例外訊息，其他只存類別名稱 |
| MEDIUM | `timeframes`、`data_types` 沒有上限也不去重複，一個請求可以建立上千個相同的工作 | 三個清單都去重複並設上限 |
| MEDIUM | 合約張數換算沒有檢查面值的幣別，反向合約會把名目金額存進 base asset 欄位 | 面值不是以 base asset 計價時拒絕換算 |
| LOW | 回補中斷後恢復，品質報告遺失恢復前被拒絕的筆數 | 以工作紀錄累計的 `rows_rejected` 為準 |
| LOW | `count_between` 在邊界帶小數秒時差一 | 改用 datetime 運算 |
| LOW | 增量模式的 `start` 被靜默忽略；未來的 `start` 被接受 | 兩者都回 422 |
| LOW | 合約張數、quote 成交量、成交筆數不在驗證範圍 | 納入有限值與非負的檢查，並擋下超出可儲存範圍的數值 |
| LOW | OKX 回應是合法 JSON 但不是物件時拋出未包裝的例外 | 轉成 `ProviderRequestError` |
| LOW | 連線沒有固定時區 | 每條連線固定使用 UTC |
| LOW | `/market/coverage` 每次都彙總整張表 | 伺服器端快取 15 秒 |

審查者另外提出 4 個無法離線確認的疑點，處理如下：

| 疑點 | 處理 |
|---|---|
| OKX 現貨 K 線的成交量欄位對應可能是錯的 | **屬實**。2026-12-26 實際呼叫確認：現貨的 `vol` 是 base asset 數量、`volCcy` 是 quote 金額（合約則是張數與 base asset 數量）。adapter 已依標的類型分別對應，並以實際回應做成測試。已下載的資料都是合約，不受影響 |
| 長時間的工作可能被佇列重新投遞並同時執行兩份 | 加上以工作 ID 為鍵的 advisory lock，並把佇列的 visibility timeout 由 1 小時拉長到 12 小時 |
| OKX `history-candles` 單次是否真的給到 300 根 | 2026-12-25 已實測確認；增量翻頁現在也不再依賴這個假設 |
| Redis 是「逾時」而不是「拒絕連線」時可能等更久 | 連線逾時設為 3 秒，且第一次失敗後不再嘗試；「逾時」的情況沒有實測 |

### Phase 3（2026-12-26）

#### 自動化測試

```
$ cd backend && uv run pytest --cov=app
877 passed — 覆蓋率 98%
  （unit 562、integration 282；標記為 leakage 的有 50 個，其中一部分同時是整合測試）
$ uv run ruff check app tests   → All checks passed!
$ uv run bandit -r app          → 無發現
```

測試涵蓋的行為：

- **規則的判定**（合成 K 線、結果可以事先推算）：Swing 與標籤、BOS / CHoCH / MSS 各自的條件與可調整的確認方式、
  Displacement、FVG 與 Inverse FVG、Order Block 與 Breaker、價格區域的回測 / 填補 / 失效 / 過期、
  流動性價位與 Raid / Sweep 的各種條件、Equal Highs / Lows、前一日 / 週 / 月與時段的高低點、
  Dealing Range / Premium / Discount / OTE、交易時段（含時區與日光節約時間切換）、多時間框架合併與摘要。
- **資料洩漏防護**（`tests/leakage/`）：結果的確認時間不晚於產生它的 K 線；改變未來的 K 線不改變過去的結果；
  只送入前 N 根與送入全部在第 N 根的結果相同；由時間欄位重建的歷史狀態等於當時的狀態。
  涵蓋的設定與資料範圍見 [`SMC_RULES.md`](concepts/SMC_RULES.md) 第 12 節。
- **經過資料庫與 API**：儲存的內容等於引擎的輸出；`as_of` 查詢等於「只給到那個時刻為止的 K 線」的結果；
  視窗不可以從 `as_of` 之後開始；結果被筆數上限截斷時 `meta.truncated` 為 `true`。
- **設定**：不認得的參數、型別不符、非有限數值、超出上限、帶時區的時段時間、過大的內容都被拒絕；
  錯誤訊息不會原樣重複過長的輸入。
- **執行流程**：全部結果在單一交易內寫入、失敗不留下結果；批次寫入（每張表每批一個 INSERT）；
  同一個分析不會同時被執行兩次；時間上限；設定的識別碼與 K 線收盤時間的核對；
  worker 中斷後把停在執行中的分析標成失敗，仍在執行的不受影響；重新執行。
- **API**：權限（401）、參數驗證（422）、找不到（404）、尚未完成（409）、已完成不可重新執行（409）、
  派送失敗（503，回報哪些已送出）、派送失敗不蓋掉 worker 已寫入的狀態、稽核紀錄、名稱含控制字元時拒絕。
- **資料庫錯誤訊息**不含隨 SQL 送出的資料。

#### 以真實的 OKX 資料實際執行（Docker Compose，2026-12-26）

預設設定（識別碼 `bfbaba9f9b826d9e`）、規則版本 1.0.0，全部 `succeeded`、`missing_bars` 為 0。
資料範圍：5m / 15m 自 2026-01-01，1H / 4H / 1D 自 2024-01-01，到 2026-12-25。

| 時間框架 | K 線根數 | BTC-USDT-SWAP 結果筆數 | ETH-USDT-SWAP 結果筆數 | 執行時間（BTC / ETH） |
|---|---|---|---|---|
| 5m | 103,305 | 254,306 | 252,738 | 12.4 秒 / 12.6 秒 |
| 15m | 34,435 | 90,731 | 90,983 | 4.1 秒 / 4.2 秒 |
| 1H | 26,152 | 85,126 | 85,515 | 3.5 秒 / 3.7 秒 |
| 4H | 6,538 | 27,153 | 27,048 | 1.0 秒 / 1.0 秒 |
| 1D | 1,089 | 9,808 | 9,760 | 0.3 秒 / 0.3 秒 |

執行時間是 worker 內從開始到寫完結果的時間（Apple M4 Pro 上的 Docker，十個分析同時送出、worker 併發數 2）。
**沒有執行過 1m 的分析**（資料庫裡沒有 1m 資料）。

透過實際的 API 確認過的行為：

```
GET  /analysis/fvg?…&limit=5                              → 200，meta.truncated = true
GET  /analysis/order-blocks?…&timeframe=1D&limit=5000     → 200，meta.truncated = false
GET  /analysis/liquidity?…&start=12-20&as_of=12-01        → 422（start 不可晚於 as_of）
GET  /analysis/fvg?symbol=BTC%00USDT…                     → 422
POST /analysis/runs/{id}/retry（不帶金鑰）                → 401
POST /analysis/runs/{已完成的分析}/retry                  → 409 RUN_ALREADY_SUCCEEDED
POST /analysis/runs/{不存在的 id}/retry                   → 404
POST /analysis/run（多了 timeframe 欄位）                 → 422
POST /analysis/run（min_body_atr = "Infinity"）           → 422
POST /analysis/run（internal_left = "3"）                 → 422
POST /analysis/run（history_size = 10^30）                → 422
```

**中斷與復原**（實際操作）：送出 ETH 5m 的分析 → 4 秒後強制結束 worker（`docker compose kill worker`）
→ 分析停在 `running`、資料庫裡沒有它的任何結果 → 重新啟動 worker，啟動時把它標成 `failed`（訊息說明是執行中斷）
→ `POST …/retry` → `succeeded`、`attempts` = 2，結果 252,738 筆、輸入檢查碼與先前那次相同。

#### 前端：分析頁與 K 線圖疊加（2026-12-26）

```
$ cd frontend && pnpm lint          → 通過
$ pnpm typecheck                    → 通過
$ pnpm test:coverage                → 98 個測試檔、1,123 個測試通過
                                      Statements 98.37%、Branches 97.26%、Functions 98.72%、Lines 98.34%
$ docker compose up -d --build frontend（映像檔內執行 next build）→ 成功
```

在瀏覽器（獨立的測試 profile）對真實資料實際操作並確認：

| 操作 | 結果 |
|---|---|
| 開啟「SMC / ICT 分析」頁 | 多時間框架快照顯示 BTC-USDT-SWAP 五個時間框架各自的 `as_of`、偏向、結構、Premium / Discount、Sweep、MSS、FVG；分析紀錄列出 16 次分析與各類結果的筆數 |
| 分析紀錄裡被中斷而失敗的分析 → 按「重新執行」 | 狀態由失敗變為執行中，約 20 秒後變為完成（`attempts` = 2、252,738 筆結果）；`audit_logs` 多一筆 `analysis.run.retry` |
| 開啟「K 線圖」頁（BTC-USDT-SWAP 1H） | K 線上疊加 BOS / CHoCH / MSS 標記、FVG 與 Order Block 色塊；資訊列顯示規則版本、設定識別碼、`analysed_until` 與分析的 id |
| 逐一打開 Swing、流動性、Premium / Discount、交易時段、Kill Zone / Macro | 各圖層出現對應的標記（HH / HL / LH / LL、PDH / PDL 與時段高低點的水平線、Dealing Range 與 OTE、時段方框） |
| 點選一根有標記的 K 線 | 明細列出該位置的 MSS、BOS、FVG、Inverse FVG、Order Block：發生時間、確認時間、價格或區間、判斷依據（層級、突破前的趨勢、是否有 Displacement、是否在 Sweep 之後…）、狀態、規則版本與設定識別碼 |
| 點選 asia 時段的方框 | 明細的開始 / 結束時間與高低點（47,277.7 / 46,890.0）與 API 回傳的內容相同 |
| 勾選「隱藏已回測的區域」 | 只剩仍未被回測的區域，圖面明顯變乾淨 |
| 切換到 15m | 重新載入 K 線與該時間框架的分析結果 |
| 切換到 1m（資料庫裡沒有 1m 資料） | 顯示「還沒有 K 線資料」，圖上沒有任何標記 |
| 瀏覽器主控台 | 沒有錯誤訊息 |

另外，前端實作時以真實資料逐一核對過：五個時間框架的時段方框所涵蓋的 K 線，最高與最低價都等於後端回報的 `high` / `low`
（這一項是實作過程中的檢查，檢查用的腳本沒有保留在 repo 裡）。

**只有自動化測試涵蓋、沒有在瀏覽器實際操作到的情況**（如實列出）：

- 「有 K 線、但還沒有完成的分析」時的空狀態（目前十個標的 × 時間框架都已經分析過）。
- 結果被筆數上限截斷時的提示（預設載入的 1,000 根 K 線範圍內沒有超過 5,000 筆的類別）。
- 在前端的表單建立新的分析（這次的分析都是用 API 建立的；表單送出的請求格式有元件測試）。
- 進階設定（JSON）輸入錯誤時的訊息、後端回報錯誤時的顯示。
- 往左捲動載入更早的 K 線之後，疊加結果跟著更新。

**前端目前的限制**：

- 全部圖層打開時標記很多、文字會互相重疊；預設只開 BOS / CHoCH / MSS、FVG、Order Block。
- 寬度太窄的時段方框不顯示名稱（例如 1H 圖上一小時的 Macro），要點選才看得到。
- 圖層的開關狀態不會保存，重新整理後回到預設。
- 沒有 `as_of` 的操作介面：圖表顯示的是分析結束時的狀態；要看過去某個時刻的狀態只能用 API。
- 前端沒有使用者登入（見 `frontend/README.md`）；服務只綁定在 127.0.0.1。

#### 過程中發現並修正的問題

1. 判定「K 線落在哪個時間視窗」原本以開盤時間為準，跨視窗邊界的 K 線會被算進前一個視窗 → 改為必須完整落在視窗內。
2. Equal Highs / Lows 原本會把同一個高點在內部與外部兩個層級的登記互相配對 → 只比對同一層級。
3. 文件與程式不一致之處（快照範例的數值、Breaker 的欄位、流動性價位的時間語意、洩漏測試的涵蓋範圍）→ 逐項對照程式碼修正文件。

#### 獨立程式碼審查（2026-12-26）

Phase 3 的後端由另一個審查者（不參與實作；讀程式碼並在測試資料庫內做實驗）審查，
結果沒有 CRITICAL，有 1 項 HIGH、8 項 MEDIUM、10 項 LOW。每一項都對照程式碼確認後處理，修正的都先補上會失敗的測試：

| 等級 | 問題 | 處理 |
|---|---|---|
| HIGH | 查詢視窗的 `start` 可以晚於 `as_of`；這時價格區域與流動性價位會回傳 `as_of` 之後才確認的項目（資料洩漏） | `start` 晚於 `as_of` 一律拒絕（422），並加上洩漏測試 |
| MEDIUM | 設定裡的 NaN / 無限大通過驗證，執行時才以 500 失敗 | 所有數值必須是有限的 |
| MEDIUM | 設定的型別被寬鬆轉換（字串當數字、布林當整數）、接受帶時區的時段時間與極大的整數 | 改為嚴格驗證、加上數值上限、時段時間不可帶時區 |
| MEDIUM | 價格區域與流動性價位的寫入退化成接近逐列（選填欄位的空值位置不同時會被拆批） | 空值照樣寫成 NULL，每張表每批一個 INSERT |
| MEDIUM | 引擎的處理時間隨 K 線數量平方成長（尋找 Equal 對象時掃過歷來所有價位）；分析沒有時間上限 | 改為依價格排序的索引，只查相近且尚未被取走的價位；加上時間上限。合成 30 萬根：132 秒 → 21.9 秒；真實 BTC 5m：36.4 秒 → 12.4 秒 |
| MEDIUM | worker 被強制結束後，分析永遠停在 `running`；沒有重新執行的方法 | worker 啟動時把這類分析標成失敗；新增 `POST /analysis/runs/{id}/retry` |
| MEDIUM | 佇列回報失敗但訊息其實已送達時，API 會把 worker 已經在處理的分析蓋成失敗 | 只在資料庫裡仍是 `pending` 時才標成失敗；錯誤回報哪些已送出 |
| MEDIUM | 結果超過筆數上限時被靜默截斷 | 回應加上 `meta.truncated`。沒有做分頁游標，要取得更舊的結果需要分段查詢 |
| MEDIUM | 寫入失敗時，日誌會印出整批 SQL 參數 | 資料庫錯誤一律不附參數值（語句本身仍會記錄） |
| LOW | `start` / `end` 接受極端的年份，運算時溢位成 500 | 限制在 2000–2100 年 |
| LOW | 名稱可以含 NUL 等控制字元，到資料庫才失敗成 500 | `symbol` / `exchange` 限制字元與長度（Analysis 與 Market 的 API 都適用） |
| LOW | 設定的內容沒有大小限制；錯誤訊息會原樣重複過長的輸入 | 限制清單、字串與參數的數量；訊息只引用開頭的一小段 |
| LOW | 建立分析的請求會默默忽略不認得的欄位 | 不認得的欄位一律 422 |
| LOW | `-0.0` 與 `0.0` 產生不同的識別碼 | 計算識別碼前先正規化 |
| LOW | worker 執行前沒有核對儲存的設定是否仍符合識別碼；沒有檢查 K 線的收盤時間 | 兩者都在執行時核對，不符就失敗 |
| LOW | 期間結尾缺資料時，`as_of` 查詢會比即時執行早一點看到該期間的高低點 | **沒有修改行為**，列為已知限制（SMC_RULES.md 第 13 節）：內容不含未來資料，差別只在引擎何時得知 |
| LOW | 「最新完成的分析」是依完成時間決定，不是依資料範圍 | **沒有修改行為**，在 API 文件說明；需要固定時請帶 `run_id` |
| LOW | `missing_bars` 只計算第一根到最後一根之間；`rule_version` 靠人工遞增 | **沒有修改行為**，修正文件的說法 |
| LOW | 分析讀取 K 線時沒有鎖定，執行期間資料被改寫時可能讀到新舊混合的內容 | **沒有修改行為**，列為已知限制；`input_checksum` 如實反映讀到的內容 |
| LOW | 其他：`open_only` 的條件沒有索引可用（實測回傳 99 筆時要濾掉 1,619 筆）、`/snapshot` 固定執行 6 次查詢、分析執行期間持有鎖的連線長時間閒置、時間欄位用 worker 的時鐘 | **沒有修改**；目前的資料量下不構成問題，資料量變大時再處理 |

修正之後，以相同的真實資料與設定重新分析 BTC-USDT-SWAP 的五個時間框架，並在資料庫內逐表比對修正前後的結果
（十張結果資料表 × 五個時間框架，共 50 組）：**筆數與內容完全相同**。也就是說，這批修正沒有改變任何偵測結果。

審查者另外指出既有的 `as_of` 等價測試涵蓋太少（只有 4 個切點、沒有比對過期與流動性的時間欄位、沒有涵蓋時段與 Dealing Range）。
已擴充為 16 個切點，比對每個區域與價位的狀態和全部時間欄位，以及每一類事件的筆數。
審查者自己另以 4 組設定 × 18 個切點、加上缺漏 12% 的資料 × 70 個切點做過同樣的比對，全部一致；那些組合沒有全部放進測試。

**這次審查之後的修正沒有再經過第二次獨立審查**；它們有各自的測試，並以上面的真實資料比對與實際操作確認。

### Phase 4（2026-12-26）

#### 自動化測試

```
$ cd backend && uv run pytest --cov=app
1,860 passed — 覆蓋率 98%
  （unit 1,279、integration 471；標記為 leakage 的有 128 個，其中一部分同時是單元或整合測試）
$ uv run ruff check app tests            → All checks passed!
$ uv run black --check app tests         → 通過
$ uv run isort --check-only app tests    → 通過
$ uv run bandit -r app                   → 無發現
```

Phase 4 新增的測試涵蓋的行為：

- **Setup**：定義的驗證（必要 / 加分 / 排除條件、進場 / 停損 / 停利規則、型別與上限、不認得的欄位）；
  六個模型各自的成立條件、進場區域與依據；交易計畫（停損與停利的各種規則、風報比、不合理的價位）；
  引擎以共用時鐘逐根執行、到期與提前失效；識別碼對輸入順序與數字寫法不敏感。
- **特徵**：每一類特徵的算法、方向正規化（多空鏡像後數值相同）、沒有資料時是空值而不是 0、
  開盤價只在「最近一次的開盤」還有效時才有值、同一個定義的樣本欄位一致。
- **標籤**：等待成交、成交那一根、持有、到期、跳空、成本、最大有利 / 不利幅度；兩種成交規則；
  小週期資料的使用與拒用（不完整、與大 K 線不一致）；多空對稱；
  **與逐筆真值對照**（`test_labels_tick_truth.py`：以更細的價格路徑算出真正的結果，標籤不可以比它樂觀）。
- **資料集**：配方的驗證與識別碼、依時間切分、purge 與 embargo、walk-forward、樣本權重、類別權重、
  市場狀態、篩選、統計、14 項品質檢查、內容雜湊。
- **資料洩漏**（`tests/leakage/`，合成資料）：
  Setup 的成立時間不早於完成它的 K 線、依據裡沒有晚於成立時間的東西；只送入過去的 K 線得到相同的 Setup、
  改動之後的 K 線不影響之前的 Setup；**切點包含不在整點上的時刻**，並逐筆比對
  `htf_bias`、大週期趨勢特徵、市場狀態只用了「當時已收盤」的 1H K 線；
  改動成立之前或標籤結束之後的 K 線，標籤一個值都不變；需要的未來 K 線不存在時標成 `incomplete`，不猜；
  標籤的設定不影響 Setup 與特徵；切分的前一段在下一段開始前至少隔一個 embargo；
  同樣的輸入在另一個行程、不同的 hash seed 下得到相同的內容雜湊。
- **建置流程**（經過資料庫）：內容等於純函式的輸出；全部在單一交易內寫入、失敗不留下內容；
  未收盤的 K 線不使用；兩個標的一起切分；同名並行建立時版本號連續（8 條真實連線）；
  時間與 K 線根數上限；同一個版本不會同時被建置兩次；worker 中斷後標成失敗；重新建置；
  已經結束的工作不會被另一則重複的訊息再執行一次。
- **API**：權限（401）、參數驗證（422）、找不到（404）、尚未建好（409）、已建好不可重建（409）、
  派送失敗（503）、稽核紀錄、請求內容上限（413）、極端的時間、過深的巢狀、NUL 與不成對的代理字元、
  `offset` 上限、`exchange` 不分大小寫。
- **匯出**：CSV 與 Parquet 的欄位固定（不論匯出哪一段都一樣）、空值與時間的格式、筆數上限、同時匯出的數量上限、
  依切分與成立時間篩選。

#### 以真實的 OKX 資料實際執行（Docker Compose，2026-12-26）

容器（backend、worker、frontend）以目前的程式重新建置後執行；資料庫 migration 在 `0004 (head)`。

**資料集 `btc-eth-2026`**：BTC-USDT-SWAP 與 ETH-USDT-SWAP，成立時間 2026-04-01 ～ 2026-12-01，六個內建定義，
其餘用預設值（`through` 成交規則、單邊成本 0.06%、最長持有 96 根、70 / 15 / 15 切分、embargo 24 小時）。

| 項目 | 結果 |
|---|---|
| 狀態 | `succeeded`，品質檢查整體 `warn`（沒有 `fail`） |
| 建置時間 | 約 22.5 秒（Apple M4 Pro 上的 Docker） |
| Setup | 4,584 個；有效（成為樣本）1,727 筆 |
| 特徵 | 91 個，其中 14 個是某些定義專屬的條件特徵 |
| 切分 | 訓練 1,205、驗證 253、測試 259；因標籤區間跨越或太靠近邊界被剔除 10 筆 |
| 配方識別碼 | `2f99f7bdd178755e` |
| 輸入資料雜湊 `source_data_version` | `d659cc7b…958e0` |
| 內容雜湊 `content_checksum` | `ab238d4bc26e947c9add59edae83f3900e8942b1650facf66276cdaabca34330` |

**可重現性**：同一份配方獨立建置兩次（版本 1 與版本 2），`content_checksum` 與 `source_data_version` 完全相同。

**標籤的分布**（這是標籤的出現頻率，**不是策略績效**；完整的表在
[`LABEL_GENERATION.md`](training/LABEL_GENERATION.md) 第 8 節）：
1,727 筆樣本中成交 1,039 筆——停利 318、停損 688、到期 33；沒有成交 688 筆。
停利占成交的 30.6%；平均 R −0.010，扣除成本後 −0.623。**六個內建定義扣除成本後的平均結果全部是負的。**
判定依據：77 筆靠小週期資料分辨出同一根 K 線內的先後，5 筆（成交的 0.5%）無法分辨而保守視為停損。

**資料集 `btc-1h`**（README 的範例）：BTC-USDT-SWAP，2024-06-01 ～ 2026-12-01，三個 1H 定義。
4,085 個 Setup、有效 1,282 筆、建置約 3.7 秒；成交 682 筆，停利占 32.4%，平均 R 0.025，扣除成本後 −0.153。

透過實際的 API 確認過的行為（全部沒有留下新的資料集）：

```
POST /datasets/build（不帶金鑰）                              → 401
POST /datasets/build（多了 shuffle 欄位）                     → 422 未知的欄位
POST /datasets/build（end 早於 start）                        → 422
POST /datasets/build（時間沒有時區）                          → 422
POST /datasets/build（end 在 9999 年）                        → 422
POST /datasets/build（description 含 \u0000）                 → 422
POST /datasets/build（定義巢狀 3,000 層）                     → 422 巢狀層數過多
POST /datasets/build（不存在的標的）                          → 404
POST /datasets/build（內容 1.1 MB，不帶金鑰）                 → 413
POST /datasets/{已建好的版本}/retry                           → 409 DATASET_ALREADY_BUILT
POST /datasets/{不存在的 id}/retry                            → 404
POST /datasets/{id}/retry（不帶金鑰）                         → 401
GET  /datasets/{id}/samples?offset=9223372036854775808        → 422
GET  /datasets/{id}/samples?limit=3                           → 200，meta.total = 1727
GET  /datasets/{id}/export?format=csv&split=test              → 200，檔名 btc-eth-2026-v2-test.csv，259 列
GET  /datasets/{id}/export?format=xlsx                        → 422
GET  /datasets/{id}/export?start=0001-01-01T00:00:00+14:00    → 422
GET  /analysis/setups?symbol=BTC-USDT-SWAP&timeframe=1H&exchange=OKX → 200
GET  /analysis/setup-definitions                              → 200，6 個定義
```

經過前端的 proxy（`:3000`）匯出：CSV 與 Parquet 都是 200 並帶有檔名；Parquet 檔 652,915 bytes。

**中斷與復原**（實際操作）：以和 `btc-eth-2026` 相同的配方送出建置 → 7 秒後強制結束 worker
（`docker compose kill worker`）→ 版本停在 `running`，資料庫裡沒有它的任何 Setup → 重新啟動 worker，
啟動後 5 秒內被標成 `failed`（訊息說明是執行中斷、沒有留下任何內容）→ `POST …/retry` → `succeeded`、
`attempts` = 2，4,584 個 Setup、1,727 筆樣本，`content_checksum` 與 `btc-eth-2026` 的兩個版本相同。
這個驗證用的資料集做完之後已經刪除。

#### 前端：資料集頁與 K 線圖的 Setup 圖層（2026-12-26）

```
$ cd frontend && pnpm lint          → 通過
$ pnpm typecheck                    → 通過
$ pnpm test:coverage                → 117 個測試檔、1,480 個測試通過
                                      Statements 98.65%、Branches 97.95%、Functions 99.02%、Lines 98.62%
$ docker compose up -d --build frontend（映像檔內執行 next build）→ 成功
```

在瀏覽器（獨立的測試 profile）對真實資料實際操作並確認：

| 操作 | 結果 |
|---|---|
| 開啟「資料集」頁 | 側邊欄有入口、Phase 4 模組顯示「可用」；版本清單列出三個版本與它們的 Setup 數、樣本數、品質狀態；有建立表單 |
| 開啟 `btc-eth-2026 v2` 的明細 | 摘要、來源與版本（`content_checksum` 與 API 回傳的相同）、13 項品質檢查、來源資料表 |
| 統計 | 結果分布表的數字與 API 相同，並註明「不是策略績效」 |
| 樣本明細 | 「成立當下已知」與「成立之後才發生的結果（事後資訊）」分開；標籤與 `invalidated_at` 在事後資訊那一段 |
| 匯出：選「剔除 Purged」→「下載 CSV」 | 瀏覽器開始下載 `btc-eth-2026-v2-purged.csv`；內容 10 筆、`sample_weight` 是空的；沒有錯誤訊息 |
| K 線圖（BTC-USDT-SWAP 1H）打開 Setup 圖層 | 圖層說明顯示資料集 `btc-1h v1`、資料集範圍、Setup / Label 版本、配方識別碼與有效 Setup 的筆數 |
| 把圖表捲到資料集涵蓋的期間（2026-11） | K 線上畫出 Setup 的進場價（Entry）、停損（紅色虛線 SL）、停利（綠色虛線 TP）與進場區域 |
| 點選一根有 Setup 的 K 線 | 明細列出該位置的三個 Setup（`order_block_retest_1h`、`breaker_retest_1h`、`ote_entry_1h`）：成立與到期時間、進場區域、進場、停損、停利、成立時價格、風報比、判斷依據；結果、R、MFE / MAE、切分、權重、失效時間與原因列在「成立之後才發生（事後資訊）」之下 |
| 把標的切換成 ETH-USDT-SWAP | Setup 圖層改用 `btc-eth-2026 v2`（最新建好、包含這個標的的版本） |

抽查一筆明細的數字（`order_block_retest_1h` 做空，成立於 2026-11-20 16:00 UTC）：進場 61,295.2、停損 62,052.7、
停利 59,780.2，風險 757.5、報酬 1,515.0，風報比 2；結果是停損，−1.00 R，扣除成本 −1.10 R；
第 42 根成交，成交那一根的收盤時間（2026-11-22 10:00）正好是 Setup 失效的時刻——與規則一致
（在期限之前收盤的 K 線仍可成交）。

**只有自動化測試涵蓋、沒有在瀏覽器實際操作到的情況**（如實列出）：

- 在前端的表單建立新的資料集（這次的資料集都是用 API 建立的；表單送出的請求格式有元件測試）。
- 建置中的版本自動更新、失敗的版本按「重新建置」。
- 匯出被後端拒絕時顯示後端的訊息（超過筆數上限、同時匯出的請求太多）。
- 沒有任何建好的資料集包含這個標的時，Setup 圖層的說明文字。
- 樣本清單的篩選與換頁。

**前端目前的限制**：見 `frontend/README.md` 的「K 線圖上的 Setup 圖層」與「資料集頁」。
主要是：版本清單沒有分頁、統計沒有顯示依標的 / 時間框架的分組與 walk-forward 各折、
匯出不能依成立時間分批、Setup 圖層不能指定資料集版本、沒有端對端（E2E）自動化測試。

#### 過程中發現並修正的問題

1. **標籤把「已經過了停利價」的 Setup 當成「還沒進場就先到停利」而取消。**
   第一次以真實資料建置時，745 筆沒有成交的樣本裡有 559 筆是這個原因。例如一筆 Order Block Retest：
   進場 67,386、停利 67,934，但成立當下的價格已經是 68,320.8——價格要先回到進場價，這張單才有意義，
   不應該在第一根 K 線就取消。修正：Setup 與交易計畫明確記錄成立當下的價格（`reference_price`），
   只有停利價還在它前方時，「先到停利就取消」才適用。修正後成交的樣本由 982 筆變成 1,039 筆。
2. **品質檢查 `feature_schema` 原本要求所有樣本的特徵欄位相同**，但每個定義有自己專屬的條件特徵，
   多個定義的資料集一定不通過 → 改為在同一個定義之內比對。
3. 文件與程式不一致之處 → 逐項對照程式碼修正（見下面審查的 L7 等項）。

#### 獨立程式碼審查（2026-12-26）

Phase 4 的後端由兩個審查者分別審查（都不參與實作；讀程式碼並做實驗，不修改 repo）：
一個看領域邏輯（Setup → 特徵 → 標籤 → 資料集），一個看 API、服務、資料庫與 worker。
每一項都對照程式碼確認後處理，修正的都先補上會失敗的測試。

**領域邏輯**：沒有 CRITICAL 與 HIGH，4 項 MEDIUM、8 項 LOW。
審查者確認沒有問題的部分：特徵、Setup、市場狀態都沒有用到未來的資料（非整點切點、逐筆 as-of 比對）；
60,000 個情境下標籤從未比逐筆真值樂觀；purge / embargo / walk-forward 與樣本權重的計算正確。

| 等級 | 問題 | 處理 |
|---|---|---|
| MEDIUM | 風報比由停利價反推，浮點誤差讓 `risk_multiple = 1.5`、`min_risk_reward = 1.5` 的 Setup 有一部分被拒絕（實驗：686 筆中 158 筆） | 以倍數計算停利時直接用倍數當風報比；定義裡 `min_risk_reward` 大於 `risk_multiple` 時拒絕 |
| MEDIUM | 停利「剛好碰到」就算成交，進場卻要求「越過」，兩者不對稱且偏樂觀 | 停利與進場一樣是限價單，套用同一個 `fill_rule`；停損是觸價單，碰到就算。文件同步說明 |
| MEDIUM | 開盤價特徵會用到很舊的值（4H 在冬令時間，紐約午夜的開盤價最舊 66 天），而且同一個定義的樣本欄位不一致 | 只在「最近一次的開盤」才有值，否則是空值；欄位固定依設定產生。Judas Swing 的 `beyond_open` 條件用同一個來源，一併修正 |
| MEDIUM | 洩漏測試的切點都在整點，抓不到「大週期 K 線提早可見」：審查者植入這種洩漏後，原本的測試 0 個失敗 | 切點改為包含不在整點上的時刻，並加上逐筆的 as-of 比對。**驗證**：依審查者的做法植入同樣的洩漏，新的測試有 7 個以上失敗；還原後全部通過。另外讓多時間框架引擎拒絕長度不符合時間框架的 K 線 |
| LOW | 成交期限不在 K 線格線上時（自訂的時間窗），已經定案的標籤會隨資料變多而改變，而且把期限之後的成交算進去 | 只有在期限之前收盤的 K 線算等待期間 |
| LOW | 極端設定下停利價可以是負數，到標籤階段才被標成不合理 | 產生交易計畫時就檢查停利價 |
| LOW | 逾時中止只在偵測階段有效，標籤階段不受保護 | 標籤迴圈也檢查時間上限 |
| LOW | 資料尾端的截斷偏差：結果還不知道的樣本被剔除，留下的偏向「很快就有結果」的（合成資料 40 個種子：留下的勝率 22.8%，真值 23.6%） | **沒有修改行為**，寫進文件（`LABEL_GENERATION.md` 3.8）。方向是保守的；`label_coverage` 檢查在比例超過 5% 時警告 |
| LOW | 一條註記的文字不精確 | 改寫 |
| LOW | 成立時刻到第一根可用 K 線之間的缺漏沒有註記 | 加上註記 |
| LOW | 樣本權重把被剔除（purged）的樣本也算進重疊 | 權重改為在同一個標的、同一段之內計算；被剔除與沒有成交的樣本權重是空值 |
| LOW | `split.train = 1e-12` 可以通過驗證；識別碼隨篩選清單的順序改變 | 每一段至少 1%；篩選清單先排序再計算識別碼 |

**API、服務、資料庫與 worker**：沒有 CRITICAL，2 項 HIGH、2 項 MEDIUM、8 項 LOW。
審查者確認沒有問題的部分：權限、SQL（沒有字串拼接）、檔名與 header、CSV 公式注入、NaN / Infinity、
同名並行建立（12 條真實連線）、狀態轉移、稽核、migration 與 model 一致、錯誤回應不含內部細節。

| 等級 | 問題 | 處理 |
|---|---|---|
| HIGH | 匯出把整個資料集的 ORM 物件載入 API 行程，不需要金鑰：5 萬筆要 5.8 秒、event loop 連續卡住 3.3 秒、記憶體多 1.2 GB | 重寫：只查匯出用得到的欄位、不經 ORM、組表在執行緒裡做；上限降為 50,000 筆、同時最多 2 個匯出（超過回 429）。同一個量測腳本重跑（約 5 萬筆）：CSV 2.1 秒、event loop 最長卡住 0.04 秒、行程記憶體峰值多約 140 MB |
| HIGH | 依 `split` 匯出時，各檔的欄位不一樣（某一段剛好沒有某個定義的樣本時少幾欄），依位置讀取會靜靜錯位 | 欄位一律用整個版本的特徵清單，與匯出哪些列無關；補上各段欄位相同的測試 |
| MEDIUM | worker 的子行程被換掉之後，會繼承主行程的資料庫連線，兩個工作可能共用同一條連線 | 子行程啟動時（`worker_process_init`）丟棄繼承來的連線池。**沒有在真正的 Celery worker 上重現過這個問題**，修正是依審查者的 fork 實驗 |
| MEDIUM | 請求內容沒有大小上限，而且在驗證金鑰之前就解析（50 MB 的 JSON 不帶金鑰也會被讀完） | 加上請求內容上限 1,000,000 bytes（413），在讀取內容之前就擋下 |
| LOW | 幾種輸入會回 500：極端的時間、巢狀數千層的配方、內容含 NUL、`offset` 超過 bigint | 全部改為 422：時間限制在 2000–2100 年（所有時間參數共用同一條規則）、巢狀最多 16 層、文字不可含 NUL 與不成對的代理字元、`offset` 上限 10,000,000 |
| LOW | `/analysis/setups?exchange=OKX` 回 404，但 `/market/candles?exchange=OKX` 是 200 | `exchange` 一律不分大小寫 |
| LOW | 對失敗的建置重複派送訊息，每則訊息都會整個重跑一次 | 已經結束（成功或失敗）的工作不會被訊息再執行；失敗的要經過 retry 才會重跑。分析（Phase 3）共用同一段程式，一併適用 |
| LOW | 時間上限只涵蓋偵測階段；超過硬性上限被殺掉時版本會停在 `running` | 標籤階段也檢查；另加軟性時間上限（上限 + 60 秒），讓它走正常的失敗流程，硬性上限（+ 300 秒）是最後的保險 |
| LOW | 新版本的 `description` 會蓋掉整個資料集的說明 | **沒有修改行為**，在 API 文件說明：說明屬於整個資料集，不是單一版本 |
| LOW | 單一 split 超過上限就沒有辦法匯出 | 匯出加上 `start` / `end`（依成立時間），可以分批 |
| LOW | 文件與實作不一致四處（時間的結尾、配方裡名稱的格式、錯誤的 `details`、被硬性上限殺掉後的狀態） | 逐項修正文件 |
| LOW | 測試的缺口（清單的順序、retry 的各種狀態、各段匯出的欄位、`exchange` 參數、同名並行建立） | 全部補上 |

修正會改變標籤與特徵的規則（停利的成交規則、開盤價特徵、樣本權重），所以三個真實資料集都刪除後以新的規則重建。
重建後 `btc-eth-2026` 的 Setup 數、樣本數、切分與上面統計表的每一個數字都和修正前相同，但 `content_checksum` 不同
（修正前是 `669bb503…895c6`）；**沒有逐欄比對是哪些欄位造成差異**。

**審查沒有涵蓋的部分**（審查者自己列出的）：真實行情下各問題的發生頻率（實驗都用合成資料）、
完整管線的多空鏡像實驗、跨平台的浮點一致性、20 萬筆規模的匯出、真實交易下「失敗不留下內容」
（既有測試以 savepoint 模擬）、migration 的 downgrade 實跑（實作過程中在開發與測試資料庫各做過一次）、前端。

#### 修正之後的第二次獨立審查（2026-12-26）

上面兩輪審查之後的修正，再交給一個沒有參與實作的審查者檢查（讀程式碼並做實驗，不修改 repo；
實驗寫進測試資料庫的資料列都已經刪除）。結果：沒有 CRITICAL，1 項 HIGH、2 項 MEDIUM、9 項 LOW。
每一項都先重現或對照程式碼確認，再補上會失敗的測試，然後修正。

| 等級 | 問題 | 處理 |
|---|---|---|
| HIGH | 軟性時間上限剛好在等資料庫回應時觸發，連線停在「另一個指令還在進行」的狀態，rollback 失敗，工作留在 `running`（實際重現：`another command is already in progress`） | rollback 失敗時丟棄這條連線、換一條新的再寫入失敗狀態；工作紀錄已經不存在時只記錄、不再丟出第二個錯誤。以真實連線 + `pg_sleep` 期間送訊號的測試確認 |
| MEDIUM | `GET /market/sync-jobs?status=%00` 回 500 | `status` 只接受四個狀態值，其他回 422 |
| MEDIUM | worker 停機期間按下的 retry，重啟後被「中斷的工作標成失敗」蓋掉，等於沒按 | retry 時檢查這個工作有沒有執行者（advisory lock）：`running` 但沒有執行者的直接重開為 `pending`，稽核紀錄註明 `abandoned: true`；真的還在跑的照舊拒絕 |
| LOW | 配方的鍵含不成對的代理字元時回 500 | 錯誤訊息輸出前一律轉成可以編碼的文字 |
| LOW | 說明欄含不成對的代理字元時，錯誤訊息是 Python 的原始訊息 | 在共用的文字檢查裡直接拒絕，訊息改為說明原因 |
| LOW | 錯誤訊息把很長的輸入原樣帶回（時間框架、欄位名稱、數百個未知欄位） | 帶回的輸入最多 32 個字元、單一欄位位置與訊息最多 200 個字元、明細最多 50 筆（再多只說還有幾筆）、整則訊息最多 2,000 個字元 |
| LOW | 匯出的名額在檔案還沒送完之前就釋放，慢速連線可以讓同時在記憶體裡的匯出檔超過 2 個 | 名額保留到檔案送完或連線中斷為止；檔案分段送出，超過 300 秒沒有送完就中斷連線 |
| LOW | 前端 proxy 的 30 秒逾時涵蓋整個回應，大檔案會傳到一半被切斷 | 逾時只計算到收到回應標頭為止 |
| LOW | `saveFile` 按下連結後立刻釋放暫時網址，部分瀏覽器可能來不及開始下載 | 連結先放進頁面再按、60 秒後才釋放。**只有單元測試，沒有在真實的 Safari / Firefox 驗證** |
| LOW | 工作成功後的 commit 在錯誤處理之外，commit 失敗時不會走失敗流程 | 和 HIGH 那一項一起修正，補上測試 |
| LOW | 派送失敗的工作沒有 `finished_at` | 補上 |
| LOW | `POST /market/sync` 默默忽略不認得的欄位 | 改為回 422，和其他寫入端點一致 |

修正後的驗證：後端完整測試 2,241 個全部通過（覆蓋率 97%）；前端 117 個測試檔、1,485 個測試全部通過
（statements 98.66%、branches 97.95%、functions 99.02%、lines 98.63%）。

**這一輪審查沒有涵蓋的部分**（審查者自己列出的）：真正的 Celery worker 與 Redis（軟性上限的訊號、訊息確認、
`worker_ready` 的執行順序、硬性上限的 SIGKILL）、真實的瀏覽器、Next.js proxy 的端對端流程、
`LABEL_GENERATION.md` 第 3 節與 5.6 節和程式碼的逐條比對、真實資料量下匯出讀取資料庫的時間、多個 uvicorn 行程並存的情況
（匯出名額是每個行程各算各的）。

**第二次審查之後的這批修正沒有再經過獨立審查**；它們各自有先失敗再通過的測試。

### Phase 5（2026-12-26）

#### 自動化測試

```
$ cd backend && make test                （python -m pytest --cov=app）
2,560 passed、0 skipped — 覆蓋率 99%（11,129 行裡有 163 行沒有涵蓋），11 分 35 秒
  （tests/unit 1,781、tests/integration 656、tests/leakage 123）
  Phase 5 的訓練相關測試 661 個：unit 484、integration 164、leakage 13
$ uv run ruff check app tests alembic scripts   → All checks passed!
$ uv run black --check / isort --check-only     → 通過
$ uv run bandit -r app                          → 無發現

$ cd frontend && pnpm lint && pnpm typecheck    → 通過
$ pnpm test:coverage
144 個檔案、1,853 個測試通過 — 覆蓋率 statements 98.91%、branches 97.34%、functions 99.24%、lines 98.88%
$ pnpm build                                    → 通過（含 /training）
```

Phase 5 新增的測試涵蓋的行為：

- **訓練設定**：每個演算法的超參數範圍與預設值、不認得的欄位、型別不對、超出範圍（包含位數極多的整數）、
  JSON 還原、設定的識別碼對欄位順序不敏感。
- **訓練樣本**：只取有成交的樣本與資料集記錄的特徵清單；清單裡有標籤欄位的名稱（或 `label_` 開頭）就拒絕；
  切分的時間順序、缺少 `label_end_time`、樣本數下限、特徵清單與樣本不一致。
- **分類**：四種演算法；特徵全是雜訊時不會被判定比基準好——包含**類別比例隨時間改變**（四種演算法 × 6 個亂數種子）
  與**訓練集缺少某個類別**的情況；有真實訊號時在比例改變下仍然看得出來；校準只用驗證集；基準的定義；
  沒有收斂時報告裡有警告；過度配適與校準斜率的警告。
- **指標**：Log Loss、Brier、ROC / PR AUC；ECE 在預測值相同時不會把同分的樣本切開；ECE 的抽樣雜訊；
  區塊拔靴法（固定種子、分批計算的結果與一次算完相同、3 萬筆時的記憶體尖峰低於 300 MB）；
  `lift` 的區間不受 R 整體平移影響。
- **Expected R**：每個目標各一個模型、基準是訓練集的平均；目標與特徵無關時不會被判定學到東西
  （即使同一個模型的其他目標有）；比平均還差的模型直接標成不能用；記住訓練集的模型有警告；
  改動之後的目標或特徵不影響模型。
- **啟用檢查**：每一項檢查的通過與不通過、損壞或缺欄位的報告一律不通過、斜率小於等於 0、停利類別沒有被校準、
  isotonic、較舊的訓練版本、套件版本不同、模型檔被改過。
- **模型解釋**：SHAP 的整體 / 依定義 / 偏向停損 / 每筆預測；方向相反時的說明；解釋失敗只留類別名稱；
  Celery 的時間上限不會被吞掉。
- **執行流程**（經過資料庫）：模型、評估、預測與「工作成功」在同一個交易寫入；失敗不留下模型；
  演算法的套件不存在、模型檔太大、輸出不是有限的數值、資料集版本不存在；重新執行；時間上限；
  同一個工作不會同時被執行兩次；MLflow 記錄失敗不影響訓練、另一個 worker 正在記錄時不重複記錄。
- **API**：權限（401）、參數驗證（422）、找不到（404）、資料集還沒建好（`DATASET_NOT_READY`）或不能用來訓練
  （`DATASET_NOT_USABLE`）、演算法的套件不存在（`ALGORITHM_UNAVAILABLE`）、已經成功的工作不能重新執行（409）、
  派送失敗（503）、啟用被拒絕時回傳每一項檢查、沒有略過檢查的方法、每種 task 最多一個使用中、
  訓練新模型不會改變使用中的模型、稽核紀錄（包含被拒絕的啟用）。
- **資料洩漏**（`tests/leakage/test_training_leakage.py`）：模型的輸入剛好是資料集版本記錄的特徵清單，
  清單以外的欄位（即使它直接洩漏答案）與成立之後才有的欄位都不是輸入；改動測試集的答案，模型與每一筆預測都不變；
  存下來的預測可以從特徵紀錄重新算出來；時間重疊的切分被拒絕；被 purge 與沒有成交的樣本不會被使用也不會被預測；
  訓練不寫入資料集。

**自動化測試沒有涵蓋的**（如實列出）：啟用與版本取號的並行只有下面的實機驗證，沒有自動化的並行測試
（測試共用一條資料庫連線，做不到真正的多連線）；沒有「Phase 4 建置 → Phase 5 訓練」的端到端自動化測試
（同樣只有實機驗證）；校準曲線的實際繪製與版面只在瀏覽器確認；沒有前端的端對端測試。

#### 真實資料上的訓練（開發環境：API + Celery worker + PostgreSQL + MLflow 都是實際的容器）

用 Phase 4 建好的兩個資料集版本，透過 `POST /api/v1/training/jobs` 建立工作、由 worker 執行：

| 資料集版本 | 樣本 | 有成交的樣本（訓練 / 驗證 / 測試） | 特徵數 | 品質 |
|---|---:|---|---:|---|
| `btc-eth-2026` v2 | 1,727 | 705 / 154 / 172 | 91 | warn |
| `btc-1h` v1 | 1,282 | 483 / 97 / 99 | 86 | warn |

七種設定先用訓練流程 1.0.0 各跑兩次（同名的 v1、v2）；獨立審查之後評估方法改版成 1.1.0，
同樣的七種設定再各跑兩次（v3、v4）。下面是 **1.1.0（v3）的數字**。開發資料庫裡 36 個訓練工作全部 `succeeded`，
每個 0.25 ～ 3.5 秒（LightGBM 0.4–1.2、XGBoost 0.6–0.9、Logistic Regression 0.25–1.1、Random Forest 分類 0.9–1.6、
Random Forest Expected R 2.7–3.5）。

**分類（停利 / 停損 / 逾時），測試集：**

| 模型 | 校準前 Log Loss | 校準後 Log Loss | 基準 | 改善的平均與 95% 區間 | ECE / 抽樣雜訊 | 停利 ROC AUC（校準前 / 校準後） |
|---|---:|---:|---:|---|---|---|
| Logistic Regression | 0.9515 | 0.7254 | 0.7499 | +0.0245 [−0.0052, +0.0631] | 0.083 / 0.088 | 0.510 / 0.545 |
| Random Forest | 0.7469 | 0.7352 | 0.7499 | +0.0147 [−0.0178, +0.0550] | 0.087 / 0.088 | 0.525 / 0.508 |
| XGBoost | 0.8089 | 0.7212 | 0.7499 | +0.0288 [−0.0213, +0.0843] | 0.080 / 0.087 | 0.507 / 0.531 |
| LightGBM | 0.8617 | 0.7201 | 0.7499 | +0.0298 [−0.0064, +0.0763] | 0.109 / 0.087 | 0.502 / 0.528 |
| LightGBM（`btc-1h`） | 0.8731 | 0.7425 | 0.7669 | +0.0245 [−0.0375, +0.0960] | 0.132 / 0.113 | 0.511 / 0.494 |

基準是「訓練集的類別比例經過同樣的校準」（`btc-eth-2026`：停利 29.8% / 停損 66.8% / 逾時 3.4%；
訓練集的比例是 31.1% / 66.1% / 2.8%）。1.0.0 的基準只用訓練集的比例（0.7529），同一批模型的改善是 +0.018 ～ +0.033。

**Expected R（迴歸），測試集：**

| 模型 | RMSE | 基準 RMSE | 平方誤差改善的平均與 95% 區間 | Spearman |
|---|---:|---:|---|---:|
| Random Forest | 1.447 | 1.572 | +0.376 [−0.028, +0.864] | 0.45 |
| LightGBM | 1.557 | 1.572 | +0.047 [−0.489, +0.698] | 0.28 |

**結論：沒有任何模型優於基準，也沒有任何模型通過啟用檢查。** 每一個改善的 95% 區間都包含 0；
測試集只有 172 筆（門檻 200）。這是如實的結果，不是程式的問題，補充的觀察如下：

- 校準前的停利 ROC AUC：訓練集 0.71（LR）/ 0.88（RF）/ 0.99（XGBoost、LightGBM），驗證集 0.35–0.48，
  測試集 0.50–0.53。模型記住了訓練資料，換一段時間就沒有鑑別力。
- 五個分類模型在驗證集上的停利校準斜率全部是負的（−0.45 ～ −0.06）：分數越高，實際停利的比例並沒有越高，
  校準因此把方向反過來。訓練集的停利 ROC AUC 校準前 0.71 ～ 0.99，校準後變成 0.001 ～ 0.37。
  1.1.0 把這一點變成一項啟用檢查（`score_direction`），五個模型都沒有通過。
- 「挑分數最高的 20%」（172 筆裡的 35 筆）：被挑中的樣本平均淨 R 是 −0.89 ～ −0.45，
  與全部樣本相比的差距，區間全部包含 0。測試集整體的平均淨 R 是 −0.61（訓練 −0.62、驗證 −0.72）——
  目前的 Setup 定義扣掉成本後本身就是負的。
- Expected R 的排序相關（Random Forest 0.45）大部分來自成本結構，不是對行情的預測：
  `risk_pct`（停損距離佔價格的比例）與實際淨 R 的 Spearman 相關在訓練 / 驗證 / 測試分別是 0.59 / 0.61 / 0.53；
  停損最窄的四分之一樣本在測試集上平均淨 R 是 −1.66（停損越窄，固定的手續費與滑價換算成 R 越大）。

**其他實測：**

- **可重現**：同一份資料、同一組設定跑兩次，7 組模型檔的 SHA-256 全部相同（1.0.0 的 v1 / v2 與 1.1.0 的 v3 / v4 各自比對）。
- **啟用被拒絕**：對 `setup-outcome-lgbm` v3 送 `POST /api/v1/models/{id}/activate` → `409 MODEL_GATES_FAILED`，
  回應列出 8 項檢查（測試樣本數 ✗、優於基準 ✗、停利機率有校準 ✓、分數的方向 ✗ 斜率 −0.123、
  校準誤差 ✗ 0.1088（機率完全準確時預期約 0.0872）、評估方法的版本 ✓、套件版本 ✓、模型檔檢查碼 ✓）；
  對 1.0.0 的 v1 再多一項「評估方法的版本」✗；沒有帶金鑰 → `401`。
  `audit_logs` 裡有每一次 `training.job.request` 與 `model.activate.refused`。
- **並行**：六個同名的訓練工作同時送出 → 六個模型的版本號是 1 ～ 6、沒有重複，各有剛好一筆 MLflow run。
- **MLflow**：35 個模型各有一筆 run（全部 FINISHED；26 ～ 32 個參數、分類 177 個（1.0.0 是 165 個）/ 迴歸 348 個指標，
  以及 `report.json`、`explanation.json`、`gates.json`、`model.joblib` 四個檔案）。
  Host 標頭的檢查：`localhost:5001` 與 `127.0.0.1:5001` → 200，`Host: evil.example.com` → 403。
- **MLflow 停機**：`docker compose stop mlflow` 之後建立訓練工作 → 工作照樣 `succeeded`（0.4 秒），
  模型的 `mlflow_run_id` 是空的、`tracking_error` 是「MLflow 記錄失敗（MlflowException），詳細內容請查看 worker 日誌」，
  worker 日誌有完整的原因。之後重新啟動 MLflow。
- **參數檢查**：`n_estimators` 給 401 位數的整數 → `422 VALIDATION_ERROR`「n_estimators 必須是 10 到 5000 之間的整數」
  （審查時是 500）。
- **預測紀錄**：`GET /api/v1/models/{id}/predictions?split=test` 回 172 筆，每一筆帶有前 5 個特徵的貢獻。

這些實測在開發資料庫留下 36 個訓練工作與 36 個模型（七個名稱各 v1 ～ v4，加上 `tracking-down-check` v1、
`concurrency-check` v1 ～ v6、從前端建立的 `browser-check` v1），沒有任何一個通過啟用檢查，也沒有任何一個是使用中的。

#### 前端：模型訓練頁（2026-12-26）

在 Orca 內建瀏覽器的獨立 profile、視窗寬 1440，對著真實的後端實際操作：

- **建立訓練工作**：填模型名稱、選 `btc-eth-2026` v2、分類、LightGBM；`n_estimators` 填 5 → 送出前就顯示
  「請輸入 10 到 5,000 之間的整數，或留白使用預設值」，沒有送出請求；改成 200 再送 → `202`，
  表單下方顯示「已建立訓練工作 browser-check（等待中 · c8feb20d）」。
- **進度**：訓練工作清單出現新的一列並標示「自動更新中」，幾秒內不用按重新整理就變成「完成」，
  模型清單同時多出 `browser-check v1`。
- **比較模型版本**：清單先列結論（沒有比基準好 / 啟用檢查未通過 / 未使用），再列測試集的數字
  （樣本數 172「樣本太少」、Log Loss 0.7221、基準 0.7499、改善 +0.0279（−0.0081 ～ +0.0736）、ECE 0.0834、ROC AUC 0.5168）。
- **評估報告**：結論、三則警告與一則說明、七項啟用檢查與各自的說明、樣本數、基準（種類、配適用的資料、基準的機率與訓練集的比例）、
  各切分的指標（校準前 / 校準後 / 基準）、與基準比較、校準參數與「斜率是負的」的提示、校準曲線與每一格的數字、
  ECE 與它的抽樣雜訊（校準後 0.0834 / 0.0873）、依分數排序的結果、SHAP（四則說明，包含「方向相反」）、
  預測、來源（訓練版本 1.1.0、設定指紋、檢查碼、套件版本、MLflow run、「測試集已經用來評估過 17 個同類的模型」）。
- **啟用**：按「啟用這個模型」→ 確認 →「啟用沒有成功 · MODEL_GATES_FAILED · HTTP 409」，
  下面列出三項沒有通過的檢查與原因。
- 整個過程 223 個請求裡只有這一個 409 不是成功的回應；console 沒有任何訊息。

**在瀏覽器裡發現並修正的問題：**

| 問題 | 修正 |
|---|---|
| 訓練工作與模型清單比畫面寬，「檢視模型」「檢視」被捲到右邊看不到 | 表格元件新增固定在右邊的欄位（`isPinned`），所有表格的操作欄都套用（分析、資料集、訓練） |
| 模型清單的結論（與基準比較、啟用檢查、使用中）排在最右邊，要捲動才看得到 | 結論移到數字前面 |
| 校準曲線縱軸的名稱壓在「50.0%」的刻度上 | 加寬圖的左邊界 |
| 後端 1.1.0 新增的 `score_direction`、`training_version`、`calibrated_class_prior`、`calibration_noise_tp`、`train_probabilities` 前端不認得 | 補上名稱與欄位；測試資料保留 1.0.0 的報告形狀（舊報告也要能顯示），新欄位由各測試蓋上去 |

**只有自動化測試涵蓋、沒有在瀏覽器實際操作到的情況**（如實列出）：Expected R 模型的明細、重新執行失敗的工作
（開發環境沒有失敗的工作）、成功啟用與停用（沒有任何模型通過檢查）、後端無法連線時的錯誤狀態、
比 1440 窄的視窗與手機版面、鍵盤操作與螢幕閱讀器。

**前端沒有做的**：啟用按鈕在檢查沒有通過時仍然可以按（後端會拒絕並說明原因）；沒有混淆矩陣；
預測一次只看一段切分，不能排序或依定義篩選；清單只顯示後端回傳的最近 50 筆；選取的模型與篩選條件不在網址上；
校準曲線上擠在一起的樣本數標籤會與線重疊；沒有端對端（E2E）自動化測試。

#### 用真實資料驗證時發現並修正的問題

| 問題 | 怎麼發現的 | 修正 |
|---|---|---|
| 迴歸模型摘要的 `model` / `baseline` 是 RMSE，`improvement` 卻是平方誤差的差（1.4473 / 1.5719 對 +0.3761），三個數字對不起來 | 看真實 API 回應 | 三個數字都改成平方誤差，`baseline − model == improvement.mean`（重建後實測 2.4707 − 2.0947 = 0.3761）；先寫失敗的測試再修正 |
| 「可能過度配適」的警告用校準後的機率計算，校準把輸出壓平之後就不會出現（LightGBM 校準前測試集 Log Loss 0.86 比基準 0.75 還差，卻沒有任何警告） | 真實資料的結果與雜訊資料的探測 | 改用校準前的輸出比較訓練集與測試集；五個分類模型現在都有這則警告（校準前：訓練集比訓練集的比例改善 21–75%，測試集 −26% ～ +1%） |
| 校準斜率是負的（模型的分數與結果方向相反）沒有任何提示 | 同上 | 新增警告，直接寫出斜率與它的意思；SHAP 解釋多一則「方向相反」的說明 |
| 文件的表格把校準後的 ROC AUC 標成「ROC AUC」，看不出校準把方向反過來 | 逐項核對文件與 API | 改成「校準前 / 校準後」兩個數字 |

#### 獨立程式碼審查（2026-12-26）

由另一個沒有參與實作的代理審查後端（只讀不改；它自己寫探測腳本實跑）。
**結論：沒有 CRITICAL；1 項 HIGH、6 項 MEDIUM、9 項 LOW。** 16 項全部處理，各有先失敗再通過的測試；
評估方法因此改版（`TRAINING_VERSION` 1.0.0 → 1.1.0），真實資料全部重新訓練（上面的數字）。

| # | 等級 | 發現 | 處理 |
|---|---|---|---|
| 1 | HIGH | 類別比例隨時間改變時，特徵全是雜訊的模型會通過全部啟用檢查：校準器用驗證集配適，等於拿到較新的類別比例，基準卻只有訓練集的比例。審查者的探測：停利比例 50% → 30%，四種演算法各 10 個亂數種子有 8 個通過 | 基準改成「同一套流程、沒有特徵」：訓練集的比例經過同樣的校準。新增啟用檢查 `score_direction`（停利的校準斜率必須大於 0）。重跑同一支探測：四種演算法、sigmoid 與 isotonic 都是 10 個裡 0 個通過。新增「雜訊 + 比例改變」的測試 |
| 2 | MEDIUM | 訓練集缺少某個類別時，基準對那個類別的機率是 0，Log Loss 被灌大，雜訊模型必定「比基準好」；警告的文字也寫錯（校準後的機率不是 0） | 同一個基準修正（校準後的基準對每個類別都有非零機率）；探測 10 個裡 0 個通過；警告與文件改寫 |
| 3 | MEDIUM | 「只取特徵清單」不是獨立的防線：真實的建置流程裡，特徵清單就是特徵紀錄所有鍵值的聯集，答案欄位混進特徵紀錄就會在清單裡；洩漏測試用的是手動給定的清單 | 訓練端新增標籤欄位的拒絕名單（18 個欄位名稱與 `label_` 開頭），清單裡有就拒絕訓練；文件改成實際的保證範圍 |
| 4 | MEDIUM | 拔靴法一次配置「2000 輪 × 樣本數」的陣列，14 萬筆時約 4.6 GB | 分批計算（每批最多 200 萬格）；3 萬筆時的尖峰低於 300 MB（測試） |
| 5 | MEDIUM | 使用者給的 `seed` 同時決定信賴區間的抽樣，邊界上的模型換個 seed 結論就不同 | 拔靴法改用固定的種子，與 `seed` 脫鉤 |
| 6 | MEDIUM | ECE 把預測值相同的樣本切到不同組（常數預測、正確答案是 0 時算出 0.08）；200 筆時門檻 0.1 落在抽樣雜訊的範圍 | 相同的預測值一定在同一組；報告多一個 `calibration_noise_tp`（機率完全準確時 ECE 的期望值），啟用檢查的說明與前端都並列出來。門檻本身沒有改 |
| 7 | MEDIUM | `lift` 的信賴區間把每次重抽的入選比例當成固定，R 整體平移之後區間就不一樣 | 每一輪重新計算「挑出來的平均 − 全部的平均」；加上平移不變的測試 |
| 8 | LOW | 驗證集沒有停利時，停利類別其實沒有被校準，檢查仍回報「有校準」 | 檢查改看停利類別實際用的校準函式 |
| 9 | LOW | 文件說啟用時「一律重新計算」，實際上只重新套用門檻，結論與樣本數讀的是存下來的報告；評估方法改版後舊報告仍可通過 | 文件改寫；新增啟用檢查 `training_version`（不是目前的訓練流程評估的模型不能啟用） |
| 10 | LOW | 位數極多的整數超參數讓伺服器回 500 | 回 422 |
| 11 | LOW | 模型解釋的例外處理會吞掉 Celery 的時間上限；失敗原因把例外原文送到公開的 API | 時間上限直接往上丟；原因只留例外的類別名稱，原文留在 worker 日誌 |
| 12 | LOW | Logistic Regression 沒有收斂時報告裡沒有記錄 | 加進報告的警告 |
| 13 | LOW | 有成交卻沒有 `label_end_time` 的樣本會通過時間順序檢查 | 直接拒絕 |
| 14 | LOW | 同一個工作的第二則訊息可能讓 MLflow 記錄兩次；上傳途中被砍掉時兩個欄位都是空的 | 記錄時持有該工作的鎖，拿不到鎖就跳過；被砍掉而沒有記錄的情況寫進文件（沒有自動補記） |
| 15 | LOW | 遮蔽連線字串的函式對密碼含 `/`、`@` 或查詢字串裡的 token 遮不乾淨 | 補上這些情況 |
| 16 | LOW | 文件：「七個模型」沒有列出開發資料庫裡其他的模型；API 文件說每次呼叫都寫稽核紀錄，其實三種 409 不寫 | 兩處都改正 |

**審查者確認沒有問題的部分**：補值、標準化、基準只用訓練集，校準器只用驗證集，測試集不影響模型；
時間順序檢查與 Phase 4 的切分規則一致；啟用流程的鎖與唯一索引的順序正確；模型與「工作成功」在同一個交易寫入；
文件第 13 節當時的數字逐項與 API 相符；API 行程不會載入 sklearn、XGBoost、LightGBM、SHAP、MLflow。

**審查者提出、沒有處理的疑慮**（如實列出）：

- 拔靴法的區塊長度是樣本數的立方根；多個標的、標籤區間重疊時群聚可能更長，信賴區間會偏窄。沒有量測。
- 被硬性時間上限或記憶體不足砍掉的工作會停在 `running`，直到 worker 重新啟動或有人重新執行；沒有定期清理。
- 軟性時間上限如果剛好落在最後一次寫入的往返中，理論上會出現「工作失敗但模型已經存在」。沒有重現。
- MLflow 的容器以 root 執行、沒有登入機制，Compose 網路裡任何容器都能讀寫（只綁定 `127.0.0.1`）。
- Random Forest 在很大的資料上用極端的超參數時的記憶體，沒有量測。

**這一輪審查沒有涵蓋的部分**（審查者自己列出的）：`tests/integration` 與 `tests/leakage` 只讀沒有執行；
沒有送任何 POST，啟用、重新執行與派送的並行只有推論；前端、Dockerfile 的建置、MLflow 伺服器的實際行為、
Alembic 遷移的實際執行；`uv.lock` 與相依套件的已知弱點；Phase 1 ～ 4 的特徵與標籤本身有沒有洩漏
（只看了與訓練的介面）；`explain.py` 的數值沒有獨立重新推導。

**審查之後的這批修正沒有再經過獨立審查**；它們各自有先失敗再通過的測試，其中第 1、2 項另外用審查者的探測腳本重跑確認。

#### 前端的獨立程式碼審查（2026-12-26）

另一個沒有參與實作的代理人審查模型訓練頁的前端（`features/training/`、`types/training.ts`、
`services/trainingApi.ts`、相關的 hook、`DataTable` 的固定欄位）。唯讀、不送任何 POST；
它用前端的 zod schema 實際解析開發資料庫裡全部 36 個模型的明細、評估報告與三段預測（全部通過），
並寫了 9 個探測測試重現問題。結果：CRITICAL 0、HIGH 0、MEDIUM 3、LOW 9。

| # | 嚴重度 | 問題 | 處理 |
|---|---|---|---|
| M1 | MEDIUM | 展開的預測明細寫「正值表示那個特徵把這一筆的分數往上推」，但 SHAP 解釋的是校準**之前**的輸出，畫面上的停利機率是校準後的。停利類別的校準斜率是負的時（開發資料庫裡 28 個分類模型全部如此），方向會被讀反 | 已修正：有校準的模型寫明「貢獻解釋的是校準之前的模型輸出」；斜率是負的時再加一句「正的貢獻反而讓上面的停利機率（校準後）變低」，表格上方的說明也註明校準把排序反了過來。停利類別實際套用的函式取自評估報告 |
| M2 | MEDIUM | 模型清單的「啟用檢查」是登錄當下的結果，啟用時後端還會多檢查訓練流程與套件版本；欄名沒有說明，清單可能顯示「通過」而明細顯示「未通過」 | 已修正：欄名改成「啟用檢查（登錄當下）」，表格上方的說明寫明啟用時會再檢查一次、以明細為準 |
| M3 | MEDIUM | 「（校準後）」只看模型設定的校準方法；停利類別在驗證集只有單一結果、實際沒有被校準（`identity`）時仍標成校準後。開發資料庫裡沒有這種模型 | 已修正：這時停利機率標成「（未校準）」，說明寫明停利機率是模型直接輸出的、不能當成勝率使用 |
| L1 | LOW | 訓練結束後，已經開著的模型明細不會更新（「測試集已重複使用 N 次」維持舊值） | 已修正：訓練全部結束時，模型明細與模型清單一起重新取得 |
| L2 | LOW | 「95%」寫死在畫面上，沒有用後端回報的 `confidence_level` | **沒有處理**：後端目前固定是 0.95，數字沒有錯；後端改信賴水準時畫面會標錯 |
| L3 | LOW | 明細裡的排序分數顯示成 `0.3839`，表格同一個值是 `38.4%`；沒有標校準狀態 | 已修正：分類模型的排序分數與風險分數都用百分比，並帶同樣的校準註記 |
| L4 | LOW | 無障礙：按「啟用這個模型」之後焦點掉到頁面開頭；收合的列 `aria-controls` 指向不存在的 id；按「檢視」之後明細出現在頁面最下方，沒有捲動也沒有移動焦點 | 已修正：確認區塊出現時焦點移過去（放在區塊本身，不放在「確定」按鈕上），取消之後回到原本的按鈕；`aria-controls` 只在展開時設定；選了模型就把明細捲進畫面並把焦點移過去 |
| L5 | LOW | 「使用中的模型」更新失敗時沒有提示，繼續顯示舊的 | 已修正：顯示「無法更新使用中的模型，顯示的是先前取得的資料」 |
| L6 | LOW | 依分數排序的差距整個小於 0 時，只說「沒有證據顯示比較好」，沒有說明顯比較差 | 已修正：這時寫「分數高的 Setup 事後的平均淨 R 反而比全部的低，這個分數的排序方向是反的」 |
| L7 | LOW | 訓練設定取不到時，「樣本太少」的標示靜靜消失 | **沒有處理**：這時「啟用檢查 未通過」仍然顯示 |
| L8 | LOW | 選好的資料集版本從清單消失後，畫面顯示「請選擇」，送出的卻是舊的 id（後端會拒絕） | 已修正：選擇會被清掉，送出前就提示「請選擇資料集版本」 |
| L9 | LOW | 固定在右邊的欄位：載入中的骨架列沒有固定；展開的補充列在窄畫面要橫向捲動才讀得完；測試只斷言 class 字串 | 骨架列已修正；另外兩點**沒有處理** |

每一項修正都有對應的測試；修正之後前端 144 個測試檔、1,871 個測試全部通過，覆蓋率（statements）98.92%，
`pnpm lint`、`pnpm typecheck`、`pnpm build` 都通過。**這批修正沒有再經過獨立審查。**

**審查者確認沒有問題的部分**：前端的 schema 與實際回應一致（含 15 個訓練流程 1.0.0 的舊模型）；
只有後端判定 `beats_baseline` / `is_better` / 檢查通過時才用綠色；缺值一律顯示「—」，前端沒有自行計算績效數字；
表單的範圍與後端的 `spec.py` 一致；啟用要兩步確認、被拒時列出每一項原因；輪詢的間隔與恢復；
`ADMIN_API_KEY` 只在伺服器端的 proxy 讀取；SHAP 一律寫「模型的依據，不是原因」，前端沒有自稱「勝率」。

**審查者列出、沒有確認也沒有處理的疑慮**：`task` 與工作的 `status` 是嚴格的 enum，後端新增一個值整份清單會變成
`INVALID_RESPONSE`；啟用在後端成功、回應卻解析失敗時畫面會顯示「啟用沒有成功」；啟用請求還在路上時切到另一個模型，
結果訊息不會顯示。

**這一輪審查沒有涵蓋的部分**：沒有用真實的瀏覽器做視覺、鍵盤、螢幕閱讀器與窄畫面的檢查；
沒有對真實的後端執行建立訓練、重試、啟用、停用；等待中、執行中、失敗的工作與 409 回應的實際形狀只對照後端的程式碼；
沒有跑 `pnpm build` 也沒有量覆蓋率；測試檔只看了測試名稱與部分內容。

### Phase 6（2026-12-26）

#### 自動化測試

```
$ cd backend && make test                （python -m pytest --cov=app）
3,244 passed、0 skipped — 覆蓋率 99%（14,114 行裡有 196 行沒有涵蓋），19 分 37 秒
  （tests/unit 2,260、tests/integration 829、tests/leakage 155）
  Phase 6 的回測、風險與決策相關測試 683 個：unit 479、integration 172、leakage 32
$ uv run ruff check app tests                   → All checks passed!
$ uv run black --check / isort --check-only     → 通過
$ uv run bandit -r app                          → 無發現
$ uv run alembic check                          → No new upgrade operations detected（開發資料庫在 0006）

$ cd frontend && pnpm lint && pnpm typecheck    → 通過
$ pnpm test:coverage
197 個檔案、2,849 個測試通過 — 覆蓋率 statements 99.19%、branches 98.06%、functions 99.45%、lines 99.17%
$ pnpm build                                    → 通過（含 /backtests、/backtests/[id]）
```

上面的數字是全部審查修正完成之後、在最後的程式碼上單獨重跑的結果。

Phase 6 新增的測試涵蓋的行為：

- **回測設定**：預設值、必填欄位、型別與範圍、另一個引擎版本存下來的設定會被拒絕、手續費或「滑價與點差」是 0 會被拒絕、
  AI 過濾的數量與門檻範圍、分批停利 / 保本 / 移動停損的規則、JSON 還原、設定的識別碼對商品的順序不敏感。
- **進場**：市價 / 限價 / 觸價三種進場單的成交條件與價格、跳空、限價單只在價格穿過時成交（`fill_rule`）、
  新單只能在之後開盤的 K 線成交、成交價偏離時縮小部位（只減不增）、偏離到停損或停利之外時不成交、過期、部分成交。
- **出場**：停損與停利的穿價與跳空、同一根 K 線同時碰到停損與停利算停損、分批停利、保本與移動停損（收盤更新、下一根生效，
  以及移動次數與「那一根也到過新停損價」的計數）、持倉期限、回測結束時強制平倉。
- **成本**：maker / taker 手續費各只收一次、滑價與點差一律往不利的方向、資金費率的時間與正負號
  （包含到期出場剛好落在結算時刻）、未扣成本的對照數字。
- **限制**：保證金、槓桿、曝險、持倉數、同一商品只有一個部位、數量與價格的格線、最小下單量。
- **帳戶層級的風險限制**：最大回撤 / 單日虧損 / 連續虧損成立時取消還沒成交的進場單、之後不再成交、同一根裡已經成交的保留、
  單日虧損當天不解除、冷卻結束之後恢復、期限到了的進場單不擋新的 Setup。
- **風險引擎與部位大小**：每一項限制的通過與不通過、停用、相關分組、換日；兩種部位大小的算法、成本計入風險、
  合約面值 / 數量精度 / 最小下單量、取整的浮點邊界。
- **決策引擎**：七項檢查的順序、每一步沒過的結果、模型分數再高也不能繞過規則與風險限制、沒有分數不放行、WAIT 與 REJECT 的區別。
- **與資料集標籤一致**：相同條件下回測的結果與 Phase 4 的標籤完全相同（800 個隨機情境）。
- **績效指標與報告**：每個指標的手算預期值、算不出來時是空值加原因、信賴區間（含只有 2 筆交易）、分組績效、
  權益曲線壓縮、基準比較（留下 / 濾掉依模型的分數判定）、結論只看樣本外、樣本內的標示、樣本太少的標示、誤判率。
- **執行流程**（經過資料庫）：由資料庫的 K 線跑完整個流程並儲存、同一份設定跑兩次檢查碼相同、
  資金費率用實際結算的費率、資料的提醒、失敗不留下結果、K 線數與時間上限、重新執行、同一個工作不會同時執行兩次、
  被停止的 worker 留下的回測可以重新開啟。
- **模型**：規則 / Setup / 特徵版本或定義與模型的資料集不同時拒絕、進出場方式與標籤不同時提醒、
  回測算出的分數與訓練時存下來的預測一致、模型檔的檢查碼、缺少套件時不洩漏安裝路徑。
- **API**：權限（401）、參數驗證（422）、找不到（404）、已經成功的回測不能重新執行（409）、
  進行中的回測太多（429）、派送失敗（503）、分頁與篩選、稽核紀錄、`Host` 標頭的允許清單（含格式不合法的 Host）。
- **資料洩漏**（`tests/leakage/test_backtest_leakage.py`）：之後的 K 線、資金費率、失效事件、模型分數都不能改變之前的交易與權益；
  `end` 之後的資料完全不影響結果。
- **前端**：回應的 schema（用真實後端的回應當樣本）、表單的驗證與送出的內容、績效數字的呈現規則
  （成本、樣本內、不知道樣本外界線、樣本太少、沒有交易、算不出來）、策略比較、權益曲線的資料轉換、交易篩選與分頁、
  輪詢、proxy 的 Host 允許清單。

**自動化測試沒有涵蓋的**（如實列出）：沒有「Phase 4 建置 → Phase 5 訓練 → Phase 6 回測」的端到端自動化測試
（只有下面的實機驗證）；進行中回測數量上限的並行只有單一連線的測試；權益曲線的實際繪製與版面只在瀏覽器確認；
前端的測試樣本是引擎 `1.0.0` 的回應加上後來補的欄位（`is_small_sample`），`1.1.0` 新增的欄位由各測試另外蓋上去；
沒有前端的端對端（E2E）測試。

#### 真實資料上的回測（開發環境：API + Celery worker + PostgreSQL 都是實際的容器）

透過 `POST /api/v1/backtests` 建立、由 worker 執行。BTC-USDT-SWAP 與 ETH-USDT-SWAP、六個內建 Setup 定義、
預設成本（taker 0.05%、maker 0.02%、滑價 0.02%、點差 0.01%）、起始資金 10,000、每筆風險 1%。
完整的數字與解讀在 [`BACKTESTING.md`](backtesting/BACKTESTING.md) 第 12 節，這裡只列摘要（引擎 `1.1.0`）：

| 回測 | 策略 | 交易 | 報酬率（已扣成本） | 平均淨 R | 結論 |
|---|---|---:|---:|---:|---|
| 純規則，2026-01-15 ～ 12-25 | 純規則 | 144 | −13.98%（未扣成本 +4.09%） | −0.138（−0.444 ～ +0.171） | — |
| 規則 + AI，2026-04-01 ～ 12-25（大部分是樣本內） | 純規則（基準） | 53 | −19.00% | | — |
| | + LightGBM 分類（≥ 0.4） | 3 | −2.65% | | 資料不足（3 筆全部在樣本內） |
| | + Logistic Regression（≥ 0.4） | 0 | — | | 資料不足 |
| | + LightGBM Expected R（≥ 0） | 179 | +220.13% | | 資料不足（135 筆在樣本內；樣本外 44 筆的平均淨 R −0.189） |
| 規則 + AI，2026-10-29 ～ 12-25（全部在樣本外） | 純規則（基準） | 108 | −12.59% | −0.256 | — |
| | + LightGBM 分類（≥ 0.3） | 71 | −14.53% | −0.321 | 看不出差別（提升 +0.100，−0.227 ～ +0.436） |
| | + Logistic Regression（≥ 0.3） | 74 | −18.86% | −0.484 | 看不出差別（提升 −0.033，−0.274 ～ +0.241） |
| | + LightGBM Expected R（≥ 0） | 39 | −0.89% | −0.042 | 看不出差別（提升 +0.068，−0.483 ～ +0.644） |

**結論：純規則策略扣除成本後是虧損的，沒有任何模型被證明能改善它。** 純規則策略的手續費 1,418.17、滑價 388.92，
合計比未扣成本的獲利還多；它在 2026-04-24 觸發最大回撤限制（20.61%，到期末沒有回復）。+220% 的那一個策略
179 筆裡有 135 筆是模型訓練、校準時看過的期間，系統對它的結論是「資料不足」，前端用琥珀色並標示「績效高估」。
資金費率只在資料庫有紀錄的期間（2026-09-22 之後）計入，報告有提醒。

**其他實測：**

- **可重現**：同一份純規則設定在引擎 `1.1.0` 上跑兩次（`e66d3b5e…`、`89e18f60…`），結果的檢查碼都是
  `e81c8310527a0ee3…`、市場資料的版本雜湊都是 `63e71fe1a7c07907…`，144 筆交易、−13.977%。每次約 24 秒。
- **引擎改版前後**：正確性審查之前（引擎 `1.0.0`）同樣三份設定的結果還留在開發資料庫：純規則 130 筆、−15.91%；
  2026-04-01 起的 Expected R 策略 183 筆、+230.17%；樣本外的基準 106 筆、−11.63%，Expected R 策略 43 筆、+2.22%。
  改版之後的數字是上表。兩個版本的結論相同（虧損、沒有模型被證明有用）。`1.0.0` 的工作重新執行會在 worker 失敗（版本不符）。
- **成本不可關閉**：`execution.taker_fee_pct` 送 0 → `422 VALIDATION_ERROR`「execution.taker_fee_pct 必須大於 0：回測必須包含手續費」，
  沒有建立任何回測；前端表單在送出前就擋下。
- **Host 允許清單**：對前端 proxy 帶 `Host: localhost:3000`、`127.0.0.1:3000` → 200；`Host: evil.example:3000` → `400 INVALID_HOST`；
  `Origin` 與 `Host` 同為攻擊者網域的 POST → 400。格式不合法的 Host
  （`localhost:3000@evil.example`、`localhost:evil.example`、`localhost:3000, evil.example`）與 `localhost.evil.example` → 400。
  直接連後端：`Host: localhost:8000` → 200；`rebind.example`、`localhost:8000@evil.example`、`localhost:evil.example` → `400 INVALID_HOST`。

開發資料庫裡現在有 8 個回測（全部 `succeeded`）：引擎 `1.0.0` 的 3 個、`1.1.0` 的 4 個，以及從前端表單建立的
`ui-check-ote-1h`（BTC、`ote_entry_1h`、2026-11-01 ～ 12-01，5 筆交易、+0.10%，標示「樣本太少」）。

#### 前端：回測頁（2026-12-26）

在 Orca 內建瀏覽器的獨立 profile，對著真實的後端實際操作：

- **清單**：列出每個回測與各策略的摘要（交易筆數、淨損益、報酬率、最大回撤、勝率、獲利因子、平均 R、Sharpe、結論），
  每一張表上方都有「已扣除交易成本」。
- **明細**（`ai-filter-2026-apr-dec`）：資料的提醒展開顯示；+220.13% 用琥珀色，旁邊是「含樣本內 135 / 179 筆：績效高估」；
  結論是「資料不足，不下結論」；每個策略自己的提醒直接列在那一列下面。切換策略時績效報告、權益曲線、交易明細、
  分組績效一起切換。權益曲線與回撤圖正常繪製。
- **建立回測**：空白送出 → 每個必填欄位都有訊息、沒有送出請求；taker 手續費填 0 →
  「請輸入大於 0、不超過 5 的數值：回測必須包含手續費。」；填好之後送出 → 建立 `ui-check-ote-1h`，
  清單不用重新整理就從「等待中」變成「完成」。
- console 沒有錯誤。
- **最後一次重建之後再確認**（後端、worker、前端一起重建）：側邊欄的 Backtesting 顯示「Phase 6 · 可用」；
  清單上 `ui-check-ote-1h` 標示「只有 5 筆交易：樣本太少」、+0.10% 是琥珀色，+220.13% 是琥珀色，虧損都是虧損的顏色；
  樣本外回測的明細頁，比較表的欄名是「模型的挑選」、上方有三個數字的說明，圖表正常繪製，沒有 `-0.00` 這種顯示；
  表單填 2010-01-01 ～ 2026-12-01 →「時間範圍最長 3660 天。」，起始資金填 `0x2710` →
  「請輸入大於 0、不超過 1,000,000,000,000 的數值。」，沒有送出請求（資料庫仍然是 8 個回測）；console 沒有訊息。


**在瀏覽器裡發現並修正的問題：**

| 問題 | 修正 |
|---|---|
| `ui-check-ote-1h` 只有 5 筆交易、+0.10%，卻用獲利的綠色顯示，沒有任何「樣本太少」的提示 | 後端的摘要新增 `is_small_sample`（少於 30 筆，與報告裡的門檻是同一個常數）；前端標示「只有 N 筆交易：樣本太少」，正報酬不用獲利的顏色 |

**只有自動化測試涵蓋、沒有在瀏覽器實際操作到的情況**（如實列出）：重新執行失敗的回測（開發環境沒有失敗的回測）、
`MODEL_NOT_USABLE` 與 429 的錯誤顯示、從表單建立帶 AI 過濾的回測（帶模型的回測是用 API 建立的）、
後端分不出樣本外界線的策略（開發資料庫裡沒有）、後端無法連線時的錯誤狀態、窄視窗與手機版面、鍵盤操作與螢幕閱讀器。

#### 獨立審查：回測引擎的正確性（2026-12-26）

由另一個沒有參與實作的代理審查回測引擎、風險引擎與報告（唯讀；它自己寫探測腳本實跑，包含 400 次、9,325 筆交易的
模糊測試）。**結論：10 項確定的缺陷（1 項高、1 項中高、2 項中、2 項中低、1 項低～中、3 項低），look-ahead、會計與可重現性沒有找到錯誤。**
10 項全部處理，各有先失敗再通過的測試；引擎因此改版（`BACKTEST_VERSION` 1.0.0 → 1.1.0），真實資料全部重跑（上面的數字）。

| # | 等級 | 發現 | 處理 |
|---|---|---|---|
| 1 | 高 | 最大回撤、單日虧損、連敗冷卻只在訊號成立時檢查；掛著的進場單在限制成立之後照樣成交（200 次觸發停機的隨機回測裡有 10 次），報告卻寫「之後沒有再開新倉」 | 每個時刻處理完 K 線之後檢查帳戶層級的限制，成立就取消所有還沒成交的進場單（新的結果 `risk_limit`） |
| 2 | 中高 | 基準比較的「留下 / 濾掉」是看「加上模型的那一次回測有沒有交易到」，不是模型的選擇；帳戶走上不同路徑時，模型核准的 Setup 會被算成濾掉 | 改成依模型的分數是否達到門檻判定；文件寫明 `kept + added` 不一定等於那個策略的交易筆數 |
| 3 | 中 | 保本與移動停損：同一根 K 線既推動停損、又回到新停損價以下時部位繼續持有，與文件「先後不確定一律往不利的方向」不符（移動停損 0.5R 時 43% 的移動受影響） | **沒有改成保守出場**：把它定義成「每根撮合 K 線收盤時更新、下一根生效」的規則，報告新增 `stop_moves` 與 `stop_moves_retraced` 兩個計數與提醒，文件改寫並列為已知限制（對即時移動的停損而言結果偏樂觀）。預設設定沒有保本與移動停損 |
| 4 | 中 | 已經不可能成交的進場單在到期那一刻仍留在委託簿，擋住剛好在那一刻成立的新訊號，也占用持倉數、曝險與保證金 | 做決策之前先清掉期限已到的進場單 |
| 5 | 中低 | 單日虧損限制不會鎖住：權益回升之後同一天又能開倉，與文件不符 | 當天觸發之後鎖住，換日才解除 |
| 6 | 中低 | 市價與觸價進場的張數用決策當下的價格算，成交價偏離之後實際虧損超過預算，R 看不出來 | 成交時用實際成交價重算張數，只減不增；價格已經到停損或停利之外就不成交（`price_moved`） |
| 7 | 低～中 | 資金費率結算用 `funding_rate`，不是實際結算的 `realized_rate` | 結算改用 `COALESCE(realized_rate, funding_rate)`；特徵仍然用當下已公布的值 |
| 8 | 低 | 到期出場剛好落在資金費率結算時刻時不付這一次，與回測結束時的強制平倉不一致 | 到期出場排在同一時刻的資金費率之後 |
| 9 | 低 | 只有 2 筆交易時，平均 R 的 95% 信賴區間寬度是 0 | 2 筆時用長度 1 的區塊重抽 |
| 10 | 低 | 權益可以遠低於 0，報酬率與回撤會超過 100% | **數字沒有封頂**：虧損超過起始資金時報告加上提醒；沒有模擬強制平倉列為已知限制 |

**審查者懷疑、沒有驗證的三點**：

- 成交量上限的單位（匯入端沒有乘合約乘數）：查證後，OKX 匯入的成交量是交易所回報的 base asset 數量，沒有問題；
  用 CSV 以「張數」匯入的路徑確實少乘了乘數，已修正並加測試。開發資料庫裡兩個商品的乘數都是 1，不受影響。
- 樣本外的金額欄位會被樣本內的結果影響：沒有改，寫進文件的已知限制（`verdict` 用的是 R，不受影響）。
- 模型與撮合設定不一致時沒有提醒：已處理，進出場方式與模型訓練時的標籤不同時，報告加上提醒。

**審查者確認沒有問題的部分**：look-ahead（同一時刻的事件順序、成交只用之後開盤的 K 線、失效事件、`end` 之後的 K 線不讀、
資金費率在結算時刻才進來）；會計（餘額變化等於淨損益總和、出場張數等於進場張數、滑價一律不利、手續費各算一次）；
多空鏡像；Sharpe / Sortino / Calmar / 最大回撤 / 獲利因子 / Wilson 區間 / 月報酬的公式；
`PYTHONHASHSEED` 不同時結果的雜湊完全相同；沒有訊號、沒有 K 線、一筆、兩筆、權益歸零的邊界情況。

**這一輪審查沒有涵蓋的部分**（審查者自己列出的）：沒有執行 `tests/integration`；服務層碰資料庫的部分只讀了程式碼；
頻率的數字來自合成的隨機走勢，不是真實行情；`realized_rate` 與 `funding_rate` 在實際資料上差多少沒有量測。

#### 獨立審查：回測 API 的安全性（2026-12-26）

由 API 安全審查代理審查回測的 API、服務層與 proxy（唯讀，只對執行中的服務送 GET）。
**結論：沒有 CRITICAL 或 HIGH；1 項 MEDIUM（既有的機制，不是 Phase 6 引入的）、4 項 LOW。**

| # | 等級 | 發現 | 處理 |
|---|---|---|---|
| M1 | MEDIUM | 後端與前端 proxy 都不驗證 `Host`，有 DNS rebinding 的風險：使用者瀏覽惡意網頁時，網頁可能經由本機的 proxy 讀取資料，並用 proxy 附上的管理金鑰發出寫入請求（審查者確認了後端接受任意 `Host`，攻擊本身沒有實測） | 已修正：後端新增 Host 允許清單（`ALLOWED_HOSTS`），前端 proxy 對所有方法檢查 `FRONTEND_ALLOWED_HOSTS`（預設 `localhost`、`127.0.0.1`），不在清單裡回 `400 INVALID_HOST` |
| L1 | LOW | 載入模型時 `ImportError` 的原文（可能帶安裝路徑）會寫進不需要登入就讀得到的 `error_message` | 已修正：原文只寫進 worker 日誌，回傳固定的訊息 |
| L2 | LOW | 等待與執行中的回測沒有數量上限，可以把 worker 的佇列塞滿 | 已修正：超過上限回 `429 TOO_MANY_ACTIVE_BACKTESTS` |
| L3 | LOW | 稽核紀錄的來源 IP 是 proxy 的位址、`actor` 固定是 `admin`、被拒絕的請求（401 / 422 / 409）不寫稽核紀錄 | **沒有處理**（全系統都是這個做法），寫進文件 |
| L4 | LOW | `risk.max_open_positions`、`max_consecutive_losses` 沒有上界（10^400 可以通過） | 已修正：上限 10,000 |

**審查者確認沒有問題的部分**：寫入端點都要管理金鑰（沒有設定金鑰時一律拒絕，固定時間比較）；請求本文與設定的大小、深度、
數量上限；`spec_from_dict` 對各種畸形輸入只會回報 `ValueError`；查詢全部參數化；結果以 `(job_id, variant)` 限定範圍；
模型檔載入前核對 SHA-256 與套件版本；`extra="forbid"`；交易成本在建立時與執行時各檢查一次。

**審查者提出、沒有處理的疑慮**：worker 的記憶體（K 線上限 150 萬根、基準加 4 個模型的結果同時在記憶體，Compose 沒有設記憶體上限，
沒有量測峰值）；模型檔的檢查碼與模型檔在同一個資料庫，能改寫資料庫的人就能在 worker 執行程式碼（既有的限制，文件有寫）。

**這一輪審查沒有涵蓋的部分**（審查者自己列出的）：沒有執行測試、沒有送 POST（寫入端點的授權是依程式碼判斷）；
Alembic migration 只看了表與約束的概要；DNS rebinding 的攻擊沒有實測。

#### 獨立審查：前端回測頁（2026-12-26）

另一個沒有參與實作的代理審查回測頁的前端（唯讀、不送寫入請求）。它用前端的 zod schema 解析真實後端的全部回應，
把前端組出的 22 種請求內容交給後端的解析器驗證，並對執行中的 proxy 實測 Host 允許清單。
**結論：CRITICAL 0、HIGH 0、MEDIUM 2、LOW 5，另有 5 個疑點。**

| # | 等級 | 問題 | 處理 |
|---|---|---|---|
| M1 | MEDIUM | 後端分不出樣本外界線的 AI 策略（`in_sample_trades` 是 `null`）被當成沒有樣本內交易，正報酬用獲利的綠色、沒有任何標記 | 已修正：標示「不知道樣本外的界線：不能當作模型有效的證據」，正報酬當成高估處理，比較表寫「不知道」，整段的結論改成「不知道樣本外界線，不下結論」 |
| M2 | MEDIUM | 新增的 `is_small_sample` 是必填；只重建前端、沒有一起重建後端時，清單與明細會整個變成 `INVALID_RESPONSE` | 部署順序的問題：後端、worker、前端一起重建，寫進部署文件 |
| L1 | LOW | 表單的時間範圍只檢查「結束晚於開始」；超過 3660 天或 2000 ～ 2100 年以外要等後端回 422 才知道 | 已修正：送出前檢查這兩條（常數與後端相同，以後端為準） |
| L2 | LOW | proxy 對格式不合法的 `Host`（`localhost:3000@evil.example`、`localhost:evil.example`…）太寬鬆。瀏覽器送不出這些值，屬於加固 | 已修正：前端 proxy 與後端都只接受「主機名稱或方括號裡的 IPv6，加上選用的連接埠」，其餘拒絕 |
| L3 | LOW | 找不到的回測（404）每 10 秒重查一次，不會停 | 已修正：404 時停止輪詢 |
| L4 | LOW | 來源資料的雜湊大多沒有顯示（每組 K 線的檢查碼、資金費率的檢查碼、合約規格） | **沒有處理**：畫面上只有整份資料的 `source_data_version`；寫進前端 README 的限制 |
| L5 | LOW | 數值欄位用 `Number(text)` 解析，`0x2710` 會被讀成 10000、`1e1` 讀成 10 | 已修正：回測表單的數值欄位與 AI 過濾的門檻只接受一般的十進位寫法（資料集與訓練表單沒有改） |

**五個疑點的處理**：

- 沒有任何交易的策略仍有幾個 `0.00`（後端送的是 0，旁邊有「沒有任何交易」的標記）：沒有改，寫進前端 README。
- 清單頁沒有後端的提醒（清單的 API 沒有回傳）：沒有改，寫進前端 README 的限制。
- 比較表的欄名「基準的交易」底下有「新增」，容易誤讀：已修正，欄名改成「模型的挑選」，並說明三個數字各自算的是什麼、
  「留下」加「新增」不一定等於那個策略的交易筆數。
- 極小的負值顯示成 `-0.00%`：已修正，四捨五入之後是 0 的值不帶正負號。
- 絕對形式的請求目標會被 Next.js 轉址（沒有經過 proxy、沒有帶金鑰，瀏覽器也送不出來）：沒有處理。

**審查者確認沒有問題的部分**：schema 與真實回應一致；列舉值與後端一致；提醒一律展開；樣本內策略的呈現；
數字的單位與正負號（179 筆交易的淨損益公式全部吻合）；算不出來的指標顯示破折號加原因；權益曲線的資料轉換；
前端組出的請求內容後端都接受（除了 L1 的兩種範圍）；交易篩選與分頁；輪詢與狀態；錯誤沒有被吞掉；
管理金鑰只在伺服器端的 proxy 讀取；Host 允許清單的預設值與各種繞過的寫法。

**這三輪審查之後的修正都沒有再經過獨立審查**；它們各自有先失敗再通過的測試，引擎的修正另外在真實資料上重跑確認。

### Phase 7（2026-12-26）

#### 自動化測試

```
$ cd backend && make test                （python -m pytest --cov=app）
3,510 passed、0 skipped — 覆蓋率 99%（15,808 行裡有 208 行沒有涵蓋），27 分 30 秒
  （tests/unit 2,399、tests/integration 949、tests/leakage 162）
  Phase 7 新增的測試檔 248 個測試：unit 124、integration 117、leakage 7
  （另外在既有的測試檔裡新增了績效指標、市場資料同步、設定與 Celery 啟動的測試，沒有算在這 248 個裡）
$ uv run ruff check .                           → All checks passed!
$ uv run black --check . / isort --check-only . → 通過
$ uv run bandit -r app                          → 無發現
$ uv run alembic check                          → No new upgrade operations detected（開發資料庫在 0007）

$ cd frontend && pnpm lint && pnpm typecheck    → 通過
$ pnpm test:coverage
231 個檔案、3,345 個測試通過 — 覆蓋率 statements 99.28%、branches 98.28%、functions 99.52%、lines 99.27%
$ pnpm build                                    → 通過（含 /paper-trading）
```

上面的數字是全部審查修正完成之後、在最後的程式碼上重跑的結果。後端的完整測試執行期間同一台機器還在重建容器、
跑前端測試與做瀏覽器驗證，所以花的時間比單獨執行長。

Phase 7 新增的測試涵蓋的行為：

- **可以處理到哪一刻**（`as_of`）：每個用到的時間框架都要有那一刻收盤的 K 線、資金費率的結算要到齊、
  還在等什麼的訊息、資金費率的結算間隔由最近幾次推算。
- **一次處理**（經過資料庫）：資料庫裡的每一列與不經過資料庫直接計算的結果逐欄相同；分很多次處理與一次處理到底相同；
  還在形成的 K 線不被使用、收盤之後才更新；資料晚到；沒有新資料時不寫入任何東西。
- **與回測一致**：停止之後的帳戶，交易與權益曲線與同一段範圍的回測完全相同；引擎的「不平倉」模式分段執行與一次執行相同；
  停止時的平倉與取消記在結束的那一刻（即使那一刻沒有撮合 K 線）。
- **已經記錄的歷史不被改寫**：過去的 K 線被改動時帳戶變成 `failed`、資料庫的內容保持原樣。
- **停止與結束**：使用者停止、到期、權益歸零；停止完成不了時幾次之後變成 `failed`；
  連續失敗達到上限時變成 `failed`；資料來源中斷不算失敗。
- **模型**：分數與門檻、分數只算一次之後沿用、模型不適用時的提醒、模型檔不見時的處理。
- **行情更新**：補齊、不必要時不發請求、分頁、壞資料、未收盤的 K 線、還沒結算的資金費率不存、
  資金費率不留洞（分頁中斷、超過一次能補的範圍）、不合理的資金費率（NaN、Infinity、極端值）不存。
- **帳戶快照與績效**：餘額、權益、未實現 / 已實現 / 當日損益、保證金、曝險、風險狀態；
  績效的期末權益含未實現損益、交易統計只算已出場的交易；一筆都還沒出場時的說法。
- **API**：每個端點的回應、權限（401）、參數驗證（422）、找不到（404）、同名的帳戶還在進行（409）、
  進行中的帳戶太多（429）、市場資料還沒準備好（409）、預估的 K 線數超過上限（422）、
  同時送出的開始請求排隊、分頁與篩選、稽核紀錄。
- **排程與 worker**：一輪處理所有進行中的帳戶、一個帳戶出錯不影響其他帳戶、時間不夠時剩下的留到下一輪
  而且最久沒處理的排在前面、同一個帳戶不會同時處理兩次；worker 與排程在啟用實盤的設定下拒絕啟動；
  排程不需要資料庫密碼與管理金鑰。
- **資料洩漏**（`tests/leakage/test_paper_leakage.py`）：現在之後的資料不被使用、資料來源標成「已收盤」的
  未收盤 K 線不被信任、還沒結算的資金費率不被儲存、之後的行情不改變已經記錄的歷史、開始之前不會交易。
- **前端**：回應的 schema、帳戶清單與選擇、開始表單的驗證與送出的內容、停止的確認流程與鍵盤焦點、
  帳戶狀態與落後的標示、帳戶總覽、部位 / 進場單 / 已出場的交易 / 訊號 / 餘額變動的表格與分頁
  （含換頁失敗）、績效報告上方的說明、文字換成模擬交易的說法、輪詢。

**自動化測試沒有涵蓋的**（如實列出）：市場資料是固定種子的隨機走勢與假的資料來源，沒有用真實的 OKX 回應；
沒有前端的端對端（E2E）測試；worker 的並行只測了鎖，沒有真的啟動兩個 worker 行程；
沒有量測帳戶進行很多天之後每次處理要多久；不同平台的浮點差異沒有驗證。

#### 變異檢查

把程式碼刻意改壞、確認測試會失敗，之後還原。12 個改壞的版本全部被抓到：

| 改壞的地方 | 抓到它的測試 |
|---|---|
| 不檢查歷史是否一致 | `test_paper_tick.py` |
| 不管資料是否完整，直接處理到現在 | `test_paper_tick.py` |
| 停止時不做最後的平倉 | `test_paper_tick.py` |
| 每次都重新替所有 Setup 評分 | `test_paper_models.py` |
| 相信資料來源說的「已收盤」 | `test_paper_leakage.py` |
| 還沒結算的資金費率也存下來 | `test_paper_leakage.py` |
| 連續失敗永遠不放棄 | `test_paper_tick.py`（3 個測試失敗） |
| 資料來源中斷也算失敗 | `test_paper_tick.py`（2 個） |
| 停止時取消的進場單不改成 `session_end` | `test_paper_tick.py`（1 個） |
| 停止或到期之後的失敗上限被忽略 | `test_paper_tick.py`（2 個） |
| 開始請求不排隊 | `test_paper_api.py`（1 個） |
| 還持有部位時的報告仍然說「沒有任何交易」 | `test_backtest_metrics.py`、`test_paper_tick.py`（各 1 個） |

#### 真實資料上的執行（2026-12-26 07:40 ～ 09:31 UTC）

完整的經過、數字與沒有觀察到的項目見 `docs/backtesting/PAPER_TRADING.md` 第 16 節。重點：

- 在真實的容器裡用 OKX 的公開市場資料執行了 4 個帳戶（2 個各執行約 1 小時 35 分，處理了 99 與 96 次）。
  排程每分鐘送出一輪；每根 5 分鐘 K 線收盤之後帳戶往前一根；08:00 的資金費率結算到齊之前帳戶停下來等待。
- 08:25 兩個帳戶都偵測到 2 個 Setup：純規則帳戶送出 2 張限價單（1 張成交、1 張到期沒有成交），
  AI 帳戶兩個都被模型否決（分數 0.3219、0.3386，門檻 0.4）。08:55 各再有 2 個被規則引擎拒絕的 Setup。
- 純規則帳戶停止時以最後一根的收盤價強制平倉：1 筆交易、淨損益 −0.8928（−0.69 R）。
  進場與出場的手續費、滑價與點差、淨損益、期末餘額都用實際的數字手算核對過，與 API 的回報一致。
- 執行期間容器重建了 4 次，每一次帳戶都在下一根 K 線照常前進，沒有失敗、沒有歷史不一致。
- 同時送出兩個開始請求（已經有 2 個進行中、上限 3 個）：一個 201、一個 429。
- 一輪的時間：等待 0.03 ～ 0.13 秒；兩個帳戶都前進一根 10.8 ～ 12.7 秒。
- 結束之後 4 個帳戶都是 `stopped`，沒有帳戶在背景繼續執行。

**這不能說明策略賺不賺錢**：只執行了一個多小時、只有 1 筆交易，而且那一筆是停止時強制平倉的。
沒有觀察到策略自己的出場（停損、停利、期限）、對持倉結算的資金費率、到期、權益歸零、`failed`、
資料來源中斷，也沒有數天以上的執行；這些只有自動化測試涵蓋。

#### 瀏覽器驗證

用獨立的瀏覽器 profile 對執行中的服務實際操作 `/paper-trading`（1440 × 900）：

- 頁面顯示的是真實的資料：帳戶清單、帳戶狀態（進行中 / 停止中 / 已停止）、帳戶總覽、策略與模型、
  還持有的部位（標記價、未實現損益、已付的手續費）、進場單（成交與到期沒有成交各一）、訊號與決定、績效報告上方的說明。
- **開始**：空白的表單送出時顯示三項驗證訊息、沒有建立帳戶；填好之後建立成功，下方自動切換到新的帳戶。
- **停止**（三個帳戶都是從頁面停止的）：按下之後鍵盤焦點在「取消」，取消之後回到「停止模擬交易」、帳戶仍在進行；
  確定之後狀態變成「停止中」，下一次更新變成「已停止（使用者停止）」，停止的按鈕消失。
- **已出場的交易**：停止時強制平倉的那一筆出現在表格裡（出場原因「模擬交易停止時平倉」），展開之後看得到
  成本拆解、兩次成交、決策的每一項檢查、風險限制的檢查、Setup 的條件與依據、決策當下的特徵。
- 瀏覽器主控台從頭到尾沒有任何訊息。

實際操作時發現並修正的兩個問題：

- 帳戶清單在 1440px 寬的畫面上「報酬率」那一欄被固定在右邊的「檢視」蓋住，要水平捲動才看得到。
  已修正：開始的時間併到「處理到」那一格的第二行，表格的最小寬度由 800px 改成 640px；修正之後不需要捲動（量過）。
- 帳戶持有部位、還沒有交易出場時，績效報告寫「這次模擬交易沒有任何交易」。
  已修正：這種情況改成「沒有任何已經出場的交易」（後端），有先失敗再通過的測試。

**沒有在瀏覽器裡看過的**：`failed` 的帳戶、409 / 429 的錯誤訊息、有模型分數的已出場交易、分頁超過一頁的表格、
1440px 以外的寬度、螢幕閱讀器實際讀出的內容。

#### 獨立審查：模擬交易的 API 與安全（2026-12-26）

由沒有參與實作的代理審查 API、服務層、排程與行情更新（唯讀，只對執行中的服務送 GET）。
**結論：沒有 CRITICAL 或 HIGH；2 項 MEDIUM、6 項 LOW。**

| # | 等級 | 發現 | 處理 |
|---|---|---|---|
| M1 | MEDIUM | 處理持續失敗的帳戶停不下來、也不會到期：永久占用名額與 worker；按了停止之後永遠是 `stopping`。開始時也沒有檢查之後會不會超過 K 線數的上限 | 已修正：連續失敗 `PAPER_MAX_CONSECUTIVE_FAILURES`（預設 30）次標成 `failed`；已經要求停止或已經過期的帳戶 3 次就標成 `failed`；資料來源中斷不算失敗；開始時依 `max_days` 預估 K 線數，超過上限回 422。**沒有處理**：API 派送的那一次處理沒有設期限（`expires`） |
| M2 | MEDIUM | 資金費率寫進資料庫之前沒有驗證：NaN 存得進去而且不會被覆寫、Infinity 會讓整輪失敗、極端值照樣套用 | 已修正：寫入前檢查是有限的數值、絕對值不超過 1。一般的同步剔除並計數；模擬交易的行情更新只存不合理的那一筆之前的紀錄，帳戶停在那個結算時刻等待並寫明原因 |
| L1 | LOW | `error_message` 會帶出交易所回應的原文與套件版本（不需要金鑰就讀得到） | **部分處理**：換行與控制字元收成空白，不影響日誌與畫面的排版；交易所訊息的原文仍然會出現，沒有改成固定的分類 |
| L2 | LOW | 「同名同時只能有一個」與數量上限可以被同時送出的請求超過 | 已修正：開始請求以 PostgreSQL advisory lock 排隊（有測試；實機在名額只剩一個時同時送出兩個，只有一個成功）。**沒有加資料庫的唯一索引**（唯一的寫入路徑已經排隊） |
| L3 | LOW | `GET /equity` 每次讀出帳戶全部的權益紀錄再壓縮，沒有上限 | **沒有處理**，寫進已知限制 |
| L4 | LOW | `scheduler` 容器拿到不需要的資料庫密碼與管理金鑰 | 已修正：排程只拿到 Redis 位址、間隔與日誌設定（在容器裡確認過） |
| L5 | LOW | `LIVE_TRADING_ENABLED` 只有 API 行程檢查，worker 與排程照常啟動；文件的說法不精確 | 已修正：worker 與排程啟動時也檢查，設成 true 就拒絕啟動；文件改成實際的行為 |
| L6 | LOW | 資料庫裡有一根很舊、交易所始終沒有確認的未收盤 K 線時，那個序列可能永遠補不到現在 | **沒有處理**，寫進已知限制 |

**審查者確認沒有問題的部分**：寫入的端點只有開始與停止，都要管理金鑰；參數驗證（範圍、固定值、格式）；Host 允許清單；
回應裡沒有機密、路徑或連線字串；整個 repo 沒有下單、撤單、讀餘額或私密憑證的程式碼，`mode` 無法從 API 設定、
資料庫有 CHECK；交易所的主機寫死、商品必須已經在資料庫（沒有 SSRF）；查詢全部參數化；策略設定的大小、深度與數量上限；
前端沒有不安全的渲染方式。

**這一輪審查沒有涵蓋的部分**（審查者自己列出的）：沒有送 POST、沒有執行測試或 Docker；沒有讀 `.env`、沒有直接查資料庫；
當時線上的帳戶還沒有訊號與交易；引擎內部只略讀，規則設定的大參數能把運算放大多少沒有驗證；
前端當時還在開發，只看了少數檔案；相依套件的 CVE 與 git 歷史的機密掃描不在範圍內。

#### 獨立審查：模擬交易後端的正確性（2026-12-26）

另一個沒有參與實作的代理審查後端的正確性。它自己寫探測腳本，在記憶體與測試資料庫裡實跑。
**結論：沒有 CRITICAL 或 HIGH；2 項 MEDIUM、1 項 MEDIUM / LOW、3 項 LOW。**

| # | 等級 | 發現 | 處理 |
|---|---|---|---|
| M1 | MEDIUM | 停止的那一刻剛好沒有撮合 K 線時（那一根缺漏），最後的平倉與取消沒有寫進資料庫：帳戶已經是 `stopped`，資料庫卻永久留著未平倉的部位，餘額變動的加總不等於餘額（實跑確認） | 已修正：結束時的平倉與取消一律記在 `as_of` 那一刻，不是最後一個事件的時刻。有先失敗再通過的測試 |
| M2 | MEDIUM | 資金費率是由新到舊分頁、每頁各自 commit：分頁中斷或超過一次能補的範圍時，中間留下永遠不補的洞，帳戶照樣越過（實跑確認，測試時把每頁的筆數縮小） | 已修正：收齊所有頁、確認接上資料庫裡最新的那一筆之後才一次寫入；接不上就什麼都不寫，下一輪重來 |
| 3 | MEDIUM / LOW | `stopping` 的帳戶遇到持續的錯誤永遠停不下來（實跑確認） | 已修正（與安全審查的 M1 同一個修正） |
| 4 | LOW | 「資料完整到哪一刻」只看每個時間框架的最後一根 K 線，不檢查中間有沒有缺漏；開始時也不檢查暖機的範圍是否完整。之後補上缺漏會讓進行中的帳戶變成 `failed` | **沒有處理**，寫進已知限制與「不要回補進行中的帳戶用到的資料」 |
| 5 | LOW | 資金費率的結算間隔變長時，`as_of` 每個週期會卡住一段時間 | **沒有處理**，寫進已知限制 |
| 6 | LOW | 歷史的雜湊沒有涵蓋：持倉的目前停損、訊號的特徵與檢查內容、合約規格 | **沒有處理**，寫進文件（第 6 節） |

**審查者確認沒有問題的部分**（實跑）：20 個情境、每個約 130 ～ 160 個切點，沒有任何一次假的歷史不一致
（限價 / 市價 / 觸價進場、分批加保本加移動停損、風險限制、部分成交、單商品與雙商品、有缺漏 K 線的行情）；
逐次寫入的結果等於一次算完的帳本；餘額變動的加總等於餘額的變動、權益減餘額等於未實現損益；
不同的 `PYTHONHASHSEED` 下雜湊與所有欄位完全相同。讀程式碼確認的：API 停止與 worker 的競態、鎖、
`as_of` 不倒退、未收盤的 K 線與還沒結算的資金費率不會被使用、模型分數沿用不會配錯。

**這一輪審查沒有涵蓋的部分**（審查者自己列出的）：真正寫入資料庫的程式只有 4 個探測走過；含模型的情境沒有實跑；
真正的並行（API 對 worker、兩個 worker 搶鎖）只做推論；沒有用真實的 OKX 資料與真實的時鐘；權益歸零的資料庫路徑、
migration、查詢端點沒有細讀；不同平台的浮點差異沒有驗證。

#### 獨立審查：前端模擬交易頁（2026-12-26）

第三個沒有參與實作的代理審查前端（唯讀、只送 GET）。它用前端的 zod schema 解析 20 份真實後端的回應，
並用真實的回應渲染整頁。**結論：CRITICAL 0、HIGH 1、MEDIUM 2、LOW 10。**

| # | 等級 | 問題 | 處理 |
|---|---|---|---|
| H1 | HIGH | 績效報告的總報酬率、淨損益、期末權益不含還持有的部位的未實現損益，畫面沒有標示，而且與同一頁帳戶總覽的數字不一致（浮虧中的帳戶在報告裡看起來沒有虧損） | 已修正（後端）：模擬交易的績效以權益計算，與帳戶總覽一致；已出場的交易的淨損益另外放在 `closed_net_profit`。頁面的報告上方說明哪些數字含未實現損益、哪些只算已出場的交易 |
| M1 | MEDIUM | 部位表的說明寫「未實現損益已扣除手續費與資金費率」，實際上只是價差 | 已修正：說明改成實際的算法 |
| M2 | MEDIUM | 停止的確認流程裡鍵盤焦點會掉到頁面最上面，確認訊息不會被讀出 | 已修正：確認區塊是 `alertdialog`，焦點移到「取消」，取消之後回到按鈕（在真實的瀏覽器確認過） |
| L1 | LOW | 換頁失敗時整張表與換頁的按鈕都消失，回不到看得到的那一頁 | 已修正：保留「上一頁」 |
| L2 | LOW | 已出場的交易的「最後的停損」其實是進場時的停損 | 已修正：只顯示「進場時的停損」；後端沒有保留最後的停損價，寫進已知限制 |
| L3 | LOW | 模擬交易頁出現「回測」的字樣（Sharpe 等算不出來的原因） | 已修正：後端存進績效的文字與前端顯示之前都換成模擬交易的說法 |
| L4 | LOW | 排序的說明不精確（實際是最新出場的在最前面） | 已修正 |
| L5 | LOW | 部位表的資金費率沒有說明正負的意思 | 已修正 |
| L6 | LOW | 帳戶清單只取 50 個，沒有提示 | 已修正：到達 50 個時說明更早的帳戶不在清單裡（仍然沒有分頁） |
| L7 | LOW | 「落後多久」用的是瀏覽器的時鐘 | 部分處理：畫面寫明「依這台電腦的時鐘」；算法沒有改，寫進已知限制 |
| L8 | LOW | 交易表的展開按鈕對輔助科技來說名稱都一樣 | 已修正：名稱帶上是第幾筆交易（回測頁同時受益） |
| L9 | LOW | 當日損益的日期沒有寫是 UTC；帳戶清單與帳戶總覽的報酬率旁邊沒有樣本太少的提醒 | 部分處理：日期標 UTC。**樣本太少的提醒仍然只在績效報告上方** |
| L10 | LOW | 兩個函式超過 50 行；幾處重複的常數與函式 | 已修正：拆開函式、合併重複的部分。`CostNotice` 的 `costsIncluded` 固定是 true（沒有改：後端的績效一律已扣成本） |

修正時另外發現的一點（實作前端的代理提出）：還持有部位時，成本拆分與「未扣成本」的對照數字只算已出場的交易，
不能直接和含未實現損益的總報酬率相減。已在報告上方與文件裡說明。

**審查者確認沒有問題的部分**：schema 與 20 份真實的回應一致；分頁、輪詢（只有進行中的帳戶才輪詢、404 停止）、
切換帳戶不會混到別的帳戶的資料；數字與時間的顯示（空值顯示破折號、時間標 UTC）；誠實原則的各項說明都出現、
沒有寫死的示範數字；管理金鑰只在伺服器端的 proxy 附加；沒有 `dangerouslySetInnerHTML`；回測頁的行為沒有改變。

**這一輪審查沒有涵蓋的部分**（審查者自己列出的）：沒有在真實的瀏覽器開過頁面；沒有送 POST；
當時沒有已出場的交易與已停止的帳戶可以對照；輪詢的時序是依套件的行為推論。
其中「真實的瀏覽器」「開始與停止」「已出場的交易」「已停止的帳戶」之後由我在瀏覽器驗證過（見上面的瀏覽器驗證）。

**這三輪審查之後的修正都沒有再經過獨立審查**；它們各自有先失敗再通過的測試（或變異檢查），
後端的修正另外在真實的容器裡重新部署、確認進行中的帳戶照常運作。

### Phase 7 之後的變更：模型訓練資料之前的期間算樣本外（2026-12-26）

Phase 8 還沒有開始；這是在 Phase 6 的回測比較上補的一項功能，加上一次真實資料的回測。

**為什麼做**：`BACKTESTING.md` 第 12.2 節那個 +220% 的策略有 135 / 179 筆交易落在模型看過的期間，系統對它不下結論。
要看它在沒看過的歷史上的表現，可以用的期間有兩段：模型的測試段之後（已經在第 12.3 節跑過，只有兩個月），
以及模型的訓練資料開始之前。後者當時做不到：系統只記了一個界線（測試段的開頭），在那之前的一律算樣本內；
而且 5m / 15m 的資料只從 2026-01-01 開始。

**做了什麼**

- **資料回補**：透過 `POST /api/v1/market/sync` 回補 BTC、ETH 的 5m 與 15m，範圍 2025-01-01 ～ 2026-01-01。
  四個工作都成功：每個商品 105,120 根 5m、35,040 根 15m，合計 280,320 根，沒有被拒絕的資料、沒有缺漏。
- **樣本內外的判定**：模型看過的期間現在有開頭也有結尾，兩個界線都只看 Setup **成立的時刻**
  （不看交易什麼時候出場、怎麼出場）。結尾是資料集測試段的開頭（沒有改）。開頭 `in_sample_from` 是資料集的
  `range_start` 減掉資料集設定的 embargo；回測跑進訓練資料的期間時，再往前留「一筆交易最久的時間」
  （進場單最久多久到期 + 持有上限），確保算作樣本外的交易在資料集開始前至少一個 embargo 就已經知道結果。
  讀不出 embargo、資料集沒有可用的時間切分、或紀錄互相矛盾時不認開頭，回到原本的行為。
- **往回測要講清楚**：訓練資料之前的那一段是往回測（模型是用它之後的資料訓練的）。有這種交易時，
  報告的提醒寫出兩個策略各有幾筆、它回答的是什麼問題；`comparison` 多了 `in_sample_from`、
  `earlier_baseline_trades`、`earlier_filtered_trades`；前端比較表的欄位改成「模型看過的期間」
  （起 ～ 迄），有開頭的時候才顯示「樣本外有兩段」的說明。
- 沒有資料庫的 migration（新的值存在既有的 `comparison` JSON 裡）；`BACKTEST_VERSION` 維持 `1.1.0`
  （撮合、成本、部位管理、績效指標都沒有變，同一份設定重跑的檢查碼相同）。

**真實資料上的結果**（完整數字在 [`BACKTESTING.md`](backtesting/BACKTESTING.md) 第 12.4 節）

BTC 與 ETH、六個內建定義、2025-04-01 ～ 2026-03-25、預設成本、`risk.max_drawdown_pct` 停用
（預設的 20% 會讓純規則策略中途停止開倉，就沒有可以比較的對象），只放 `expected-r-lgbm v4`、門檻 0：

| 策略 | 交易 | 報酬率（已扣成本） | 未扣成本 | 平均淨 R（95% 區間） | 最大回撤 |
|---|---:|---:|---:|---|---:|
| 純規則（基準） | 525 | −20.16% | +38.25% | −0.138（−0.314 ～ +0.045） | 27.84% |
| + LightGBM Expected R（預測 R ≥ 0） | 216 | −14.27% | +3.91% | −0.106（−0.310 ～ +0.116） | 25.05% |

挑選的提升 +0.081 R（95% 區間 −0.166 ～ +0.323），結論 `inconclusive`（看不出差別）；樣本內的交易 0 / 216。
**同一個策略、同一個門檻，在包含樣本內的回測裡是 +220.13%，在沒看過的一年是 −14.27%。**
沒有證據顯示這個模型改善了策略；兩個策略扣除成本後都是虧損。

解讀時要知道的：這是往回測，證據比往後測弱；這段期間沒有資金費率的資料，績效沒有計入資金費率；
最大回撤上限是停用的；模型沒有通過啟用門檻；這段期間的結果已經看過，之後再拿它來調門檻或換定義，
就不再是沒看過的資料。

同一份設定跑了兩次（`877fd5c7…` 約 81 秒、`363ca3c1…` 約 35 秒），第一次用的是審查之前的程式、
第二次是審查修正之後的程式：兩次的檢查碼（基準 `9c79b83f30c9ebd5…`、加上模型 `d516043844464dc5…`）、
市場資料的版本雜湊（`81a6f26d9e2e35a1…`）與每一個數字都相同。第二次的 `earlier_baseline_trades` 是 525、
`earlier_filtered_trades` 是 216；第一次存下來的結果沒有這兩個欄位。

#### 自動化測試

```
$ cd backend && python -m pytest
3,548 passed，12 分 33 秒（比 Phase 7 多 38 個：新的 test_backtest_model_rules.py 28 個、
  test_backtest_report.py 8 個、test_backtest_models.py 2 個）
  這一次沒有量整體的覆蓋率。改動的四個檔案用相關的 105 個測試量：report.py 98%、
  backtest_model_rules.py 97%、backtest_models.py 97%、backtest_run.py 92%；沒有涵蓋到的行都不是這次改的
$ uv run ruff check app tests                   → All checks passed!
$ uv run black --check / isort --check-only     → 通過
$ uv run bandit -r app                          → 無發現
$ uv run alembic check                          → No new upgrade operations detected

$ cd frontend && pnpm lint && pnpm typecheck    → 通過
$ pnpm test:coverage
231 個檔案、3,349 個測試通過 — 覆蓋率 statements 99.28%、branches 98.28%、functions 99.52%、lines 99.27%
$ pnpm build                                    → 通過
```

完整的後端測試跑完之後，又在一個既有的整合測試裡加了一個斷言（見下面的變異檢查），
之後只重跑了那個測試檔（`test_backtest_models.py`，35 個通過），沒有再跑一次全部。

#### 變異檢查

把程式刻意改壞、確認測試會失敗，之後還原。

- 單元層級 19 個，全部被 `test_backtest_report.py` 或 `test_backtest_model_rules.py` 抓到：改看出場時間、
  剛好在界線上算樣本外、訓練資料之前一律當作看過、不說明往回測、提醒不寫看過的期間的開頭、不留 embargo、
  跑進訓練資料時不留最長持倉時間、提早結束的回測也多扣一段、剛好在界線結束的回測多扣一段、
  最長持倉時間少算兩根、取最短的定義、embargo 沒有上限、紀錄矛盾時照用、
  提醒不管回測是不是早於看過的期間、橫跨全部時只說之後、往回測的提醒只看基準、
  過濾策略的往回測筆數算錯、比較結果不帶 `in_sample_from`、忽略持有上限的設定。
- 整合層級 3 個（`test_backtest_models.py`）：回測沒有把開頭交給比較、載入模型時不算開頭，這兩個被抓到。
  第三個（模型的提醒沒有收到開頭）**一開始沒有被抓到**；在既有的測試裡加了一個斷言之後才被抓到
  （確認過它在改壞的版本上失敗、在原本的程式上通過）。

#### 瀏覽器驗證

在 Orca 內建瀏覽器打開重跑的那一個回測：比較表顯示「看不出差別」「+0.08 R（-0.17 R ～ +0.32 R）」
「留下 138 / 濾掉 387 / 新增 107」「0 / 216」「2026-03-31 00:00 UTC ～ 2026-10-28 14:50 UTC」，
往回測的提醒與「樣本外有兩段」的說明都有出現。改動之前存下來的 `ai-filter-2026-apr-dec`
顯示「2026-10-28 14:50 UTC 之前」、樣本內的標示照舊，沒有出現「樣本外有兩段」的說明。兩頁的主控台都沒有訊息。
只做了讀取，沒有自動化的端對端測試。

#### 獨立審查（2026-12-26）

一個沒有參與實作的代理審查了第一版的改動（唯讀）。**結論：CRITICAL 0、HIGH 0、MEDIUM 1、LOW 8。**
它確認了資料洩漏的檢查：資料集只收 `range_start <= 成立時刻 < range_end` 的 Setup、標籤只用成立之後的 K 線、
沒有任何特徵來自更早的交易的結果、模擬交易不受影響。

| # | 等級 | 問題 | 處理 |
|---|---|---|---|
| 1 | MEDIUM | 第一版用「出場時間早於訓練資料」判定樣本外：交易算不算樣本外取決於它怎麼結束（界線附近，快出場的才算） | 已修正：改成只看成立的時刻；回測跑進訓練資料時界線往前留一筆交易最久的時間 |
| 2 | LOW | 往回測的提醒只算純規則策略的筆數 | 已修正：兩個策略各寫幾筆 |
| 3 | LOW | 同一個 Setup 在兩次模擬裡出場時間不同，可能一邊算樣本外、一邊算樣本內 | 隨 #1 修正（判定不再用到出場時間） |
| 4 | LOW | embargo 沒有上限，離譜的值會讓日期運算溢位 | 已修正：超過資料集設定允許的上限就不認開頭 |
| 5 | LOW | 回測橫跨訓練資料前後時，「完全沒有被用過的資料」只說了之後那一段 | 已修正：兩段都寫 |
| 6 | LOW | 前端「樣本外有兩段」的說明不管有沒有開頭都顯示 | 已修正：有開頭才顯示 |
| 7 | LOW | 往回測沒有結構化的欄位；回測清單上的結論看不出是不是往回測 | 部分處理：`comparison` 加了 `earlier_*` 的筆數。**清單上仍然沒有標記**，寫進 `BACKTESTING.md` 第 13 節 |
| 8 | LOW | `DATABASE_DESIGN.md` 的欄位說明還是舊的 | 已修正 |
| 9 | LOW | 比較的規則改了，`BACKTEST_VERSION` 沒有跟著改 | **沒有改**（我的判斷）：撮合、成本、部位管理與績效指標都沒有變，檢查碼相同；差別寫進 `BACKTESTING.md` 第 13 節。改動之前存下來的結果沒有 `in_sample_from`，前端顯示成「… 之前」 |

**審查者自己列出沒有檢查的部分**：資料庫裡實際的資料集與模型紀錄、整合與洩漏測試、前端的測試與型別檢查、
`BACKTESTING.md` 第 12.4 節的數字；Setup 定義、特徵與門檻有沒有看著 2025 年那段期間調過，從程式碼看不出來。
關於最後一點我查得到的事實：`expected-r-lgbm v4` 只用 2026-04-01 之後的資料集訓練；門檻 0 沿用之前的回測；
Setup 定義的程式自 Phase 4 的提交（`3cf3396`）之後沒有改過，5m / 15m 在這次回補之前沒有 2025 年的資料。
但 Phase 4 曾經用三個 1H 的定義在 BTC 2024-06 ～ 2026-12 上建過資料集、看過標籤的統計
（`LABEL_GENERATION.md` 第 8.6 節），所以**規則在 2025 年的整體表現不是完全沒看過**；
Phase 4 提交之前有沒有因此調過定義，從 git 紀錄看不出來。

**審查之後的修正（包括 #1 的重新設計）沒有再經過獨立審查**；它們有上面的單元測試、整合測試與變異檢查，
並且用修正之後的程式重跑了真實的回測。

**這次沒有做的**（如實列出）：沒有把往回測與往後測的結論分開算；回測清單沒有往回測的標記；
沒有回補 2025 年的資金費率（那段期間的績效不含資金費率）；沒有用回補的資料重建資料集或重新訓練模型
（那會讓 2025 年變成模型看過的期間）；沒有試其他門檻或其他模型（在同一段資料上反覆嘗試不是證據）。
