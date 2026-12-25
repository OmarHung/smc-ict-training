# Development Roadmap

> 本文件記錄**實際進度**。狀態欄只有在「程式碼完成 + 測試通過 + 實際執行驗證過」之後才會標示為 ✅。
> 尚未動工的項目一律標示 ⬜，不會把規劃寫成已完成。

最後更新：2026-12-26（Phase 1、Phase 2、Phase 3 完成並驗證；Phase 4 尚未開始）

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
| Setup 偵測、特徵工程、標籤、資料集 | 無 | ⬜ Phase 4 |
| ML 訓練、評估、SHAP、MLflow、Model Registry | 無 | ⬜ Phase 5 |
| Event-driven 回測、績效分析、基準比較 | 無 | ⬜ Phase 6 |
| Paper Trading、決策引擎、風險引擎 | 無 | ⬜ Phase 7 |
| 持續學習、漂移偵測、重新訓練、Rollback | 無 | ⬜ Phase 8 |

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
| Open Interest 歷史、Ticker / Bid / Ask | adapter 可取得並有測試，**尚未接到同步流程與資料表** | Phase 4 需要 OI 特徵、Phase 7 需要即時報價時接入 |
| Order Book | 只能手動觸發抓一筆快照 | 連續收集在 Phase 7 |
| 自動排程的增量同步 | 未實作，需手動（或自行以 cron）呼叫 API | Phase 7 與即時資料流程一起實作 |
| WebSocket 即時資料 | 未實作 | Phase 7 |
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
| ICT 進場模型：Judas Swing、Power of Three / AMD、SMT Divergence、Turtle Soup、Silver Bullet、Opening Range、Daily / Weekly Profile、ICT 2022 Model | **未實作**。只有它們會用到的基礎元件（時段、Macro 時間窗、開盤價、OTE、Sweep、MSS、FVG） | 這些是進場模型，與 Phase 4 的 Setup Engine 一起以 plugin 的形式實作；`ICT_MODELS.md` 屆時建立 |
| `GET /analysis/setups` | 未實作 | Phase 4 |
| 以共用時鐘逐根執行的多時間框架結果寫入資料庫 | `MultiTimeframeEngine` 已實作並有測試，但目前沒有流程把它的結果存下來；API 的 `/analysis/snapshot` 是把各時間框架**各自獨立**的最新分析放在一起 | Phase 4 的 Setup 偵測會以共用時鐘逐根執行 |
| 尚未確認的 Swing 的 API 與圖表顯示 | 引擎可以查詢（`pending_swings`），API 與資料庫都不提供 | 未確認的結果不可以進入分析流程；有顯示需求時再加 |
| 增量分析（接續上一次的狀態） | 每次分析都從範圍內的第一根 K 線重新計算 | Phase 7 的即時分析需要時實作 |
| 刪除、清除分析結果 | 沒有 API，也沒有自動清除 | Phase 8 |
| 1m K 線的分析 | 程式支援，但**沒有實際執行過**（資料庫裡沒有 1m 資料） | 需要時先回補 1m K 線 |
| 成交量分布、Tick、委託簿相關的判定 | 未實作；所有規則只用 OHLCV | 目前沒有對應的資料 |
| 圖表上的 Entry、Stop Loss、Take Profit | **未實作**。目前沒有 Setup，所以沒有進場與出場價位可以畫 | Phase 4 的 Setup 偵測完成後加入 |
| 圖表上的開盤價（Daily Open、Midnight Open）、Displacement 標記 | API 有資料，圖表沒有畫 | 需要時再加 |
| 結果查詢的分頁 | 沒有游標分頁；超過筆數上限時回應會標示 `truncated`，要分段查詢 | 需要時再加 |
| 前端的端對端（E2E）自動化測試 | 沒有；前端有單元與元件測試，瀏覽器操作是手動驗證的 | 之後的階段視需要加入 |

### Phase 4 — Setup & Dataset Engine ⬜

- Setup Engine 與六種模型（Sweep+MSS+FVG、OB Retest、Breaker Retest、OTE、Silver Bullet、Judas Swing）
- 必要條件 / 加分條件 / 排除條件、Entry / SL / TP / 失效規則（設定檔）
- Feature Engineering Pipeline 與版本管理
- Triple Barrier Labeling（同根 K 線 SL/TP 衝突：先查低週期，否則保守假設）
- Dataset 產生、版本、時間序切分、Purged / Walk-forward、匯出 Parquet / CSV

**驗收標準**：可以使用歷史資料建立可重現、可檢查的訓練資料集。

### Phase 5 — ML Training ⬜

- Logistic Regression baseline、Random Forest、XGBoost、LightGBM
- Setup 分類、Expected R 迴歸、Setup 排序
- 機率校準（Brier Score、Log Loss、Calibration Curve）
- SHAP 解釋、MLflow 追蹤、Model Registry（啟用需通過評估門檻）

**驗收標準**：可以透過 API 或前端建立訓練任務、完成訓練、查看模型評估報告。

### Phase 6 — Backtesting ⬜

- Event-driven 回測引擎、訂單型別、部分成交、手續費 / 滑價 / Funding
- 風險管理、部位計算（合約面值、數量精度、最小下單量）
- 績效指標、基準比較（規則策略 vs 規則 + AI 過濾）

**驗收標準**：可以對指定日期、標的及策略進行可重現回測，輸出逐筆交易及完整績效報告。

### Phase 7 — Paper Trading ⬜

- 即時資料、即時分析、AI 預測、決策引擎、風險引擎
- 模擬下單與成交（與回測共用成交模型）、部位管理

**驗收標準**：在不連接實盤下單功能的情況下，持續執行完整交易流程。

### Phase 8 — Continuous Learning & Monitoring ⬜

- 預測與績效監控、特徵 / 績效漂移偵測
- 排程 / 觸發式重新訓練、模型比較、升級門檻、Rollback

**驗收標準**：可持續收集新的交易結果、產生新的資料集，並透過驗證流程評估新模型。

---

## 4. 需要使用者提供或決定的事項

| 項目 | 是否必要 | 說明 |
|---|---|---|
| `POSTGRES_PASSWORD`、`ADMIN_API_KEY`、`GRAFANA_ADMIN_PASSWORD` | 必要 | 寫在 `.env`（不提交）。`.env.example` 有產生方式 |
| OKX API Key | **不需要** | 本系統只使用公開市場資料 API，不需要也不應該設定交易權限的金鑰 |
| 歷史資料範圍 | 建議決定 | 目前已下載：1H / 4H / 1D 自 2024-01-01、5m / 15m 自 2026-01-01（BTC、ETH）。可自行指定回補區間；資料量會直接影響模型可靠度 |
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
