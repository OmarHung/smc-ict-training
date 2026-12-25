# Development Roadmap

> 本文件記錄**實際進度**。狀態欄只有在「程式碼完成 + 測試通過 + 實際執行驗證過」之後才會標示為 ✅。
> 尚未動工的項目一律標示 ⬜，不會把規劃寫成已完成。

最後更新：2026-12-26（Phase 1 完成並驗證）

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
| 市場資料收集（OKX adapter、回補、增量同步、品質檢查） | 無 | ⬜ Phase 2 |
| SMC / ICT 規則引擎、多時間框架分析 | 無 | ⬜ Phase 3 |
| Setup 偵測、特徵工程、標籤、資料集 | 無 | ⬜ Phase 4 |
| ML 訓練、評估、SHAP、MLflow、Model Registry | 無 | ⬜ Phase 5 |
| Event-driven 回測、績效分析、基準比較 | 無 | ⬜ Phase 6 |
| Paper Trading、決策引擎、風險引擎 | 無 | ⬜ Phase 7 |
| 持續學習、漂移偵測、重新訓練、Rollback | 無 | ⬜ Phase 8 |

### 開發環境實測結果（2026-12-25）

- macOS (Apple Silicon)、Docker 29 + Compose v5、Python 3.12（uv 管理）、Node 24 + pnpm 10。
- 本機 5432 已被既有 PostgreSQL 占用 → Compose 對外連接埠預設改為 **5433**（Postgres）、**6380**（Redis），且只綁定 `127.0.0.1`。
- OKX 公開市場資料 API 可直接連線（不需要 API Key），已實際取得 `BTC-USDT-SWAP` 合約規格。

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

### Phase 2 — Market Data Engine ⬜

- Provider Interface（`MarketDataProvider`）與能力宣告（哪些資料類型實際可取得）
- OKX adapter：K 線（歷史 + 近期）、合約規格、Funding Rate、Open Interest、Order Book、Ticker
- Rate limit 管理、重試與斷線恢復
- 歷史回補、增量同步、同步進度追蹤（`data_sync_jobs`）
- 資料驗證：重複、缺漏、排序、OHLC 合理性、未收盤 K 線區分
- 資料品質報告（`data_quality_reports`）
- CSV / Parquet 匯入
- API：`/market/candles`、`/market/symbols`、`/market/sync`、`/market/sync-jobs`
- 前端：資料收集狀態、K 線圖

**驗收標準**：可以指定交易標的及日期區間，下載、儲存及查詢歷史 K 線。

### Phase 3 — SMC / ICT Rule Engine ⬜

- Swing（可設定左右根數、區分未確認 / 已確認）、HH/HL/LH/LL
- BOS / CHoCH / MSS（各自獨立定義、可設定突破確認方式）、Internal / External Structure
- Displacement、FVG、Order Block / Breaker、Liquidity（BSL/SSL、EQH/EQL、PDH/PDL…）與 Sweep
- Premium / Discount / OTE、Sessions / Kill Zones（時區與夏令時間）
- 多時間框架對齊（低週期只能看到已收盤的高週期 K 線）
- 以合成 K 線建立可預期結果的測試、資料洩漏測試
- 分析結果寫入資料庫、API、前端圖表標記

**驗收標準**：使用已知的合成 K 線案例可以產生預期的結構分析結果，並可繪製在前端圖表。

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
| 歷史資料範圍 | 建議決定 | Phase 2 完成後可自行指定回補區間；資料量會直接影響模型可靠度 |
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
