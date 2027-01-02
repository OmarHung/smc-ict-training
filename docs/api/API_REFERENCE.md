# API Reference

> 只列出**已實作**的 endpoint。完整且永遠與程式碼同步的規格，請以執行中服務的 OpenAPI 為準：
>
> - Swagger UI：`http://127.0.0.1:8000/docs`
> - OpenAPI JSON：`http://127.0.0.1:8000/openapi.json`

最後更新：2026-12-26（Phase 7）

---

## 1. 共通規則

### 回應格式

所有 `/api/v1/*` endpoint 都回傳相同的 envelope：

```json
{
  "success": true,
  "data": {},
  "error": null,
  "meta": null
}
```

失敗時：

```json
{
  "success": false,
  "data": null,
  "error": { "code": "NOT_FOUND", "message": "找不到資源", "details": null },
  "meta": null
}
```

錯誤訊息常會引用呼叫端送來的內容。引用時過長的部分只留開頭並註明原本的長度
（`message` 最多 2,000 個字元，`details` 裡每一段文字最多 200 個字元），
無法編成 UTF-8 的字元（不成對的 Unicode 代理字元）以 `?` 取代——回應不會跟著輸入變大，也不會因此送不出去。

### 錯誤代碼

| HTTP | `error.code` | 說明 |
|---|---|---|
| 400 | `HTTP_400` | 請求內容無法解析（例如巢狀深到 JSON 解析器無法處理） |
| 400 | `INVALID_HOST` | 請求的 `Host` 標頭不在允許的清單裡（`ALLOWED_HOSTS`，預設 `localhost`、`127.0.0.1`、`backend`）。所有路徑都適用，包含 `/health` 與 `/metrics` |
| 401 | `UNAUTHORIZED` | 缺少或無效的 `X-API-Key` |
| 404 | `NOT_FOUND` / `HTTP_404` | 資源或路由不存在 |
| 409 | `RUN_NOT_READY` | 指定的分析尚未完成或已失敗，沒有可用的結果 |
| 409 | `RUN_ALREADY_SUCCEEDED` | 要重新執行的分析已經完成 |
| 409 | `DATASET_NOT_READY` | 指定的資料集版本尚未建好或已失敗，沒有可用的內容 |
| 409 | `DATASET_ALREADY_BUILT` | 要重新執行的資料集版本已經建好 |
| 409 | `TRAINING_ALREADY_SUCCEEDED` | 要重新執行的訓練工作已經完成，模型已登錄 |
| 409 | `MODEL_GATES_FAILED` | 模型沒有通過啟用檢查。`details` 為 `{"checks": [{"name", "passed", "detail"}, ...]}`（每一項檢查的結果） |
| 409 | `MODEL_COMPARISON_REQUIRED` | 同一種模型已經有使用中的，要先和它比較並通過才能替換；或這個模型曾經被換回 |
| 409 | `MODEL_CHALLENGE_CONFLICT` | 現在不能建立或重新執行這個比較（新行情不夠、已經比較過、設定不同……） |
| 409 | `NO_PREVIOUS_MODEL` | 使用中的模型啟用時沒有換下任何模型，沒有可以回復的對象 |
| 409 | `MODEL_ALREADY_ACTIVE` / `MODEL_NOT_ACTIVE` | 要啟用的模型已經是使用中 / 要停用的模型不是使用中 |
| 409 | `BACKTEST_NOT_READY` | 指定的回測尚未完成或已失敗，沒有可用的結果 |
| 409 | `BACKTEST_ALREADY_SUCCEEDED` | 要重新執行的回測已經完成 |
| 409 | `LLM_NOT_CONFIGURED` | 要建立 LLM 審查，但沒有設定 `LLM_PROVIDER` |
| 409 | `REVIEW_ALREADY_SUCCEEDED` | 要接著做的 LLM 審查已經完成 |
| 409 | `REVIEWS_NOT_COMPARABLE` | 要比較的審查還沒完成、重複，或設定、行情資料的版本不同 |
| 409 | `EVALUATION_ALREADY_SUCCEEDED` | 要接著做的 LLM 評估已經完成 |
| 429 | `EVALUATION_IN_PROGRESS` | 已經有一份 LLM 評估在進行（同時只能有一份） |
| 409 | `OBSERVATION_CONFLICT` | 旁觀不能這樣操作（帳戶不在進行中、已經有旁觀、已經停止…），`message` 說明原因 |
| 409 | `REVIEW_IS_OBSERVATION` | 對旁觀使用了一般審查的 retry；請改用 `/agents/observations` |
| 409 | `KNOWLEDGE_REJECTED` | 知識來源不能這樣操作（同一版本已匯入、已撤回、不是等待審核…），`message` 說明原因 |
| 422 | `REVIEW_SET_NOT_FOUND` / `REVIEW_SET_NOT_USABLE` | 回測引用的審查不存在 / 還沒完成，或是針對另一份設定做的 |
| 409 | `REFLECTION_CONFLICT` | 這個案例已經有進行中的反思，或反思目前的狀態不能做這個動作 |
| 429 | `TOO_MANY_ACTIVE_REFLECTIONS` | 等待中與執行中的反思達到上限（`REFLECTION_MAX_ACTIVE_JOBS`） |
| 429 | `TOO_MANY_ACTIVE_REVIEWS` | 等待中與執行中的審查達到上限（`REVIEW_MAX_ACTIVE_JOBS`） |
| 409 | `MARKET_DATA_NOT_READY` | 開始模擬交易時，商品沒有合約規格，或某個要用到的時間框架完全沒有已收盤的 K 線（請先同步市場資料） |
| 409 | `PAPER_SESSION_ALREADY_RUNNING` | 同名的模擬交易還在進行中 |
| 409 | `PAPER_SESSION_NOT_ACTIVE` | 要停止的模擬交易已經結束 |
| 409 | `PAPER_SESSION_AMBIGUOUS` | 停止時沒有指定 `session_id`，而進行中的模擬交易不只一個 |
| 413 | `HTTP_413` | 請求內容超過 1,000,000 bytes。有 `Content-Length` 時不讀內容就拒絕 |
| 422 | `VALIDATION_ERROR` | 參數驗證失敗。請求欄位的錯誤：`details` 是欄位錯誤清單（最多列 50 個，其餘以最後一筆 `type: "truncated"` 說明還有幾個）；規則設定、Setup 定義、資料集配方**內容**的錯誤：`message` 指出是哪個參數，`details` 是 `null` |
| 422 | `NO_CANDLES` | 要分析（或建置資料集）的範圍內沒有已收盤的 K 線 |
| 422 | `TOO_MANY_BARS` | 要讀取的 K 線超過單次的上限（`ANALYSIS_MAX_BARS` / `DATASET_MAX_BARS`） |
| 422 | `EXPORT_TOO_LARGE` | 要匯出的樣本超過單次匯出的上限（50,000 筆） |
| 422 | `DATASET_NOT_USABLE` | 資料集版本不能用來訓練（品質檢查是 `fail`，或沒有內容檢查碼 / 特徵清單） |
| 422 | `ALGORITHM_UNAVAILABLE` | 這個環境沒有安裝該演算法需要的套件 |
| 422 | `SYMBOL_NOT_FOUND` | 回測或模擬交易設定裡的商品不存在 |
| 422 | `MODEL_NOT_FOUND` / `MODEL_NOT_USABLE` | 回測或模擬交易設定裡的模型不存在 / 不能用在這份設定上（見第 7 節） |
| 429 | `RATE_LIMITED` | 超過速率限制（預設每個來源每分鐘 600 次，`RATE_LIMIT_PER_MINUTE` 可調） |
| 429 | `TOO_MANY_ACTIVE_BACKTESTS` | 等待中與執行中的回測已經達到上限（預設 20 個，`BACKTEST_MAX_ACTIVE_JOBS` 可調） |
| 429 | `TOO_MANY_PAPER_SESSIONS` | 進行中的模擬交易已經達到上限（預設 3 個，`PAPER_MAX_RUNNING_SESSIONS` 可調） |
| 429 | `EXPORT_BUSY` | 已經有 2 個資料集匯出正在進行（從開始產生到檔案送完為止），請稍後再試 |
| 500 | `INTERNAL_ERROR` | 未預期的錯誤；細節只寫入伺服器日誌 |
| 503 | `ADMIN_KEY_NOT_CONFIGURED` | 伺服器未設定 `ADMIN_API_KEY`，寫入類操作一律停用 |
| 503 | `DISPATCH_FAILED` | 背景工作無法排入佇列（Redis 或 worker 異常）；沒送出的工作會被標記為 `failed`，不會假裝已排入。`details` 為 `{"dispatched": [...], "not_dispatched": [...]}`（工作的 id） |

### 權限

- 讀取（GET）不需要金鑰。
- 寫入類與高風險操作需要標頭 `X-API-Key: <ADMIN_API_KEY>`。
- 透過前端操作時，金鑰由 Next.js server-side proxy 附加，瀏覽器不會取得金鑰。

目前需要金鑰的 endpoint：`POST /api/v1/market/sync`、`POST /api/v1/analysis/run`、
`POST /api/v1/analysis/runs/{run_id}/retry`、`POST /api/v1/datasets/build`、
`POST /api/v1/datasets/{version_id}/retry`、`POST /api/v1/training/jobs`、
`POST /api/v1/training/jobs/{job_id}/retry`、`POST /api/v1/models/{model_id}/activate`、
`POST /api/v1/models/{model_id}/deactivate`、`POST /api/v1/backtests`、
`POST /api/v1/backtests/{job_id}/retry`、`POST /api/v1/paper-trading/start`、
`POST /api/v1/paper-trading/stop`、`POST /api/v1/agents/review-sets`、
`POST /api/v1/agents/review-sets/{id}/retry`、`POST /api/v1/agents/evaluations`、
`POST /api/v1/agents/evaluations/{id}/retry`、`POST /api/v1/agents/observations`、
`POST /api/v1/agents/observations/{id}/stop`、`…/resume`、`POST /api/v1/knowledge/sources`、
`POST /api/v1/knowledge/sources/{id}/approve`、`POST /api/v1/knowledge/sources/{id}/revoke`、
`POST /api/v1/memory/episodes/{id}/reflections`、
`POST /api/v1/memory/reflections/{id}/retry`、`…/approve`、`…/reject`、`…/revoke`、
`POST /api/v1/monitoring/alerts/{id}/acknowledge`、`POST /api/v1/monitoring/test-notification`、
`POST /api/v1/research/…`（登記、重試、打開封存資料）。**被接受**的呼叫都會寫入一筆稽核紀錄（`audit_logs`）；
因為啟用檢查沒有通過而被拒絕的模型啟用（409 `MODEL_GATES_FAILED`）也會留下紀錄。
其他被拒絕的請求（401、404、422，以及 409 `MODEL_ALREADY_ACTIVE`、`MODEL_NOT_ACTIVE`、
`TRAINING_ALREADY_SUCCEEDED`）沒有改變任何狀態，不寫稽核紀錄。

### 名稱的格式

查詢字串與請求欄位裡的 `symbol` 與 `exchange` 只接受下列字元，其他一律回 422：

| 參數 | 允許的內容 | 長度 |
|---|---|---|
| `symbol` | 英數字開頭，之後可以有英數字與 `.` `_` `:` `/` `-` | 1–64 |
| `exchange` | 英數字開頭，之後可以有英數字與 `_` `-`；不分大小寫（`OKX` 與 `okx` 相同） | 1–32 |

**資料集配方（`recipe`）裡比較嚴格**：`symbols` 只接受英數字與 `.` `_` `-`（不收 `:` 與 `/`），
`exchange` 只接受小寫。配方會原樣存下來並參與識別碼的計算，所以不做大小寫轉換。

### 內容的限制

- 請求內容最多 1,000,000 bytes（413 `HTTP_413`）。
- 規則設定、Setup 定義、資料集配方：物件與清單最多套 16 層，字串最多 256 個字元，
  不可以含有 NUL 字元（`\u0000`）或不成對的 Unicode 代理字元——超過或含有時回 422。

### 時間與時間框架

- 回應裡的時間都是 UTC 的 ISO-8601 字串，結尾是 `Z`。例外：資料集版本的 `recipe.start` / `recipe.end`
  與 `source_data` 裡的時間是存下來的原始內容，寫成 `+00:00`（同一個時刻，只是寫法不同）。
- **傳入的時間必須帶時區**（例如 `2026-12-01T00:00:00Z` 或 `…+08:00`）；沒有時區的時間會被拒絕（422），系統不會自行假設時區。
- **傳入的時間必須介於 2000 年與 2100 年之間**（不含 2100 年），所有 endpoint 的時間參數與資料集配方的
  `start` / `end` 都一樣；超出時回 422。
- 區間一律是左閉右開 `[start, end)`，比對的是 K 線的**開盤時間**。
- 時間框架代碼：`1m`、`5m`、`15m`、`1H`、`4H`、`1D`（`1h` / `4h` / `1d` 也接受；`1M` 會被拒絕以免與月線混淆）。`1D` 以 UTC 00:00 為界。

---

## 2. System

### `GET /health` — Liveness

只確認 API 行程存活，不檢查任何外部依賴。供容器 healthcheck 使用。**不使用 envelope。**

```bash
curl http://127.0.0.1:8000/health
```

```json
{ "status": "ok", "version": "0.1.0" }
```

### `GET /api/v1/health` — Readiness

實際連線檢查資料庫、migration 版本、Redis 與 Celery worker。

| 整體 `status` | 條件 | HTTP |
|---|---|---|
| `ok` | 所有元件正常 | 200 |
| `degraded` | 資料庫正常，但其他元件異常 | 200 |
| `down` | 資料庫無法連線 | 503 |

```bash
curl http://127.0.0.1:8000/api/v1/health
```

```json
{
  "success": true,
  "data": {
    "status": "ok",
    "version": "0.1.0",
    "environment": "development",
    "timestamp": "2026-12-25T15:28:54.873952Z",
    "components": {
      "database":   { "status": "ok", "detail": "PostgreSQL 16.16", "latency_ms": 7.16 },
      "migrations": { "status": "ok", "detail": "revision 0001 (head)", "latency_ms": null },
      "redis":      { "status": "ok", "detail": "PONG", "latency_ms": 1.59 },
      "worker":     { "status": "ok", "detail": "Celery worker 有回應", "latency_ms": 39.16 }
    }
  },
  "error": null,
  "meta": null
}
```

元件異常時的 `detail` 只描述錯誤類別，不包含連線字串或內部例外訊息。

### `GET /api/v1/system/info` — 系統資訊

回傳目前的設定摘要與各模組的**實際實作狀態**（`available` / `in_progress` / `planned`）。

```bash
curl http://127.0.0.1:8000/api/v1/system/info
```

```json
{
  "success": true,
  "data": {
    "app_name": "SMC / ICT AI Trading Research Platform",
    "version": "0.1.0",
    "environment": "development",
    "live_trading_enabled": false,
    "default_exchange": "okx",
    "default_symbols": ["BTC-USDT-SWAP", "ETH-USDT-SWAP"],
    "default_timeframes": ["1m", "5m", "15m", "1H", "4H", "1D"],
    "modules": [
      { "key": "foundation", "name": "Project Foundation", "phase": 1, "status": "available" },
      { "key": "market_data", "name": "Market Data Engine", "phase": 2, "status": "planned" }
    ]
  },
  "error": null,
  "meta": null
}
```

### `GET /metrics` — Prometheus 指標

Prometheus 文字格式，不在 OpenAPI 中。目前提供：

- `smc_http_requests_total{method, route, status}`
- `smc_http_request_duration_seconds{method, route}`

---

## 3. Market Data

資料流程：`POST /market/sync` 建立工作 → worker 在背景下載並寫入 → 以 `/market/sync-jobs` 追蹤進度 →
完成後以 `/market/quality-reports` 檢查品質、以 `/market/candles` 查詢。

### `GET /api/v1/market/symbols` — 交易標的與合約規格

| 參數 | 說明 |
|---|---|
| `exchange` | 選填；省略時列出所有交易所的標的 |

合約規格欄位在同步（`data_types` 含 `instrument`）之前都是 `null`；系統不會自行填入任何規格數值。

```json
{
  "success": true,
  "data": [
    {
      "exchange": "okx",
      "symbol": "BTC-USDT-SWAP",
      "market_type": "swap",
      "base_asset": "BTC",
      "quote_asset": "USDT",
      "settle_asset": "USDT",
      "contract_value": 0.01,
      "contract_value_currency": "BTC",
      "contract_multiplier": 1.0,
      "tick_size": 0.1,
      "lot_size": 0.01,
      "min_order_size": 0.01,
      "max_leverage": 100.0,
      "listed_at": "2019-11-12T11:16:48Z",
      "spec_synced_at": "2026-12-25T15:50:56.830443Z",
      "is_active": true
    }
  ],
  "error": null,
  "meta": null
}
```

### `GET /api/v1/market/candles` — 查詢 K 線

| 參數 | 必填 | 說明 |
|---|---|---|
| `symbol` | ✔ | 例如 `BTC-USDT-SWAP` |
| `timeframe` | ✔ | 見上方時間框架代碼 |
| `exchange` | | 省略時使用預設交易所 |
| `start` | | 開盤時間 ≥ `start`（需帶時區） |
| `end` | | 開盤時間 < `end`（需帶時區） |
| `limit` | | 1–5000，預設 500 |
| `include_unclosed` | | 預設 `false`：**只回傳已收盤的 K 線** |

- 結果由舊到新排序。區間內的 K 線超過 `limit` 時，回傳的是**最新的** `limit` 根；要取更早的資料，把 `end` 設為目前最舊那根的 `open_time` 再查一次。
- `volume` 是 base asset 數量（例如 BTC）；`quote_volume` 是計價幣成交額。
- `include_unclosed=true` 只供畫面顯示「正在形成的那一根」；任何分析都不應該使用未收盤的 K 線。

```
GET /api/v1/market/candles?symbol=BTC-USDT-SWAP&timeframe=4H&start=2026-12-01T00:00:00Z&end=2026-12-01T08:00:00Z
```

```json
{
  "success": true,
  "data": [
    {
      "open_time": "2026-12-01T00:00:00Z",
      "close_time": "2026-12-01T04:00:00Z",
      "open": 59581.5,
      "high": 60596.7,
      "low": 59233.3,
      "close": 60535.4,
      "volume": 23772.4077,
      "quote_volume": 1426361562.01963,
      "is_closed": true
    },
    {
      "open_time": "2026-12-01T04:00:00Z",
      "close_time": "2026-12-01T08:00:00Z",
      "open": 60535.4,
      "high": 60740.4,
      "low": 60211.0,
      "close": 60676.1,
      "volume": 14518.5936,
      "quote_volume": 878380870.04873,
      "is_closed": true
    }
  ],
  "error": null,
  "meta": { "count": 2, "symbol": "BTC-USDT-SWAP", "timeframe": "4H", "exchange": "okx" }
}
```

錯誤：標的不存在 → 404 `NOT_FOUND`；時間框架不支援 → 422 `VALIDATION_ERROR`。

### `POST /api/v1/market/sync` — 建立資料同步工作 🔒

需要 `X-API-Key`。立即回傳 **202** 與建立的工作清單；實際下載在 worker 內進行。
每個「標的 × 資料類型（× 時間框架）」會產生一個獨立的工作。

| 欄位 | 必填 | 說明 |
|---|---|---|
| `symbols` | ✔ | 1–20 個標的；必須已存在於 `/market/symbols` |
| `timeframes` | 視情況 | `data_types` 含 `candles` 時必填；最多 6 個 |
| `data_types` | | `candles` / `instrument` / `funding_rate` / `open_interest` / `order_book`；預設 `["instrument", "candles"]`；最多 5 個 |
| `mode` | | `backfill`（預設）或 `incremental` |
| `start` | 視情況 | `backfill` 必填（需帶時區，不可晚於現在）；`incremental` **不可以**帶 |
| `end` | | 省略時為「現在」；必須晚於 `start` |
| `exchange` | | 省略時使用預設交易所 |

`symbols`、`timeframes`、`data_types` 中重複的項目會被去除（`1H` 與 `1h` 視為相同），
所以建立的工作數以回應的 `data` 為準。

兩種模式：

| 模式 | 行為 |
|---|---|
| `backfill` | 下載 `[start, end)` 的歷史資料。由新到舊翻頁；中斷後重跑會從進度游標繼續。`start` 早於上市日時，會在沒有更早的資料時自然結束 |
| `incremental` | 從資料庫中最後一根**已收盤**的 K 線接續到現在（順便把先前未收盤的那一根更新成最終值）。若更早之前還有尚未確認為已收盤的 K 線，會從最早的那一根開始重新確認。資料庫完全沒有資料時，往回抓 500 根。起點由系統決定，所以不接受 `start` |

`instrument`、`open_interest`、`order_book` 沒有時間區間，固定以 `snapshot` 模式抓一次。

```bash
curl -X POST http://127.0.0.1:8000/api/v1/market/sync \
  -H "X-API-Key: $ADMIN_API_KEY" -H "Content-Type: application/json" \
  -d '{
        "symbols": ["BTC-USDT-SWAP", "ETH-USDT-SWAP"],
        "timeframes": ["15m", "1H", "4H", "1D"],
        "mode": "backfill",
        "start": "2024-01-01T00:00:00Z"
      }'
```

回應的 `data` 是工作清單，欄位與 `/market/sync-jobs` 相同（此時 `status` 為 `pending`）。

錯誤：

| 情況 | 回應 |
|---|---|
| 缺少或錯誤的金鑰 | 401 `UNAUTHORIZED` |
| `backfill` 沒有 `start`、`incremental` 帶了 `start`、`start` 晚於現在、時間沒有時區、`end` ≤ `start`、時間框架不支援、清單超過上限、`mode` 不是 `backfill` / `incremental`、有不認得的欄位 | 422 `VALIDATION_ERROR` |
| 標的或交易所不存在 | 404 `NOT_FOUND`（不會建立任何工作） |
| 無法排入背景佇列 | 503 `DISPATCH_FAILED`。第一個工作派送失敗後不再嘗試其餘的工作：尚未派送的工作全部標記為 `failed`（`error_message` 為「無法派送到背景工作佇列」），在此之前已派送成功的工作不受影響 |

### `GET /api/v1/market/sync-jobs` — 同步工作清單

| 參數 | 說明 |
|---|---|
| `status` | 選填：`pending` / `running` / `succeeded` / `failed`（只接受這四個值，其他回 422） |
| `symbol` | 選填 |
| `limit` | 1–200，預設 50；由新到舊 |

```json
{
  "success": true,
  "data": [
    {
      "id": "c06406bb-69ab-43cf-aa6a-b04f74d37aab",
      "exchange": "okx",
      "symbol": "BTC-USDT-SWAP",
      "data_type": "candles",
      "timeframe": "1H",
      "mode": "incremental",
      "status": "succeeded",
      "range_start": "2026-12-25T14:00:00Z",
      "range_end": "2026-12-25T16:07:43.929966Z",
      "progress_cursor": "2026-12-25T16:07:43.929966Z",
      "rows_fetched": 3,
      "rows_inserted": 1,
      "rows_updated": 1,
      "rows_rejected": 0,
      "attempts": 1,
      "error_message": null,
      "created_at": "2026-12-25T16:07:43.818912Z",
      "started_at": "2026-12-25T16:07:43.929966Z",
      "finished_at": "2026-12-25T16:07:43.929966Z"
    }
  ],
  "error": null,
  "meta": null
}
```

| 欄位 | 說明 |
|---|---|
| `mode` | `backfill` / `incremental` / `snapshot` / `import`（`import` 只由檔案匯入工具建立） |
| `rows_fetched` | 從來源取得的筆數 |
| `rows_inserted` | 新增的筆數 |
| `rows_updated` | 被更新的筆數（先前未收盤的 K 線） |
| `rows_rejected` | 因不合理而被拒絕的筆數（明細在品質報告的 `issues`） |
| `attempts` | 執行次數；資料來源暫時無法使用時 worker 會自動重試（最多 5 次，間隔 30 秒起倍增） |
| `error_message` | 失敗原因。資料來源的錯誤會保留訊息（例如 `ProviderRequestError: OKX code 51001：…`）；非預期的錯誤只顯示例外類別（例如 `DataError：內部錯誤，詳細內容請查看 worker 日誌`），細節只寫在 worker 日誌，不會出現在 API 回應 |

同一個工作同時只會有一個 worker 執行：佇列重複投遞時，後到的那一次會直接略過。

### `GET /api/v1/market/sync-jobs/{job_id}` — 單一工作

回傳單一工作（欄位同上）。不存在 → 404 `NOT_FOUND`。

### `GET /api/v1/market/coverage` — 已收集的 K 線範圍

每個「標的 × 時間框架」一列。`total_rows - closed_rows` 是尚未收盤的 K 線數（正常情況為 0 或 1）。

```json
{
  "success": true,
  "data": [
    {
      "exchange": "okx",
      "symbol": "BTC-USDT-SWAP",
      "timeframe": "15m",
      "first_open_time": "2026-01-01T00:00:00Z",
      "last_open_time": "2026-12-25T15:45:00Z",
      "total_rows": 34432,
      "closed_rows": 34431
    }
  ],
  "error": null,
  "meta": null
}
```

這個 endpoint 只回報「範圍與筆數」，**不代表範圍內沒有缺漏**；是否完整要看品質報告。
結果在伺服器端快取 15 秒，同步完成後最多 15 秒才會反映新的數字。

### `GET /api/v1/market/quality-reports` — 資料品質報告

| 參數 | 說明 |
|---|---|
| `symbol`、`timeframe` | 選填 |
| `limit` | 1–200，預設 50；由新到舊 |

```json
{
  "success": true,
  "data": [
    {
      "id": 21,
      "exchange": "okx",
      "symbol": "BTC-USDT-SWAP",
      "data_type": "candles",
      "timeframe": "1H",
      "sync_job_id": "c06406bb-69ab-43cf-aa6a-b04f74d37aab",
      "range_start": "2026-12-25T14:00:00Z",
      "range_end": "2026-12-25T16:07:43.929966Z",
      "checked_at": "2026-12-25T16:07:44.160997Z",
      "status": "pass",
      "total_rows": 3,
      "expected_rows": 3,
      "missing_count": 0,
      "duplicate_count": 0,
      "invalid_count": 0,
      "unclosed_count": 1,
      "gaps": [],
      "issues": []
    }
  ],
  "error": null,
  "meta": null
}
```

| `status` | 意義 |
|---|---|
| `pass` | 區間內的 K 線完整，來源資料沒有重複或不合理的資料 |
| `warn` | 有缺漏（`gaps`：`[{"start", "end", "missing"}]`）、來源資料有重複，或有收盤時間已過卻仍未確認為已收盤的 K 線（`issues` 中的 `stale_unclosed`） |
| `fail` | 有被拒絕的資料（`issues`：`[{"open_time" 或 "row", "code", "message"}]`） |

`issues[].code`：

| code | 意義 | 報告狀態 |
|---|---|---|
| `non_finite`、`non_positive_price`、`high_below_body`、`low_above_body`、`negative_volume`、`misaligned_time` | K 線本身不合理，已被拒絕、沒有存入 | `fail` |
| `out_of_range` | 數值超出可儲存的範圍（≥ 10^18），已被拒絕 | `fail` |
| `unparsable_row` | 檔案中無法解析的資料列（僅檔案匯入） | `fail` |
| `stale_unclosed` | K 線已存入，但收盤時間已過仍未確認為已收盤；下一次增量同步會重新確認 | `warn` |

`negative_volume` 也涵蓋合約張數、quote 成交量與成交筆數為負值的情況。`issues` 最多列出 50 筆。

### `GET /api/v1/market/capabilities` — 資料來源實際支援的資料類型

| 參數 | 說明 |
|---|---|
| `exchange` | 選填；省略時使用預設交易所 |

資料來源不提供、或 adapter 尚未實作的資料類型會明確標示 `supported: false`，系統不會以假資料代替。
OKX adapter 目前的狀態：

| `capability` | 支援 | 說明 |
|---|---|---|
| `candles` | ✔ | 單次最多 300 根；1D 為 UTC 00:00 對齊；不提供成交筆數 |
| `instruments` | ✔ | 合約面值、Tick Size、最小下單量、最大槓桿 |
| `funding_rate` | ✔ | OKX 只保留最近約 3 個月的歷史 |
| `open_interest` | ✔ | 目前快照 |
| `open_interest_history` | ✔ | adapter 可取得，但**尚未接到同步流程**；保留期間依週期而異，不提供 1m |
| `order_book` | ✔ | 僅即時快照，沒有歷史資料 |
| `ticker` | ✔ | 僅即時快照（含 Bid / Ask）；adapter 可取得，但**尚未接到同步流程** |
| `liquidations` | ✘ | adapter 尚未實作 |
| `long_short_ratio` | ✘ | adapter 尚未實作 |

### 檔案匯入與匯出（命令列，不是 HTTP API）

CSV / Parquet（含 TradingView 匯出）的匯入與匯出目前只提供命令列工具，沒有上傳檔案的 HTTP endpoint。
用法見 [`docs/operations/DEPLOYMENT.md`](../operations/DEPLOYMENT.md) 的「匯入與匯出 K 線檔案」。

---

## 4. Analysis（SMC / ICT 規則引擎）

規則的定義與參數見 [`docs/concepts/SMC_RULES.md`](../concepts/SMC_RULES.md)。這裡只說明 API 的用法。

**運作方式：**

- 一次**分析**（run）是「一個標的 × 一個時間框架 × 一段時間範圍 × 一份規則設定」的完整結果。
  建立後由 worker 在背景執行，完成後內容不再變動。
- 分析只讀資料庫裡**已收盤**的 K 線，而且一律從範圍內的第一根開始（冷啟動）。
  不會自動下載資料，請先用 `/market/sync` 同步。
- 資料更新後要看新的結果，就再建立一次分析。結果查詢預設讀取「最新完成」的那一次，舊的分析仍然保留。
- 沒有完成的分析（失敗、或卡在等待 / 執行中）可以用 `POST /analysis/runs/{run_id}/retry` 再執行一次。
  目前**沒有**刪除分析的 API。
- 單次分析有時間上限（`ANALYSIS_TIME_LIMIT_SECONDS`，預設 1800 秒）。超過時會停止並標記為 `failed`，
  不留下任何結果。
- 分析超過時間上限 60 秒仍沒有自行停止時（例如卡在等資料庫），worker 會中止它並標記為 `failed`；
  那時資料庫連線可能還卡在查詢裡，worker 會丟棄那條連線，再用新的連線寫入失敗的狀態。
- worker 在分析途中被強制結束時，那次分析會停在 `running`。worker **下次啟動時**會把這類分析標記為
  `failed`（`error_message` 說明是執行中斷），之後可以重新執行。在 worker 重啟**之前**就按了 retry 也可以：
  沒有人在執行的 `running` 會直接改回 `pending`，重啟後由排隊中的訊息執行，不會先被標成失敗。
  只有執行分析的子行程被結束（例如超過硬性時間上限）而 worker 本身沒有重啟時，不會自動標記；這時直接用 retry。
- 已經結束的分析（成功或失敗）不會因為佇列裡多一則訊息就重跑；失敗的分析只有在 retry 之後才會再執行一次。

### `POST /api/v1/analysis/run` — 建立分析 🔒

需要 `X-API-Key`。立即回傳 **202** 與建立的分析清單（每個時間框架一筆，`status` 為 `pending`）。

| 欄位 | 必填 | 說明 |
|---|---|---|
| `symbol` | ✔ | 標的代碼；必須已存在於 `/market/symbols` |
| `timeframes` | ✔ | 1–6 個時間框架；重複的會被去除 |
| `start` | | 只分析開盤時間 ≥ `start` 的 K 線；省略表示從最早的資料開始 |
| `end` | | 只分析開盤時間 < `end` 的 K 線；省略表示到最新的已收盤 K 線 |
| `config` | | 規則設定。只需要列出想改的參數，其餘使用預設值；結構見 SMC_RULES.md 第 11 節 |
| `exchange` | | 省略時使用預設交易所 |

不在上表的欄位一律回 422（例如把 `timeframes` 拼成 `timeframe`），不會被默默忽略。
`start` / `end` 的年份必須在 2000–2100 之間。

`config` 的型別必須完全符合：整數參數不接受字串、布林或帶小數的數字，布林參數不接受 0 / 1，
數值必須是有限的數字並且在允許的範圍內（見 SMC_RULES.md 第 11 節）。

```bash
curl -X POST http://127.0.0.1:8000/api/v1/analysis/run \
  -H "X-API-Key: $ADMIN_API_KEY" -H "Content-Type: application/json" \
  -d '{
        "symbol": "BTC-USDT-SWAP",
        "timeframes": ["15m", "1H", "4H", "1D"],
        "config": { "swing": { "external_left": 8, "external_right": 8 } }
      }'
```

錯誤：

| 情況 | 回應 |
|---|---|
| 缺少或錯誤的金鑰 | 401 `UNAUTHORIZED` |
| 標的或交易所不存在 | 404 `NOT_FOUND` |
| 時間沒有時區、`end` ≤ `start`、年份超出範圍、時間框架不支援、有不認得的欄位、名稱含不允許的字元 | 422 `VALIDATION_ERROR` |
| `config` 有不認得的參數、型別錯誤、超出範圍、不是有限的數值、內容過大、規則版本不符 | 422 `VALIDATION_ERROR`（訊息指出是哪個參數） |
| 某個時間框架在範圍內沒有已收盤的 K 線 | 422 `NO_CANDLES`（不會建立任何分析） |
| 某個時間框架的 K 線超過上限（預設 300,000 根） | 422 `TOO_MANY_BARS`（不會建立任何分析） |
| 無法排入背景佇列 | 503 `DISPATCH_FAILED`；沒送出的分析標記為 `failed`，`details` 列出哪些已送出、哪些沒有。之後可以用 retry 重新執行 |

### `POST /api/v1/analysis/runs/{run_id}/retry` — 重新執行沒有完成的分析 🔒

需要 `X-API-Key`。回傳 **202** 與這次分析目前的內容（格式與清單的單筆相同）。沒有請求內容。

| 分析目前的狀態 | 結果 |
|---|---|
| `failed` | 改回 `pending`、清除 `error_message` 與 `finished_at`，重新交給 worker |
| `running`，但沒有 worker 在執行它（worker 中斷後還沒重啟，或子行程被強制結束） | 改回 `pending` 再交給 worker；稽核紀錄的 `detail` 多一個 `"abandoned": true`。有沒有人在執行，是看那個分析的 advisory lock 有沒有被持有 |
| `pending`，或確實還在執行的 `running` | 只重新派送，狀態不變（用在訊息遺失的情況）。還在執行時，這次派送會被 worker 略過，不會重複執行；多按幾次只是多送幾則訊息，分析結束之後剩下的訊息都會被略過 |
| `succeeded` | 409 `RUN_ALREADY_SUCCEEDED`。要改用別的設定或範圍，請建立新的分析 |

重新執行用的是**原本的設定與範圍**，讀的是**當下**資料庫裡的 K 線；`attempts` 會加 1。

```bash
curl -X POST http://127.0.0.1:8000/api/v1/analysis/runs/$RUN_ID/retry -H "X-API-Key: $ADMIN_API_KEY"
```

其他錯誤：401（金鑰）、404（分析不存在）、503 `DISPATCH_FAILED`（佇列連不上；分析會回到 `failed`）。

### `GET /api/v1/analysis/runs` — 分析紀錄清單

由新到舊排列。

| 參數 | 說明 |
|---|---|
| `symbol` | 選填 |
| `timeframe` | 選填 |
| `status` | 選填：`pending` / `running` / `succeeded` / `failed` |
| `limit` | 1–200，預設 50 |

```bash
curl "http://127.0.0.1:8000/api/v1/analysis/runs?symbol=BTC-USDT-SWAP&timeframe=1H&limit=1"
```

```json
{
  "id": "34b1cd0f-3909-4223-bbe2-a7cbe244be8c",
  "exchange": "okx",
  "symbol": "BTC-USDT-SWAP",
  "timeframe": "1H",
  "status": "succeeded",
  "range_start": null,
  "range_end": null,
  "rule_version": "1.0.0",
  "config_fingerprint": "bfbaba9f9b826d9e",
  "bars_processed": 26152,
  "first_bar_time": "2024-01-01T00:00:00Z",
  "last_bar_time": "2026-12-25T15:00:00Z",
  "analysed_until": "2026-12-25T16:00:00Z",
  "missing_bars": 0,
  "input_checksum": "a8067bedd29edf02e2d279f5a7f0d86887a5089f034b9004831d99395bc42f3b",
  "result_counts": {
    "swing_points": 10647, "market_structures": 3948, "displacements": 1105,
    "fair_value_gaps": 9472, "order_blocks": 1586, "liquidity_zones": 18190,
    "liquidity_events": 27073, "premium_discount_zones": 3296,
    "trading_sessions": 7629, "opening_prices": 2180
  },
  "summary": {
    "as_of": "2026-12-25T16:00:00Z", "bias": "bullish", "internal_trend": "bullish",
    "structure": "HH_HL", "premium_discount": "premium", "range_position": 0.5044930417495042,
    "in_ote": false, "liquidity_sweep": true, "sweep_type": "SSL", "mss": null,
    "displacement": null, "fvg": true, "fvg_type": "bearish", "active_sessions": []
  },
  "attempts": 1,
  "error_message": null,
  "created_at": "2026-12-25T17:50:06.391542Z",
  "started_at": "2026-12-25T17:50:14.550023Z",
  "finished_at": "2026-12-25T17:50:21.112963Z"
}
```

| 欄位 | 說明 |
|---|---|
| `range_start` / `range_end` | 建立時指定的範圍；`null` 表示沒有限制 |
| `first_bar_time` / `last_bar_time` | 實際分析的第一根與最後一根 K 線（開盤時間） |
| `analysed_until` | 最後一根 K 線的收盤時間；這次分析「知道」到這個時刻為止 |
| `missing_bars` | 第一根到最後一根 K 線之間缺漏的根數（不含範圍開頭之前、結尾之後沒有資料的部分）。不是 0 時，結果會受缺漏影響 |
| `input_checksum` | 所用 K 線的 SHA-256。相同的檢查碼、設定與規則版本，結果一定相同 |
| `config_fingerprint` | 規則設定的識別碼 |
| `result_counts` | 各類結果的筆數（`fair_value_gaps` 含 Inverse FVG，`order_blocks` 含 Breaker） |
| `summary` | 分析結束時的狀態摘要；欄位定義見 SMC_RULES.md 第 10.1 節 |
| `bars_processed` / `missing_bars` | 只有 `succeeded` 的分析才有意義。尚未完成或失敗的分析這兩個欄位是 0，**不代表**沒有缺漏 |
| `attempts` | 執行過幾次（重新執行會增加） |
| `error_message` | 失敗的原因。非預期的錯誤只顯示錯誤類別，細節在 worker 的日誌 |

### `GET /api/v1/analysis/runs/{run_id}` — 單一分析

欄位與清單相同，另外包含這次分析使用的完整設定 `config`。不存在時回傳 404。

### 查詢結果的共通參數

下列六個 endpoint 共用同一組參數：`/structure`、`/liquidity`、`/order-blocks`、`/fvg`、
`/premium-discount`、`/sessions`。

| 參數 | 必填 | 說明 |
|---|---|---|
| `symbol` | ✔ | 標的代碼 |
| `timeframe` | ✔ | 時間框架 |
| `exchange` | | 省略時使用預設交易所 |
| `run_id` | | 指定某一次分析；省略時使用這個標的 × 時間框架**最新完成**的一次（依完成時間，不是資料範圍） |
| `start` | | 視窗起點（含）；不可晚於 `as_of` |
| `end` | | 視窗終點（不含） |
| `as_of` | | 只看這個時刻已經確認的結果，狀態也是那個時刻的狀態 |
| `limit` | | 每一類結果最多幾筆，1–5000，預設 500 |
| `open_only` | | 只有 `/liquidity`、`/order-blocks`、`/fvg`：只留仍然有效的項目 |

**視窗（`start` / `end`）的意義依結果類型而不同：**

| 類型 | 包含的結果 |
|---|---|
| 事件（Swing、結構突破、Displacement、流動性事件、Dealing Range、時段、開盤價） | `confirmed_at` 落在 `[start, end)` |
| 有生命週期的項目（價格區域、流動性價位） | 在 `[start, end)` 期間**存在過**：`confirmed_at` < `end`，而且在 `start` 之前還沒有結束 |

「結束」指的是：價格區域失效或過期；流動性價位被取走（Raid）。

**`as_of` 的意義：**

- 只回傳 `confirmed_at` ≤ `as_of` 的結果。
- 價格區域與流動性價位的 `status`，以及 `mitigated_at`、`invalidated_at`、`raided_at` 等時間欄位，
  都是 `as_of` 當下已知的內容；之後才發生的變化顯示為 `null`。
- `as_of` 早於 `analysed_until` 時，價格區域的 `fill_ratio` 為 `null`（這個欄位沒有時間點資料）。
- `open_only` 以 `as_of` 當下的狀態為準。

用 `as_of` 查到的內容，等於「只給到那個時刻為止的 K 線」直接執行規則引擎的結果（有測試驗證；
資料在期間結尾有缺漏時有一個邊界差異，見 SMC_RULES.md 第 13 節）。
要重現過去某個時刻看得到的畫面時，請一律帶 `as_of`。

`start` 晚於 `as_of` 的查詢會被拒絕（422）：視窗從 `as_of` 之後才開始，等於在問「那個時刻還不知道的事」。

「最新完成」是依分析的完成時間決定的。同一個標的 × 時間框架有多次分析時（例如不同的設定或範圍），
省略 `run_id` 讀到的是最後完成的那一次；要固定讀某一次，請帶 `run_id`，並用 `meta` 確認實際讀到的是哪一次。

**筆數與順序：** 超過 `limit` 時保留**最新**的幾筆（依 `confirmed_at`），回傳時由舊到新排列。
`/structure`、`/liquidity`、`/sessions` 含多類結果，`limit` 對每一類分別計算。
有結果因為 `limit` 沒有回傳時，`meta.truncated` 為 `true`（多類結果的 endpoint：任何一類被截斷就是 `true`）。
目前沒有分頁游標；要取得更舊的結果，請縮小 `start` / `end` 視窗分段查詢。

**`meta`：** 每個回應都附上所讀取的分析：

```json
{
  "run_id": "34b1cd0f-3909-4223-bbe2-a7cbe244be8c",
  "exchange": "okx",
  "symbol": "BTC-USDT-SWAP",
  "timeframe": "1H",
  "rule_version": "1.0.0",
  "config_fingerprint": "bfbaba9f9b826d9e",
  "analysed_until": "2026-12-25T16:00:00Z",
  "as_of": "2026-12-25T16:00:00Z",
  "truncated": false
}
```

`meta.as_of` 是回傳內容所代表的時刻：`as_of` 與 `analysed_until` 中較早的一個。

**共通錯誤：**

| 情況 | 回應 |
|---|---|
| 標的不存在；這個標的 × 時間框架還沒有完成的分析；`run_id` 不存在或不屬於這個標的 × 時間框架 | 404 `NOT_FOUND`。「還沒有完成的分析」時 `details` 為 `{"reason": "NO_COMPLETED_ANALYSIS"}`，其餘情況 `details` 為 `null` |
| `run_id` 指定的分析尚未完成或已失敗 | 409 `RUN_NOT_READY` |
| 時間沒有時區、時間框架不支援、`limit` 超出範圍、`start` 晚於 `as_of`、名稱含不允許的字元 | 422 `VALIDATION_ERROR` |

### `GET /api/v1/analysis/structure` — 市場結構

```bash
curl "http://127.0.0.1:8000/api/v1/analysis/structure?symbol=BTC-USDT-SWAP&timeframe=1H&limit=1"
```

```json
{
  "swings": [
    { "kind": "high", "scope": "external", "price": 50686.0, "label": "HH",
      "candle_time": "2026-12-25T10:00:00Z", "confirmed_at": "2026-12-25T16:00:00Z" }
  ],
  "breaks": [
    { "kind": "bos", "scope": "external", "direction": "bullish",
      "level": 49970.0, "level_time": "2026-12-24T16:00:00Z",
      "candle_time": "2026-12-25T08:00:00Z", "confirmed_at": "2026-12-25T09:00:00Z",
      "trend_before": "bullish", "with_displacement": false, "after_sweep": false }
  ],
  "displacements": [
    { "direction": "bearish", "candle_time": "2026-12-24T18:00:00Z",
      "confirmed_at": "2026-12-24T19:00:00Z", "body_atr": 1.8436605464796907,
      "body_ratio": 0.8068201948627116, "volume_ratio": 2.273182506758938,
      "consecutive": 2, "relative_body": 5.334699853587136 }
  ]
}
```

| 欄位 | 值 |
|---|---|
| `swings[].kind` | `high` / `low` |
| `swings[].label` | `HH` / `LH` / `EQH` / `HL` / `LL` / `EQL`；第一個 Swing 為 `null` |
| `scope` | `internal` / `external` |
| `breaks[].kind` | `bos` / `choch` / `mss`。MSS 成立時，同一根 K 線會同時有一筆 `choch` 與一筆 `mss` |
| `breaks[].level` / `level_time` | 被突破的 Swing 的價位與所在的 K 線 |
| `breaks[].trend_before` | 突破之前的趨勢；第一次突破為 `null` |

### `GET /api/v1/analysis/fvg` — Fair Value Gap 與 Inverse FVG

### `GET /api/v1/analysis/order-blocks` — Order Block 與 Breaker Block

兩者回傳相同的結構。

```bash
curl "http://127.0.0.1:8000/api/v1/analysis/order-blocks?symbol=BTC-USDT-SWAP&timeframe=1H&open_only=true&limit=1"
```

```json
{
  "id": 11042,
  "kind": "order_block",
  "direction": "bullish",
  "top": 47176.3,
  "bottom": 46815.0,
  "midpoint": 46995.65,
  "invalidation_price": 46815.0,
  "candle_time": "2026-12-23T21:00:00Z",
  "confirmed_at": "2026-12-24T06:00:00Z",
  "status": "active",
  "fill_ratio": 0.0,
  "mitigated_at": null,
  "filled_at": null,
  "invalidated_at": null,
  "expired_at": null,
  "origin_zone_id": null,
  "with_displacement": true,
  "scope": "external",
  "break_kind": "choch",
  "with_fvg": false
}
```

| 欄位 | 說明 |
|---|---|
| `id` | 區域編號。同一次分析內，四種區域共用同一組編號 |
| `kind` | `/fvg`：`fvg` / `inverse_fvg`。`/order-blocks`：`order_block` / `breaker` |
| `status` | `active` / `mitigated` / `invalidated` / `expired` |
| `invalidation_price` | 越過就失效的價位 |
| `fill_ratio` | 價格深入區域的最大比例（0–1）。只有分析結束時的值；帶較早的 `as_of` 時為 `null` |
| `origin_zone_id` | Inverse FVG / Breaker 由哪一個區域反轉而來。這類區域的 `candle_time` 沿用原區域的 K 線，`confirmed_at` 是原區域失效的時間 |
| `with_displacement` | FVG：中間那根是不是 Displacement。Order Block：走勢中有沒有 Displacement。反轉產生的區域為 `null` |
| `scope` | Order Block 與 Breaker：建立它的結構層級（Breaker 沿用原 Order Block 的層級）。FVG 為 `null` |
| `break_kind`、`with_fvg` | 只有 Order Block 有值：造成它的突破類型（`bos` / `choch`）、走勢中有沒有 FVG |

### `GET /api/v1/analysis/liquidity` — 流動性價位與 Raid / Sweep

```bash
curl "http://127.0.0.1:8000/api/v1/analysis/liquidity?symbol=BTC-USDT-SWAP&timeframe=1H&limit=1"
```

```json
{
  "levels": [
    { "id": 18190, "side": "buy_side", "kind": "swing", "price": 50686.0,
      "upper": 50686.0, "lower": 50686.0, "label": "HH", "touches": 1, "scope": "external",
      "candle_time": "2026-12-25T10:00:00Z", "confirmed_at": "2026-12-25T16:00:00Z",
      "status": "intact", "raided_at": null, "swept_at": null }
  ],
  "events": [
    { "level_id": 18186, "event_type": "sweep", "side": "sell_side", "kind": "swing",
      "price": 49159.7, "label": "HL", "confirmed_at": "2026-12-25T16:00:00Z" }
  ]
}
```

| 欄位 | 值 |
|---|---|
| `side` | `buy_side`（BSL，高點上方）/ `sell_side`（SSL，低點下方） |
| `kind` | `swing` / `equal` / `previous_day` / `previous_week` / `previous_month` / `session` |
| `label` | Swing 的標籤、`EQH×2`、`PDH`、`asia_high`… |
| `upper` / `lower` | Equal Highs / Lows 涵蓋的價格範圍；其他類型與 `price` 相同 |
| `touches` | 組成這個價位的 Swing 個數 |
| `candle_time` | Swing 價位：該 Swing 所在的 K 線。Equal 價位：其中最早的那個 Swing。日 / 週 / 月與時段的價位：那段期間的開始時間 |
| `status` | `intact` / `raided` / `swept` |
| `events[].event_type` | `raid` / `sweep` |

`open_only=true` 只留尚未被取走的價位（`levels`）；`events` 不受影響。

### `GET /api/v1/analysis/premium-discount` — Dealing Range

每次 Dealing Range 改變時的一筆紀錄。某個時刻生效的區間，是 `confirmed_at` 不晚於那個時刻的最後一筆
（例如 `as_of=…&limit=1`）。

```json
{
  "low": 48171.0, "low_time": "2026-12-24T20:00:00Z",
  "high": 50686.0, "high_time": "2026-12-25T10:00:00Z",
  "direction": "bullish", "equilibrium": 49428.5,
  "ote_low": 48699.15, "ote_high": 49126.7,
  "confirmed_at": "2026-12-25T16:00:00Z"
}
```

價格相對於區間的位置（Premium / Discount、是否在 OTE 內）需要搭配當時的價格計算；
分析結束時的值在 `summary` 裡。

### `GET /api/v1/analysis/sessions` — 交易時段與開盤價

只包含**已經結束**的時段（結束後才知道完整的高低點）。

```json
{
  "sessions": [
    { "name": "silver_bullet_am", "category": "macro",
      "start_time": "2026-12-25T15:00:00Z", "end_time": "2026-12-25T16:00:00Z",
      "high": 49506.2, "low": 49074.8, "confirmed_at": "2026-12-25T16:00:00Z" }
  ],
  "opens": [
    { "name": "midnight_open", "candle_time": "2026-12-25T05:00:00Z",
      "price": 49322.7, "confirmed_at": "2026-12-25T06:00:00Z" }
  ]
}
```

`category`：`session` / `killzone` / `macro`。哪些時間框架能取得哪些時段，見 SMC_RULES.md 第 9.3 節。

### `GET /api/v1/analysis/snapshot` — 多時間框架的標準化輸出

| 參數 | 必填 | 說明 |
|---|---|---|
| `symbol` | ✔ | 標的代碼 |
| `exchange` | | 省略時使用預設交易所 |
| `bias_timeframes` | | 可重複。決定 `market_bias` 的時間框架；省略時使用有分析結果的最大時間框架 |

```bash
curl "http://127.0.0.1:8000/api/v1/analysis/snapshot?symbol=BTC-USDT-SWAP&bias_timeframes=1D&bias_timeframes=4H"
```

```json
{
  "symbol": "BTC-USDT-SWAP",
  "timestamp": "2026-12-25T16:45:00Z",
  "market_bias": "neutral",
  "bias_timeframes": ["1D", "4H"],
  "timeframes": {
    "5m":  { "run_id": "…", "as_of": "2026-12-25T16:45:00Z", "bias": "bearish", "…": "…" },
    "15m": { "run_id": "…", "as_of": "2026-12-25T16:45:00Z", "bias": "bearish", "…": "…" },
    "1H":  { "run_id": "…", "as_of": "2026-12-25T16:00:00Z", "bias": "bullish", "…": "…" },
    "4H":  { "run_id": "…", "as_of": "2026-12-25T16:00:00Z", "bias": "bullish", "…": "…" },
    "1D":  { "run_id": "…", "as_of": "2026-12-25T00:00:00Z", "bias": "bearish", "…": "…" }
  }
}
```

（節錄：`…` 代表省略的欄位。這個例子裡 1D 是 `bearish`、4H 是 `bullish`，兩者不一致，所以 `market_bias` 是 `neutral`。）

- 每個時間框架取**最新一次完成的分析**的摘要（欄位與 `summary` 相同，另加 `run_id`）。
- `market_bias`：指定的時間框架方向全部一致才有方向；不一致或有任何一個還不知道時為 `neutral`；
  全部都不知道時為 `null`。`bias_timeframes` 列出實際用來決定它的時間框架。
- 摘要裡「最近發生」的項目（Sweep、MSS、Displacement、FVG）看的是最後 20 根 K 線，定義見 SMC_RULES.md 第 10.1 節。
- **各時間框架的 `as_of` 可能不同**：它們來自各自獨立的分析，資料範圍與規則設定也可能不同。
  `timestamp` 是其中最晚的一個。使用前請確認每個時間框架的 `as_of`。
- 這個 endpoint 只描述「各分析結束時」的狀態，不支援查詢過去的時刻。
  需要某個過去時刻的多時間框架狀態時（例如建立訓練資料），必須逐根執行引擎，
  見 SMC_RULES.md 第 10 節。

錯誤：標的不存在、或沒有任何完成的分析 → 404（後者的 `details` 為 `{"reason": "NO_COMPLETED_ANALYSIS"}`）；
`bias_timeframes` 指定的時間框架沒有完成的分析 → 422。

### `GET /api/v1/analysis/setups` — 交易 Setup

Setup 來自**資料集的建置**（第 5 節），不是即時偵測：建置時由 Setup Engine 在歷史資料上逐根 K 線找出來，
連同當下的條件、交易計畫一起存下來。模型與條件的定義見
[`docs/strategies/ICT_MODELS.md`](../strategies/ICT_MODELS.md)。

預設讀取「最新建好、而且包含這個標的」的資料集版本；也可以用 `dataset_version_id` 指定。

| 參數 | 必填 | 說明 |
|---|---|---|
| `symbol` | ✔ | 標的代碼 |
| `exchange` | | 省略時使用預設交易所 |
| `timeframe` | | 只看這個時間框架偵測到的 Setup |
| `dataset_version_id` | | 指定資料集版本 |
| `definition` | | Setup 定義的名稱（例如 `sweep_mss_fvg_15m`） |
| `direction` | | `long` / `short` |
| `status` | | `valid` / `rejected` / `excluded`；省略時全部回傳 |
| `start` / `end` | | 成立時間（`detected_at`）落在 `[start, end)` |
| `limit` | | 1–5000，預設 500。超過時回傳**最新**的幾筆，`meta.truncated` 為 `true` |

回傳的每一筆（由舊到新）：

| 欄位 | 說明 |
|---|---|
| `setup_id` | 由定義、商品與型態決定的識別碼；同樣的輸入永遠相同 |
| `setup_type` / `model` | Setup 模型（`setup_type` 是大寫，例如 `SWEEP_MSS_FVG`） |
| `definition` / `definition_version` | 找出這個 Setup 的定義 |
| `symbol` / `timeframe` / `direction` | |
| `status` | `valid`：必要條件全部成立、沒有碰到排除條件。`rejected`：有必要條件不成立（見 `failed_required`）。`excluded`：碰到排除條件（見 `hit_exclusions`） |
| `detected_at` | Setup 成立的時刻：完成這個型態的那根 K 線的**收盤時間** |
| `expires_at` | 到這個時刻還沒成交就取消 |
| `entry_zone` | `{ "low", "high" }` 進場區域 |
| `entry_price` / `stop_loss` / `take_profit` / `risk_reward` | 交易計畫（限價單的價位、停損、停利、風報比） |
| `reference_price` | 成立當下的價格（完成型態那根 K 線的收盤價）。回撤型的進場，停利可能介於進場價與這個價格之間 |
| `htf_bias` | 成立當下大週期的方向 |
| `sessions` | 成立當下所在的交易時段 |
| `trend_regime` / `volatility_regime` | 成立當下的市場狀態 |
| `conditions` | 每個條件當下成立與否（必要、加分、排除三種角色都列出） |
| `failed_required` / `hit_exclusions` / `optional_met` | 沒通過的必要條件、碰到的排除條件、成立的加分條件 |
| `evidence` | 構成這個 Setup 的事件（哪一次 Sweep、哪一個 FVG……） |
| `invalidated_at` / `invalidation_reason` | ⚠ 成立**之後**才發生的事 |
| `label` | ⚠ 成立**之後**的結果（見 `/datasets/{version_id}/samples`）；`rejected` / `excluded` 的 Setup 是 `null` |

`meta`：`dataset_version_id`、`dataset`（名稱）、`dataset_version`（第幾版）、`symbol`、`exchange`、
`rule_version`、`setup_version`、`label_version`、`recipe_fingerprint`、`range_start`、`range_end`、`truncated`。

錯誤：標的不存在 → 404；標的存在但沒有任何建好的資料集包含它 → 404（`details` 為
`{"reason": "NO_COMPLETED_DATASET"}`）；指定的版本不存在或不包含這個標的 → 404；
指定的版本還沒建好 → 409 `DATASET_NOT_READY`。

### `GET /api/v1/analysis/setup-definitions` — 內建的 Setup 定義

隨程式提供的定義清單（依名稱排序）。每一筆有 `name`、`model`、`version`、`timeframe`、`description`、
`setup_version`（Setup 模型的程式版本）、`fingerprint`，以及完整的 `definition`（可以直接放進資料集配方，
或改幾個參數後當作自訂定義）。

---

## 5. Datasets（訓練資料集）

概念與規則見 [`ICT_MODELS.md`](../strategies/ICT_MODELS.md)（Setup）、
[`FEATURE_ENGINEERING.md`](../training/FEATURE_ENGINEERING.md)（特徵）、
[`LABEL_GENERATION.md`](../training/LABEL_GENERATION.md)（標籤、切分、品質檢查）。這裡只說明 API 的用法。

**運作方式：**

- 一個**資料集**是一個名字；每建置一次就是它的一個**版本**。路徑裡的 `{version_id}` 是版本的 id。
- 一個版本 = 一份完整的**配方**（商品、時間範圍、Setup 定義、規則設定、標籤與切分方式）+ 資料庫裡**已收盤**的
  市場資料。建置由 worker 在背景執行；建好之後內容不再變動。要換配方或使用更新的資料，就建立新的版本。
- 同樣的配方 + 同樣的資料 → 完全相同的內容（`content_checksum` 相同）。`source_data_version` 是輸入資料的雜湊，
  資料有任何不同它就不同。
- 不會自動下載資料，請先用 `/market/sync` 同步。
- 沒有完成的建置可以用 `POST /datasets/{version_id}/retry` 再執行一次。目前**沒有**刪除資料集的 API。
- 單次建置有時間上限（`DATASET_TIME_LIMIT_SECONDS`，預設 3600 秒）與讀取量上限
  （`DATASET_MAX_BARS`，預設 1,500,000 根，所有商品與時間框架合計）。超過時標記為 `failed`，不留下任何內容。
- 建置超過時間上限 60 秒仍沒有自行停止時（例如卡在等資料庫），worker 會中止它並標記為 `failed`
  （那條還卡在查詢裡的資料庫連線會被丟棄，失敗的狀態用新的連線寫入）；
  再過 240 秒還停不下來才強制結束子行程。
- worker 在建置途中被強制結束時，那個版本會停在 `running`。worker **下次啟動時**會把它標記為 `failed`，
  之後可以重新執行。在 worker 重啟**之前**就按了 retry 也可以：沒有人在建置的 `running` 會直接改回
  `pending`，重啟後由排隊中的訊息執行，不會先被標成失敗。只有子行程被強制結束而 worker 本身沒有重啟時，
  不會自動標記；這時直接用 retry。
- 已經結束的版本（建好或失敗）不會因為佇列裡多一則訊息就重跑；失敗的版本只有在 retry 之後才會再執行一次。

### `POST /api/v1/datasets/build` — 建立資料集的新版本 🔒

需要 `X-API-Key`。立即回傳 **202** 與建立的版本（`status` 為 `pending`）。

| 欄位 | 必填 | 說明 |
|---|---|---|
| `name` | ✔ | 資料集名稱：英數字開頭，之後可以有英數字與 `_` `.` `-`，最多 64 個字元。同名的資料集已經存在時，建立的是它的下一個版本 |
| `description` | | 最多 2000 個字元。說明屬於**整個資料集**（同名的所有版本共用）：建立新版本時有給就會取代原本的說明，所有版本顯示的都是新的；省略則保留原本的 |
| `recipe` | ✔ | 建置配方，見下表 |

`recipe`：

| 欄位 | 必填 | 說明 |
|---|---|---|
| `symbols` | ✔ | 1–10 個標的（英數字與 `.` `_` `-`） |
| `start` / `end` | ✔ | 只收成立時間落在 `[start, end)` 的 Setup；必須帶時區，年份在 2000–2100 之間，範圍最長 3660 天 |
| `definitions` | ✔ | 1–12 個 Setup 定義。每一項可以是內建定義的名稱（見 `/analysis/setup-definitions`），或完整的定義內容 |
| `exchange` | | 省略時使用預設交易所；只接受小寫 |
| `warmup_days` | | 在 `start` 之前先讓規則引擎跑多少天的資料（預設 90，最多 730）。暖機期間不產生樣本 |
| `smc_configs` | | 各時間框架的規則設定，例如 `{ "15m": { "swing": { "external_left": 8 } } }`；只需要列出想改的參數 |
| `label` | | 標籤：`max_holding_bars`（預設 96）、`fill_rule`（`through`（預設）/ `touch`：進場與停利這兩張限價單要「越過」還是「碰到」才算成交；停損一律碰到就算）、`cost_per_side_pct`（預設 0.06）、`lower_timeframes`（省略時每個偵測用的時間框架使用下一個較小的；`{}` 代表不使用） |
| `split` | | 切分：`train` / `validation` / `test`（比例，預設 0.7 / 0.15 / 0.15；`train` 與 `test` 至少 0.01，`validation` 是 0 或至少 0.01，總和是 1）、`embargo_hours`（預設 24）、`walk_forward_folds`（預設 0 = 不做）、`walk_forward_min_train`、`walk_forward_mode`（`expanding` / `rolling`） |
| `regime` | | 市場狀態的判斷方式：`timeframe`（預設 `4H`）與各個週期、門檻 |
| `filters` | | 只保留符合的樣本：`directions`、`sessions`、`trends`、`volatilities`（空的清單 = 不限制） |

不認得的欄位、型別不對、數值超出範圍都回 422（訊息指出是哪個欄位），不會被默默忽略或改用預設值。
配方內容的錯誤寫在 `error.message`，`details` 是 `null`。

```bash
curl -X POST http://127.0.0.1:8000/api/v1/datasets/build \
  -H "X-API-Key: $ADMIN_API_KEY" -H "Content-Type: application/json" \
  -d '{
        "name": "btc-eth-2026",
        "recipe": {
          "symbols": ["BTC-USDT-SWAP", "ETH-USDT-SWAP"],
          "start": "2026-04-01T00:00:00Z",
          "end": "2026-12-01T00:00:00Z",
          "definitions": ["sweep_mss_fvg_15m", "order_block_retest_1h", "ote_entry_1h"]
        }
      }'
```

錯誤：

| 情況 | 回應 |
|---|---|
| 缺少或錯誤的金鑰 | 401 `UNAUTHORIZED` |
| 標的不存在 | 404 `NOT_FOUND` |
| 名稱格式不對、有不認得的欄位、配方內容不合規則、模組版本不符、說明或配方含有 NUL 字元或不成對的 Unicode 代理字元、巢狀超過 16 層 | 422 `VALIDATION_ERROR` |
| 請求內容超過 1,000,000 bytes | 413 `HTTP_413` |
| 規則引擎需要的時間框架沒有已收盤的 K 線，或偵測用的時間框架在 `[start, end)` 內沒有資料 | 422 `NO_CANDLES`（不會建立任何版本） |
| 需要讀取的 K 線超過上限 | 422 `TOO_MANY_BARS`（不會建立任何版本） |
| 無法排入背景佇列 | 503 `DISPATCH_FAILED`；版本標記為 `failed`，之後可以用 retry 重新執行 |

只用來判斷同一根 K 線內先後順序的小週期資料（`label.lower_timeframes`）不是必要的：沒有資料時仍然可以建置，
碰到無法分辨先後的情況一律採保守假設（視為停損），品質檢查會提醒。

### `POST /api/v1/datasets/{version_id}/retry` — 重新執行沒有完成的建置 🔒

需要 `X-API-Key`，回傳 **202**。沒有請求內容。

| 版本目前的狀態 | 結果 |
|---|---|
| `failed` | 改回 `pending`、清除 `error_message` 與 `finished_at`，重新交給 worker |
| `running`，但沒有 worker 在建置它（worker 中斷後還沒重啟，或子行程被強制結束） | 改回 `pending` 再交給 worker；稽核紀錄的 `detail` 多一個 `"abandoned": true` |
| `pending`，或確實還在建置的 `running` | 只重新派送，狀態不變（訊息遺失）。同一個版本同時只會有一個執行者；多按幾次只是多送幾則訊息，建置結束之後剩下的訊息都會被略過，不會重複建置 |
| `succeeded` | 409 `DATASET_ALREADY_BUILT`。要換配方或使用更新的資料，請建立新的版本 |

重新執行用的是**原本的配方**，讀的是**當下**資料庫裡的 K 線；`attempts` 會加 1。
其他錯誤：401（金鑰）、404（版本不存在）、503 `DISPATCH_FAILED`（佇列連不上；版本會回到 `failed`）。

### `GET /api/v1/datasets` — 資料集版本清單

最新的在前。參數：`name`（資料集名稱）、`status`（`pending` / `running` / `succeeded` / `failed`）、
`limit`（1–200，預設 50）。

每一筆：

| 欄位 | 說明 |
|---|---|
| `id` | 版本的 id（其他 endpoint 的 `{version_id}`） |
| `dataset_id` / `name` / `description` / `version` | 所屬的資料集、名稱與第幾版 |
| `status` | `pending` / `running` / `succeeded` / `failed` |
| `exchange` / `symbols` / `range_start` / `range_end` / `definitions` | 配方的摘要 |
| `recipe_fingerprint` | 配方的識別碼：同樣的配方（含各模組版本）永遠相同 |
| `versions` | 建置當時各模組的版本：`rule`、`setup`、`feature`、`label`、`dataset` |
| `setup_count` | 找到的 Setup（含被拒絕 / 排除的） |
| `sample_count` | 樣本數（有效的 Setup，有特徵與標籤） |
| `quality_status` | 品質檢查的整體結果：`pass` / `warn` / `fail`；還沒建好時為 `null` |
| `source_data_version` / `content_checksum` | 輸入資料與建出來的內容的雜湊 |
| `attempts` / `error_message` / `requested_by` / `created_at` / `started_at` / `finished_at` | |

### `GET /api/v1/datasets/{version_id}` — 單一版本

清單的欄位之外，再加上：

- `recipe`：完整展開的配方（所有預設值都寫出來，含各模組版本）。把它原樣送回 `POST /datasets/build`
  就能用同一份配方再建一次。
- `source_data`：實際使用的資料——讀取範圍、每個商品每個時間框架的根數、第一根與最後一根的時間、
  缺漏的根數與雜湊，以及資金費率的筆數與範圍。
- `quality`：品質檢查清單，每一項有 `name`、`status`（`pass` / `warn` / `fail`）、`detail`。

### `GET /api/v1/datasets/{version_id}/statistics` — 統計與品質檢查

`statistics` 的內容：

| 區塊 | 內容 |
|---|---|
| `setups` | Setup 的總數與各狀態的數量 |
| `samples` | 樣本的結果分布：`overall`，以及依 `by_symbol`、`by_definition`、`by_timeframe`、`by_direction`、`by_session`、`by_trend`、`by_volatility` 分組 |
| `splits` | 訓練 / 驗證 / 測試 / 剔除（purged）各段的結果分布與時間範圍 |
| `walk_forward` | 有要求時：每一折的訓練與測試範圍、筆數 |
| `class_balance` | 訓練集裡停利與其他結果的數量、比例與建議的類別權重 |
| `features` | 特徵名稱、哪些特徵只有部分定義才有、缺值比例 |
| `labels` | 結果是依據什麼判定的（單根 K 線 / 小週期 / 保守假設）各有幾筆 |
| `period` | 第一個與最後一個 Setup 的成立時間 |

每一組結果分布有：`samples`、`traded`（有成交）、`tp_first`、`sl_first`、`time_expired`、`cancelled`、
`invalid_setup`、`incomplete`、`win_rate`、`avg_r`、`avg_r_net`。

> ⚠ 這些是**標籤的出現頻率**，不是策略績效：每個 Setup 各自獨立計算，沒有部位管理、資金限制與同時持倉的處理，
> 也不是回測。`win_rate` 與 `avg_r` 只用來檢查資料集是否合理。

版本還沒建好 → 409 `DATASET_NOT_READY`。

### `GET /api/v1/datasets/{version_id}/samples` — 樣本

樣本 = 有效的 Setup + 成立當下的特徵 + 標籤。依成立時間由舊到新排列。

參數：`symbol`、`definition`、`direction`（`long` / `short`）、`split`（`train` / `validation` / `test` /
`purged`）、`outcome`（`tp_first` / `sl_first` / `time_expired` / `cancelled` / `invalid_setup` /
`incomplete`）、`start` / `end`（成立時間）、`limit`（1–1000，預設 100）、`offset`（0–10,000,000，預設 0）。

每一筆是 `/analysis/setups` 的欄位，再加上：

| 欄位 | 說明 |
|---|---|
| `features` | 特徵名稱 → 數值。當下還不知道的特徵是 `null` |
| `feature_version` / `source_data_version` | 特徵的程式版本與輸入資料的雜湊 |
| `label.outcome` | `tp_first`、`sl_first`、`time_expired`、`cancelled`（沒成交）、`invalid_setup`、`incomplete`（資料到此為止，結果還不知道） |
| `label.is_win` | 有成交時：是否停利；沒成交時為 `null` |
| `label.entry_time` / `exit_time` / `exit_price` | |
| `label.realized_r` / `realized_r_net` | 以風險（進場到停損的距離）為單位的結果；`_net` 已扣除手續費與滑價 |
| `label.mfe_r` / `mae_r` | 持有期間最大的有利 / 不利幅度（R） |
| `label.bars_to_entry` / `bars_held` / `seconds_to_exit` | |
| `label.label_end_time` | 結果變成已知的時刻；這個時刻之後的資料不影響這筆標籤 |
| `label.resolution` | 結果是依據什麼判定的：`bar`（單根 K 線就能確定）、`lower_timeframe`（用小週期分辨先後）、`conservative_same_bar`（無法分辨，視為停損）、`not_filled` 等 |
| `label.notes` | 補充說明 |
| `label.split` / `purge_reason` / `sample_weight` | 切分去向、被剔除的原因、樣本權重（沒有成交或被剔除的樣本是 `null`） |

`meta`：`{ "total": 符合條件的總筆數, "limit", "offset" }`。

### `GET /api/v1/datasets/{version_id}/export` — 匯出成檔案

參數：

| 參數 | 說明 |
|---|---|
| `format` | `csv`（預設）/ `parquet` |
| `split` | 只匯出這一段（`train` / `validation` / `test` / `purged`）；省略時匯出全部 |
| `start` / `end` | 只匯出成立時間落在 `[start, end)` 的樣本；必須帶時區，`end` 要晚於 `start` |

成功時回傳檔案，**不是** envelope（失敗時仍是 envelope 的 JSON）。檔名在
`Content-Disposition: attachment; filename="…"`：`<名稱>-v<版本>[-<split>][-from-<起點>][-to-<終點>].<格式>`，
時間寫成 `20260304T000000Z`。

一筆樣本一列，依成立時間排序。**欄位是固定的**：不論匯出哪一段、哪個時間範圍，欄位與順序都和整個版本相同
（沒有樣本時是只有欄位的空檔案），所以分批匯出的檔案可以直接接起來。欄位用前綴分成三組：

| 前綴 | 內容 |
|---|---|
| （無） | `setup_id`、`symbol`、`timeframe`、`definition`、`model`、`direction`、`detected_at`、`entry_price`、`stop_loss`、`take_profit`、`reference_price`、`risk_reward`、`htf_bias`、`sessions`（以 `;` 分隔）、`trend_regime`、`volatility_regime`、`split`、`sample_weight` |
| `feature_` | 成立當下的特徵：這個版本的每一個特徵各一欄，依名稱排序。某個 Setup 定義沒有的條件特徵是空值（不適用），不是 0 |
| `label_` | ⚠ 成立之後的結果，只能當作訓練目標：`outcome`、`is_win`、`entry_time`、`exit_time`、`exit_price`、`realized_r`、`realized_r_net`、`mfe_r`、`mae_r`、`bars_to_entry`、`bars_held`、`end_time`、`resolution` |

CSV 的時間是 `2026-03-04T00:15:00Z` 的格式；Parquet 的時間是 UTC 的 timestamp。

限制與錯誤：

| 情況 | 回應 |
|---|---|
| 符合條件的樣本超過 50,000 筆 | 422 `EXPORT_TOO_LARGE`；請用 `split` 或 `start` / `end` 分批 |
| 已經有 2 個匯出正在進行 | 429 `EXPORT_BUSY`；稍後再試。「進行中」從開始產生算到檔案**送完**為止（產生好的檔案在讀完之前都還佔著伺服器的記憶體） |
| 檔案 300 秒內沒有被讀完 | 伺服器中止這次下載並關閉連線（收到的內容比 `Content-Length` 少，不是完整的檔案），名額歸還 |
| `end` ≤ `start`、時間沒有時區或超出 2000–2100 年、`format` / `split` 不認得 | 422 `VALIDATION_ERROR` |
| 版本還沒建好 | 409 `DATASET_NOT_READY` |

> 用瀏覽器的下載連結（`<a download>`）時要注意：失敗的回應是 JSON，會被存成檔案。

---

## 6. Training 與 Models（模型訓練）

概念、指標的定義與限制見 [`ML_TRAINING.md`](../training/ML_TRAINING.md)。這裡只說明 API 的用法。

**運作方式：**

- 一個**訓練工作**（training job）= 一份訓練設定 + 一個已建好的資料集版本。訓練由 worker 在背景執行，
  成功之後登錄成一個**模型**（model）。同名的模型已經存在時，登錄的是它的下一個版本。
- 新模型一律是「未使用」。啟用是另一個動作，要通過啟用檢查。
- 訓練是確定性的：同樣的設定 + 同樣的資料集版本 → 位元組完全相同的模型檔（`artifact_checksum` 相同）。
- 單次訓練有時間上限（`TRAINING_TIME_LIMIT_SECONDS`，預設 1800 秒）與樣本數上限
  （`TRAINING_MAX_SAMPLES`，預設 200,000 筆）。超過時標記為 `failed`，不留下任何模型。
- 中斷與重新派送的處理和資料集建置相同：worker 被強制結束時工作停在 `running`，worker 下次啟動時標記為 `failed`；
  已經結束的工作不會因為佇列裡多一則訊息就重跑。
- 目前**沒有**刪除訓練工作或模型的 API。

### `GET /api/v1/training/options` — 可以選的訓練設定

建立訓練工作的表單用的：

| 欄位 | 說明 |
|---|---|
| `training_version` | 訓練流程的版本 |
| `tasks` | `classification`、`regression` |
| `algorithms` | 每個演算法的 `name`、可用的 `tasks`、`is_available` / `unavailable_reason`（這個環境有沒有安裝它需要的套件）、`params`（每個超參數的 `name`、`kind`（`integer` / `number`）、`minimum`、`maximum`、`default`） |
| `calibration_methods` / `class_weights` | 可以選的校準方式與類別權重 |
| `default_calibration` | 各 task 預設的校準方式（分類 `sigmoid`、迴歸 `none`） |
| `default_seed` | 預設的亂數種子 |
| `minimum_samples` | 各切分有成交的樣本數下限（少於這個數量不訓練） |
| `gates` | 啟用檢查的門檻：`min_test_samples`、`max_calibration_error` |

### `POST /api/v1/training/jobs` — 建立訓練工作 🔒

需要 `X-API-Key`。立即回傳 **202** 與建立的工作（`status` 為 `pending`）。

| 欄位 | 必填 | 說明 |
|---|---|---|
| `name` | ✔ | 模型名稱：英數字開頭，之後可以有英數字與 `_` `.` `-`，最多 64 個字元 |
| `dataset_version_id` | ✔ | 用哪一個資料集版本訓練（`GET /datasets` 的 `id`） |
| `spec` | ✔ | 訓練設定，見下表 |

`spec`：

| 欄位 | 必填 | 說明 |
|---|---|---|
| `task` | ✔ | `classification`（停利 / 停損 / 逾時）或 `regression`（Expected R） |
| `algorithm` | ✔ | `logistic_regression`（只有分類）、`random_forest`、`xgboost`、`lightgbm` |
| `params` | | 超參數；只需要列出想改的，其餘使用預設值。可用的名稱與範圍見 `/training/options` |
| `calibration` | | `sigmoid`（分類的預設）、`isotonic`、`none`。迴歸只能是 `none` |
| `class_weight` | | `none`（預設）或 `balanced`。迴歸只能是 `none` |
| `use_sample_weight` | | 是否使用資料集的樣本權重，預設 `true` |
| `seed` | | 0 ～ 2147483647 的整數，預設 42 |

不認得的欄位、型別不對（`"3"`、`true` 都不是整數 3）、數值超出範圍都回 422，不會被默默忽略或改用預設值。
設定內容的錯誤寫在 `error.message`，`details` 是 `null`。

```bash
curl -X POST http://127.0.0.1:8000/api/v1/training/jobs \
  -H "X-API-Key: $ADMIN_API_KEY" -H "Content-Type: application/json" \
  -d '{
        "name": "setup-outcome-lgbm",
        "dataset_version_id": "8e58af91-958b-4879-b007-57efd9877464",
        "spec": {"task": "classification", "algorithm": "lightgbm", "params": {"n_estimators": 200}}
      }'
```

錯誤：

| 情況 | 回應 |
|---|---|
| 缺少或錯誤的金鑰 | 401 `UNAUTHORIZED` |
| 資料集版本不存在 | 404 `NOT_FOUND` |
| 名稱格式不對、有不認得的欄位、設定內容不合規則 | 422 `VALIDATION_ERROR` |
| 這個環境沒有安裝演算法需要的套件 | 422 `ALGORITHM_UNAVAILABLE` |
| 資料集版本還沒建好或已失敗 | 409 `DATASET_NOT_READY` |
| 資料集版本的品質檢查是 `fail`，或沒有內容檢查碼 / 特徵清單 | 422 `DATASET_NOT_USABLE` |
| 無法排入背景佇列 | 503 `DISPATCH_FAILED`；工作標記為 `failed`，之後可以用 retry 重新執行 |

樣本太少、切分有時間上的重疊、套件載入失敗這類問題要到 worker 讀取資料之後才知道，
會以工作失敗（`status = failed`、`error_message`）呈現，不是建立時的錯誤。

### `POST /api/v1/training/jobs/{job_id}/retry` — 重新執行沒有完成的訓練 🔒

需要 `X-API-Key`，回傳 **202**。沒有請求內容。

| 工作目前的狀態 | 結果 |
|---|---|
| `failed` | 改回 `pending`、清除 `error_message` 與 `finished_at`，重新交給 worker |
| `running`，但沒有 worker 在執行它 | 改回 `pending` 再交給 worker；稽核紀錄的 `detail` 多一個 `"abandoned": true` |
| `pending`，或確實還在訓練的 `running` | 只重新派送，狀態不變。同一個工作同時只會有一個執行者 |
| `succeeded` | 409 `TRAINING_ALREADY_SUCCEEDED`。要換設定或資料，請建立新的工作 |

重新執行用的是**原本的設定**與**原本的資料集版本**；`attempts` 會加 1。
其他錯誤：401（金鑰）、404（工作不存在）、503 `DISPATCH_FAILED`。

### `GET /api/v1/training/jobs` — 訓練工作清單

最新的在前。參數：`status`（`pending` / `running` / `succeeded` / `failed`）、`dataset_version_id`、
`limit`（1–200，預設 50）。

每一筆：

| 欄位 | 說明 |
|---|---|
| `id` | 工作的 id |
| `status` | `pending` / `running` / `succeeded` / `failed` |
| `stage` | 執行到哪一步：`loading` → `training` → `explaining` → `saving`。執行中是目前的階段，失敗時是失敗當下的階段，其餘狀態是 `null` |
| `name` / `task` / `algorithm` | 模型名稱、task 與演算法 |
| `dataset` | 使用的資料集版本：`id`、`name`、`version` |
| `spec` / `spec_fingerprint` / `training_version` | 完整的訓練設定（含補上的預設值）、它的識別碼、訓練流程的版本 |
| `model_id` | 訓練出來的模型；還沒有成功時是 `null` |
| `attempts` / `error_message` / `requested_by` / `created_at` / `started_at` / `finished_at` | |

### `GET /api/v1/training/jobs/{job_id}` — 單一工作

欄位同清單。404：工作不存在。

### `GET /api/v1/models` — 模型清單

最新的在前。參數：`task`、`name`、`dataset_version_id`、`is_active`（`true` / `false`）、`limit`（1–200，預設 50）。

每一筆：

| 欄位 | 說明 |
|---|---|
| `id` / `name` / `version` / `task` / `algorithm` | |
| `dataset` / `training_job_id` | 使用的資料集版本、產生它的訓練工作 |
| `spec_fingerprint` / `training_version` / `feature_version` | 訓練設定的識別碼、訓練流程與特徵的版本 |
| `beats_baseline` / `summary` | 測試集上是否明確比基準好（信賴區間不包含 0），以及結論的文字 |
| `gates_passed` | **登錄當下**是否通過啟用檢查（啟用時會重新檢查） |
| `is_active` / `activated_at` / `activated_by` / `deactivated_at` | 是否使用中 |
| `headline` | 比較各模型用的數字，**全部來自測試集**，見下表；沒有測試集的指標時是 `null` |
| `mlflow_run_id` / `tracking_error` | MLflow 上的 run；沒有記錄時是 `null`，記錄失敗時 `tracking_error` 是原因 |
| `created_by` / `created_at` | |

`headline`：

| 欄位 | 說明 |
|---|---|
| `samples` | 測試集有成交的樣本數 |
| `metric` | 比較用的損失：`log_loss`（分類）或 `squared_error`（Expected R，目標是淨 R） |
| `model` / `baseline` | 模型與基準在測試集上的平均損失（同一種損失，`baseline − model` 就是 `improvement.mean`） |
| `improvement` | 每筆樣本「基準的損失 − 模型的損失」的 `mean` 與 95% 信賴區間 `low` / `high`；整個區間大於 0 才算比基準好 |
| `calibration_error` | 校準後停利機率的 ECE（分類才有；沒有校準時是原本輸出的） |
| `ranking` | 排序能力：分類是停利的 ROC AUC，Expected R 是預測與實際淨 R 的等級相關 |

### `GET /api/v1/models/{model_id}` — 單一模型

清單的欄位之外，再加上：

- `spec`：完整的訓練設定。
- `feature_names`：模型輸入的欄位，依特徵矩陣的欄位順序。
- `dataset_versions` / `dataset_checksum`：訓練當下資料集版本的各模組版本與內容檢查碼。
- `library_versions`：訓練時的 Python 與套件版本。
- `artifact_checksum` / `artifact_size`：模型檔的 SHA-256 與位元組數。
- `report`：評估報告裡不分切分的部分——`sample_counts`、`baseline`、`calibration`、`selection`
  （依分數取前 20% 的結果）、`warnings`、`notes`、`verdict`。各切分的指標在 `/metrics`。
- `explanation`：模型在測試集上依據哪些特徵（SHAP）。`available` 是 `false` 時 `reason` 說明原因。
  `notes` 是解讀的限制，**請原文顯示**：它只描述模型的依據，不是因果關係。
- `gates`：登錄當下的啟用檢查結果。
- `activation`：依目前的門檻與執行環境重新檢查的結果（多兩項：`training_version`——評估報告是不是
  用目前這一版的訓練流程產生的，以及 `library_versions`）；啟用時以這個為準，另外再核對模型檔的檢查碼。
- `test_reuse`：`count` 是同一個資料集版本上有幾個同類的模型（含自己）；超過一個時 `note` 提醒
  「挑測試集表現最好的那一個，它的數字會偏樂觀」。

### `GET /api/v1/models/{model_id}/metrics` — 評估報告

| 欄位 | 說明 |
|---|---|
| `task` / `sample_counts` | task 與各切分有成交的樣本數 |
| `splits` | `train` / `validation` / `test` 各段的指標 |
| `baseline` | 基準是什麼。分類：`kind` 是 `class_prior`（沒有校準：訓練集裡各類別的比例）或 `calibrated_class_prior`（有校準：訓練集的比例再經過同樣的校準）；`probabilities` 是基準實際回答的機率，`train_probabilities` 是訓練集的比例。迴歸：`training_mean`，`values` 是訓練集各目標的平均 |
| `calibration` | 機率校準的方式、用哪一段資料配適、每個類別的參數（迴歸是 `null`） |
| `selection` | 測試集上依分數取前 20% 的結果：`selected`（挑出來的平均淨 R 與區間）、`lift`（與全部平均的差） |
| `verdict` / `warnings` / `notes` | 結論、警告與註記 |

分類的每一段（`splits.<split>`）有 `uncalibrated`、`calibrated`（沒有校準時是 `null`）、`baseline` 三組指標
（`log_loss`、`brier_multiclass`、`brier_tp`、`expected_calibration_error_tp`、`calibration_noise_tp`、
`calibration_curve_tp`、`roc_auc_tp`、`pr_auc_tp`、`accuracy`、`confusion_matrix`、`class_counts`、`tp_rate`、
`mean_predicted_tp`），`comparison`（`log_loss_improvement`、`brier_improvement`、`log_loss_skill`、`brier_skill`；
對手是 `baseline`），以及 `uncalibrated_skill`（校準之前的輸出相對於訓練集比例的改善比例）。
`calibration_noise_tp` 是機率完全準確時 ECE 的期望值：ECE 與它差不多大時，看不出機率有沒有偏差。

迴歸的每一段是 `splits.<split>.<target>`，`target` 是 `realized_r_net`、`mfe_r`、`mae_r`、`bars_held`；
各有 `model`、`baseline`（`mae`、`rmse`、`r2`、`spearman`、`mean_actual`、`mean_predicted`、`count`）
與 `comparison`（`mae_improvement`、`squared_error_improvement`、`mae_skill`、基準的數值）。

無法計算的指標是 `null`。**結論以測試集為準**：驗證集「校準後」的數字偏樂觀（校準器就是用它配適的）。

### `GET /api/v1/models/{model_id}/predictions` — 每筆 Setup 的預測

分數高的在前。參數：`split`（`train` / `validation` / `test`，省略 = 全部）、`limit`（1–1000，預設 100）、
`offset`（0–10,000,000）。`meta` 有 `total`、`limit`、`offset`。

| 欄位 | 說明 |
|---|---|
| `setup_id` / `symbol` / `timeframe` / `definition` / `direction` / `detected_at` | 是哪一筆 Setup |
| `split` | 這筆樣本在訓練時的角色。**只有 `test` 是模型與校準器都沒看過的資料** |
| `setup_score` | 排序用的分數：分類是校準後的停利機率，Expected R 是預測的淨 R |
| `probability_tp` / `probability_sl` / `probability_timeout` | 校準後的機率（分類才有）。模型沒有做校準時是原本的輸出，**不能當成勝率** |
| `risk_score` / `confidence` | 停損的機率、1 − 正規化的熵（分類才有） |
| `expected_r` / `expected_mfe_r` / `expected_mae_r` / `expected_bars_held` | 預測的淨 R、MFE、MAE、持有 K 線數（Expected R 才有） |
| `contributions` | 這筆預測貢獻最大的 5 個特徵：`feature`、`value`、`contribution`（只有測試集裡被解釋到的樣本才有） |
| `actual` | 那筆 Setup **實際**的結果（`outcome`、`realized_r_net`）。這是成立之後才發生的事，只供對照 |

### `POST /api/v1/models/{model_id}/activate` — 啟用模型 🔒

需要 `X-API-Key`。沒有請求內容，也**沒有略過檢查的參數**。成功時回傳模型的明細（同 `GET /models/{model_id}`）。

- 啟用之前重新執行所有檢查：`test_samples`、`beats_baseline`、（分類）`calibrated`、`score_direction`、
  `calibration_error`，以及 `training_version`、`library_versions`、`artifact_checksum`。
  各項的條件見 [ML_TRAINING.md](../training/ML_TRAINING.md) 第 8 節。
  任何一項沒有通過就回 409 `MODEL_GATES_FAILED`，`error.details.checks` 是每一項的 `name`、`passed`、`detail`。
- 每一種 task 最多一個使用中的模型。已經有使用中的時，要先通過和它的比較（409 `MODEL_COMPARISON_REQUIRED`），
  啟用成功時原本的會同時停用。
- 成功寫入稽核紀錄 `model.activate`（含檢查結果與被取代的模型）；被拒絕寫入 `model.activate.refused`（含沒通過的項目）。

其他錯誤：401（金鑰）、404（模型不存在）、409 `MODEL_ALREADY_ACTIVE`。

### `POST /api/v1/models/{model_id}/deactivate` — 停用模型 🔒

需要 `X-API-Key`。成功時回傳模型的明細；停用之後這一種 task 就沒有使用中的模型，直到再啟用一個。
寫入稽核紀錄 `model.deactivate`。錯誤：401、404、409 `MODEL_NOT_ACTIVE`。

### 更新、比較與回復

規則見 [`MODEL_LIFECYCLE.md`](../concepts/MODEL_LIFECYCLE.md)。

| Endpoint | 說明 |
|---|---|
| `GET /api/v1/models/{model_id}/challenges` | 這個模型參加過的比較，新的在前，含沒有通過的。`report.checks` 是每一項檢查，`passed` 是能不能替換 |
| `POST /api/v1/models/{model_id}/challenges` 🔒 | 建立比較並排入背景執行（202）。`challenger_id` 選填；不填時用同樣的設定與較新的行情重新訓練一個。通過也不會啟用任何模型 |
| `POST /api/v1/models/challenges/{challenge_id}/retry` 🔒 | 重新執行沒有完成的比較，已經完成的步驟不會重做 |
| `POST /api/v1/models/{model_id}/rollback` 🔒 | 把使用中的模型換回上一個，回傳換回來的模型。錯誤：409 `MODEL_NOT_ACTIVE`、`NO_PREVIOUS_MODEL`、`MODEL_GATES_FAILED` |

模型明細多一個欄位 `rollback_target`：可以換回哪一個模型，沒有時是 null。

> 「使用中的模型」只是登錄表上的標記：**沒有任何流程會自動讀取它**。回測與模擬交易使用的是設定裡明確指定的模型
> （`ai_filters`），不管它是不是使用中、有沒有通過啟用檢查（沒有通過時會在提醒裡標示）。

---

## 7. Backtests（回測）

概念、撮合規則、指標的定義與限制見 [`BACKTESTING.md`](../backtesting/BACKTESTING.md)，
風險限制見 [`RISK_MANAGEMENT.md`](../backtesting/RISK_MANAGEMENT.md)。這裡只說明 API 的用法。

**運作方式：**

- 一個**回測**（backtest job）= 一份回測設定（`spec`）+ 資料庫裡已收盤的 K 線。回測由 worker 在背景執行。
- 每個回測一定有純規則的基準策略（`variant` 是 `rule`）；`spec.ai_filters` 每列一個模型，就多一個
  「規則 + 那個模型的門檻」的策略（`variant` 是 `ai:<model_id>`），並附上與基準的比較。
- **所有績效都已扣除交易成本**（手續費、滑價與點差、資金費率）；沒有扣成本的數字欄位名稱一律帶
  `gross` 或 `before_costs`。把 taker 手續費或滑價設成 0 的設定會被拒絕。
- 回測是確定性的：同一份設定 + 同一批資料 → `checksum` 完全相同。
- 單次回測有時間上限（`BACKTEST_TIME_LIMIT_SECONDS`，預設 1800 秒）與 K 線數量上限
  （`BACKTEST_MAX_BARS`，預設 1,500,000 根）。超過時標記為 `failed`，不留下任何結果。
- 中斷與重新派送的處理和訓練相同。目前**沒有**刪除回測的 API。

### `GET /api/v1/backtests/options` — 可以選的設定與預設值

| 欄位 | 說明 |
|---|---|
| `backtest_version`、`versions` | 回測引擎的版本，以及規則、Setup、特徵、回測各模組的版本 |
| `definitions` | 內建的 Setup 定義：`name`、`model`、`timeframe`、`bias_timeframes` |
| `execution_timeframes`、`entry_orders`、`fill_rules` | 撮合的時間框架、進場單種類（`limit` / `market` / `stop`）、成交規則（`touch` / `through`） |
| `defaults` | `execution`、`management`、`account`、`risk`、`decision` 各段的預設值 |
| `limits` | `max_symbols`、`max_definitions`、`max_ai_filters`、`max_partial_targets` |
| `dimensions` | 分組績效可以用的維度 |

### `POST /api/v1/backtests` — 建立回測 🔒

需要 `X-API-Key`。立即回傳 **202** 與建立的工作（`status` 為 `pending`）。

| 欄位 | 必填 | 說明 |
|---|---|---|
| `name` | ✔ | 方便辨識的名稱（可以重複）：英數字開頭，之後可以有英數字與 `_` `.` `-`，最多 64 個字元 |
| `spec` | ✔ | 回測設定，見下表。不認得的欄位會被拒絕 |

`spec`：

| 欄位 | 必填 | 說明 |
|---|---|---|
| `exchange` | ✔ | 交易所（目前是 `okx`） |
| `symbols` | ✔ | 商品，1 ～ 10 個 |
| `start`、`end` | ✔ | 帶時區的時間。只交易成立時間落在 `[start, end)` 的 Setup；`end` 時還沒出場的部位強制平倉 |
| `definitions` | ✔ | Setup 定義，1 ～ 12 個。每一項是內建定義的名稱，或完整的定義內容 |
| `warmup_days` | | `start` 之前多讀幾天的 K 線（預設 90） |
| `smc_configs`、`regime` | | 各時間框架的規則設定、市場狀態的設定（預設值與資料集相同） |
| `execution` | | 撮合與交易成本：`timeframe`、`entry_order`、`fill_rule`、`maker_fee_pct`、`taker_fee_pct`、`slippage_pct`、`spread_pct`、`max_participation_pct`、`max_holding_bars`、`apply_funding`、`stop_entry_offset_r` |
| `management` | | `partial_targets`、`break_even`、`trailing_stop` |
| `account` | | `initial_equity`、`leverage`、`sizing`（`method`、`risk_pct`、`risk_amount`） |
| `risk` | | 帳戶層級的風險限制 |
| `decision` | | 每一筆交易要通過的檢查與篩選 |
| `ai_filters` | | `[{model_id, threshold}]`，最多 4 個 |

每個欄位的意義、範圍與預設值見 BACKTESTING.md 第 3 節與 RISK_MANAGEMENT.md。

```bash
curl -X POST http://127.0.0.1:8000/api/v1/backtests \
  -H "Content-Type: application/json" -H "X-API-Key: $ADMIN_API_KEY" \
  -d '{
    "name": "rule-2026",
    "spec": {
      "exchange": "okx",
      "symbols": ["BTC-USDT-SWAP", "ETH-USDT-SWAP"],
      "start": "2026-01-15T00:00:00Z",
      "end": "2026-12-25T00:00:00Z",
      "definitions": ["sweep_mss_fvg_15m", "silver_bullet_5m"],
      "execution": {"taker_fee_pct": 0.05, "slippage_pct": 0.02},
      "account": {"initial_equity": 10000, "leverage": 3}
    }
  }'
```

寫入稽核紀錄 `backtest.job.request`。錯誤：

| 狀態 | `code` | 情況 |
|---|---|---|
| 401 | `UNAUTHORIZED` | 沒有或錯誤的 `X-API-Key` |
| 422 | `VALIDATION_ERROR` | `name` 或 `spec` 不合規則（包含 taker 手續費或滑價是 0） |
| 422 | `SYMBOL_NOT_FOUND` | 商品不存在 |
| 422 | `MODEL_NOT_FOUND` | `ai_filters` 裡的模型不存在 |
| 422 | `MODEL_NOT_USABLE` | 模型不能用在這份設定上（版本、Setup 定義或規則設定與它訓練時不同；分類模型的門檻不在 0 ～ 1） |
| 429 | `TOO_MANY_ACTIVE_BACKTESTS` | 等待中與執行中的回測已經達到上限（`BACKTEST_MAX_ACTIVE_JOBS`） |
| 503 | `DISPATCH_FAILED` | 工作已建立，但沒有送進佇列（可以用 retry 再送一次） |

### `POST /api/v1/backtests/{job_id}/retry` — 重新執行沒有完成的回測 🔒

需要 `X-API-Key`。失敗的回測回到 `pending` 重新執行；等待中 / 執行中的只是重新派送
（用在 worker 異常、工作卡住的時候）。已經成功的回 409 `BACKTEST_ALREADY_SUCCEEDED`。
寫入稽核紀錄 `backtest.job.retry`。

### `GET /api/v1/backtests` — 回測清單

查詢參數：`status`（`pending` / `running` / `succeeded` / `failed`）、`limit`（1 ～ 200，預設 50）。
最新的在前。每個回測附上每個策略的摘要，可以直接比較：

| 欄位 | 說明 |
|---|---|
| `id`、`name`、`status`、`stage` | `stage` 是 `loading` / `detecting` / `simulating` / `saving`：執行中是目前的階段，失敗時是失敗當下的階段，其餘是空值 |
| `exchange`、`symbols`、`range_start`、`range_end` | 回測的範圍 |
| `spec_fingerprint`、`backtest_version` | 設定的識別碼與回測引擎的版本 |
| `results` | 每個策略的摘要（見下表），基準在最前面；還沒有成功時是空的 |
| `attempts`、`error_message`、`requested_by`、`created_at`、`started_at`、`finished_at` | 工作的狀態 |

`results` 的每一項：

| 欄位 | 說明 |
|---|---|
| `variant`、`label`、`is_baseline` | `rule` 或 `ai:<model_id>`；顯示用的名稱 |
| `model_id`、`threshold` | 模型與門檻；基準是空值 |
| `costs_included` | 固定是 `true` |
| `trade_count`、`net_profit`、`total_return_pct`、`max_drawdown_pct` | 都已扣除成本 |
| `is_small_sample` | 交易不到 30 筆：勝率、平均 R、報酬率的不確定性很大，不能當作策略有效或無效的證據。前端會在策略名稱旁邊標出來，而且這種策略的正報酬不用獲利的顏色 |
| `win_rate`、`profit_factor`、`average_r`、`sharpe` | 算不出來時是空值（不是 0） |
| `verdict` | 與基準相比的結論：`improved` / `worse` / `inconclusive` / `insufficient_data`。**只根據樣本外的期間**；基準是空值 |
| `out_of_sample_from` | 模型看過的期間的結尾（資料集測試段的起點）：這個時刻之後成立的 Setup，模型在訓練時沒有看過。看過的期間從哪裡開始在明細的 `comparison.in_sample_from`；基準或不知道界線時是空值 |
| `in_sample_trades` | 這個策略的交易裡，Setup 成立在模型看過的期間的筆數：`comparison.in_sample_from`（不知道時是最早）到 `out_of_sample_from` 之間。**大於 0 代表上面的績效包含模型看過答案的期間，高估了模型的效果** |
| `checksum` | 結果的雜湊 |

### `GET /api/v1/backtests/{job_id}` — 單一回測

清單的欄位，加上：

| 欄位 | 說明 |
|---|---|
| `spec` | 完整的設定（含補上的預設值與當時各模組的版本） |
| `source_data` | 實際使用的市場資料：每個商品每個時間框架的根數、起訖、缺漏與雜湊，資金費率（`funding_rates` 是公布的費率的筆數、起訖與雜湊；`settlements_checksum` 是實際結算的費率的雜湊），合約規格，規則引擎處理的根數 |
| `source_data_version` | 市場資料的識別碼 |
| `warnings` | 對市場資料的提醒：缺漏、涵蓋範圍（含暖機不足）、資金費率不完整 |
| `results[].metrics` | 完整的績效報告（欄位見 BACKTESTING.md 第 8 節）。`metrics.warnings` 是解讀這個策略的績效時要知道的事。`metrics.orders` 是進場單最後的結果與次數：`filled`、`partially_filled`、`expired`、`invalidated`、`target_before_entry`、`stop_before_entry`、`price_moved`、`insufficient_margin`、`risk_limit`（帳戶層級的風險限制成立時取消）、`end_of_backtest`。`metrics.stop_moves` / `metrics.stop_moves_retraced` 是停損移動的次數與其中「那一根的價格也到過新停損價」的次數 |
| `results[].comparison` | 與基準的比較：`verdict`、`evidence`、`out_of_sample_from`、`in_sample_from`（模型看過的期間的開頭：在這個時刻之前成立的 Setup 也算樣本外，算法見 BACKTESTING.md 第 10.2 節。不知道時是空值，2026-12-26 之前存下來的結果沒有這個欄位）、`in_sample_baseline_trades`、`in_sample_filtered_trades`、`earlier_baseline_trades`、`earlier_filtered_trades`（樣本外的交易裡有幾筆在訓練資料之前，也就是往回測），以及 `all`（整段回測）與 `out_of_sample` 兩份比較（各有 `baseline`、`filtered`、`kept`、`removed`、`added`、`selection_lift`、`average_r_change`、`win_rate_change`、`net_profit_change`、`verdict`）。`kept` / `removed` 是基準的交易裡模型分數達到 / 沒達到門檻的筆數，所以 `kept + added` 不一定等於 `filtered` 的筆數。基準是空值 |

錯誤：404 `NOT_FOUND`。

### `GET /api/v1/backtests/{job_id}/trades` — 逐筆交易

依出場的先後排列。查詢參數：

| 參數 | 說明 |
|---|---|
| `variant` | 哪一個策略，預設 `rule` |
| `symbol`、`direction`（`long` / `short`）、`definition`、`exit_reason` | 篩選 |
| `outcome` | `win`（淨損益 > 0）或 `loss`（淨損益 ≤ 0，含剛好打平的） |
| `limit`（1 ～ 500，預設 100）、`offset` | 分頁；`meta` 有 `total`、`limit`、`offset` |

每一筆：`sequence`、`setup_id`、`symbol`、`definition`、`model`、`timeframe`、`direction`、
`detected_at`、`entry_time`、`exit_time`、`entry_price`、`exit_price`（各次出場依張數加權的平均）、
`contracts`、`notional`、`stop_loss`、`take_profit`、`initial_risk`（1R 的金額）、`gross_pnl`、`fees`、
`slippage_cost`、`funding`、`net_pnl`（= `gross_pnl − fees − slippage_cost − funding`）、`r_gross`、
`r_net`、`exit_reason`、`sessions`、`trend`、`volatility`、`scores`（模型名稱 → 進場決策當下的分數）、
`notes`（撮合時的註記，例如跳空、同一根 K 線同時碰到停損與停利）。

`exit_reason`：`stop_loss`、`break_even_stop`、`trailing_stop`、`take_profit`、`time_limit`、
`end_of_backtest`。

錯誤：404（回測或策略不存在）、409 `BACKTEST_NOT_READY`（回測還沒有成功）。

### `GET /api/v1/backtests/{job_id}/trades/{sequence}` — 單一筆交易

上面的欄位，加上 `fills`（每一次成交：時間、種類、張數、成交價、沒有滑價時的價格、手續費、
是不是吃單、註記）與 `setup`（Setup 成立當下規則引擎的輸出：條件與依據——為什麼進場）。
查詢參數：`variant`。

### `GET /api/v1/backtests/{job_id}/equity` — 權益曲線與回撤

查詢參數：`variant`。最多約 2,000 個點；每個點是一段時間：`time`、`balance`（已實現的餘額）、
`equity`（餘額加未實現損益，這一段最後的值）、`equity_low`（這一段最低的權益）、
`drawdown_pct`（這一段最深的回撤）。

### `GET /api/v1/backtests/{job_id}/metrics` — 分組績效

查詢參數：`variant`、`dimension`（`overall`、`direction`、`symbol`、`definition`、`session`、
`trend`、`volatility`、`month`、`exit_reason`；不給就是全部）。

每一列：`dimension`、`key`、`trades`、`wins`、`losses`、`win_rate`、`win_rate_low`、`win_rate_high`
（95% 區間）、`net_profit`、`gross_profit_before_costs`、`fees`、`slippage`、`funding`、
`profit_factor`、`expectancy`、`average_r`、`average_r_before_costs`、`total_r`、`average_win_r`、
`average_loss_r`、`average_holding_seconds`、`is_small_sample`（不到 30 筆，統計量只能當作參考）。

---

## 8. Paper Trading（模擬交易）

概念、時間的規則、留下的紀錄與限制見 [`PAPER_TRADING.md`](../backtesting/PAPER_TRADING.md)。這裡只說明 API 的用法。

**運作方式：**

- 一個**模擬交易**（session）= 一個模擬帳戶 + 一個不可變的策略版本。`session_id` 就是帳戶的 id。
- **只有模擬**：只讀取公開的市場資料，成交全部是在資料庫裡模擬的。`mode` 固定是 `paper`，
  `GET /options` 的 `live_trading_enabled` 固定是 `false`——系統沒有實盤下單的程式碼。
- 帳戶由 worker 在背景處理，排程每隔 `tick_interval_seconds`（預設 60 秒）觸發一次。**`worker` 與 `scheduler`
  兩個服務都要在執行**，帳戶才會前進；API 不會阻塞等待處理。
- 成交只發生在**已經收盤**的撮合 K 線上。帳戶的數字是「處理到 `as_of`」那一刻的，不是即時報價。
- **所有金額都已扣除交易成本**（手續費、滑價與點差、資金費率），撮合規則與回測相同。
- 查詢帳本的端點（`/positions`、`/trades`、`/performance`、`/signals`、`/orders`、`/transactions`、`/equity`）
  可以用查詢參數 `session_id` 指定帳戶；**省略時是最近建立的那一個**。一個帳戶都沒有時回 404。
- 目前**沒有**刪除帳戶的 API，也沒有手動下單、手動平倉或修改停損的 API。

### `GET /api/v1/paper-trading/options` — 可以選的內容、預設值與上限

| 欄位 | 說明 |
|---|---|
| `strategy` | 與 `GET /backtests/options` 相同的內容：內建的 Setup 定義、撮合時間框架、進場單種類、各段的預設值、各模組的版本 |
| `limits` | `max_running_sessions`（同時進行的上限）、`default_session_days`、`max_session_days`、`max_ai_filters`（固定是 1） |
| `tick_interval_seconds` | 排程每隔幾秒處理一次 |
| `live_trading_enabled` | 固定是 `false` |

### `POST /api/v1/paper-trading/start` — 開始模擬交易 🔒

需要 `X-API-Key`。立即回傳 **201** 與建立的帳戶（`status` 是 `running`，`as_of` 是空值）。
`meta.dispatched` 是 `false` 時代表沒能馬上通知 worker（佇列連不上）：帳戶已經建立，會等到下一輪排程才被處理。

| 欄位 | 必填 | 說明 |
|---|---|---|
| `name` | ✔ | 模擬交易的名稱，也是策略的名稱：英數字開頭，之後可以有英數字與 `_` `.` `-`，最多 64 個字元。同名、設定相同的沿用同一個策略版本；設定不同就是新的版本。**同名的模擬交易同時只能有一個在進行中** |
| `spec` | ✔ | 策略設定：與回測的 `spec` 相同（見第 7 節），但**不可以有 `start` 與 `end`**，而且 `ai_filters` 最多一個。不認得的欄位會被拒絕；taker 手續費或滑價是 0 會被拒絕 |
| `max_days` | | 最多進行幾天（預設 `PAPER_DEFAULT_SESSION_DAYS` = 30，上限 `PAPER_MAX_SESSION_DAYS` = 90）。到期自動停止 |

從啟動之後的第一根撮合 K 線開始交易（`started_at`）：啟動之前已經發生的行情只用來暖機，不會被交易。

```bash
curl -X POST http://127.0.0.1:8000/api/v1/paper-trading/start \
  -H "Content-Type: application/json" -H "X-API-Key: $ADMIN_API_KEY" \
  -d '{
    "name": "live-rule-v1",
    "spec": {
      "exchange": "okx",
      "symbols": ["BTC-USDT-SWAP", "ETH-USDT-SWAP"],
      "definitions": ["sweep_mss_fvg_15m", "order_block_retest_1h"]
    },
    "max_days": 30
  }'
```

回應（節錄；這是開發環境裡實際的帳戶）：

```json
{
  "success": true,
  "data": {
    "id": "328ff929-ba6d-4e5c-8c9b-ca3b51dafd72",
    "name": "live-ai-lgbm-v1",
    "mode": "paper",
    "status": "running",
    "stop_reason": null,
    "exchange": "okx",
    "symbols": ["BTC-USDT-SWAP", "ETH-USDT-SWAP"],
    "execution_timeframe": "5m",
    "strategy": {
      "name": "live-ai-lgbm-v1",
      "version": 1,
      "version_id": "41891cda-3461-484c-acae-ffa4b3c7e785",
      "fingerprint": "0abf52491a74b577",
      "rule_version": "1.0.0",
      "setup_version": "1.0.0",
      "feature_version": "1.0.0",
      "engine_version": "1.1.0",
      "model_id": "90bf1bc3-2143-46e9-bb62-593908f5b35a",
      "threshold": 0.4
    },
    "initial_equity": 10000.0,
    "balance": 10000.0,
    "equity": 10000.0,
    "total_return_pct": 0.0,
    "started_at": "2026-12-26T07:40:00Z",
    "expires_at": "2027-01-25T07:40:00Z",
    "as_of": null,
    "waiting_for": null,
    "ticks": 0,
    "consecutive_failures": 0,
    "error_message": null,
    "requested_by": "admin"
  },
  "error": null,
  "meta": { "dispatched": true }
}
```

寫入稽核紀錄 `paper.session.start`（帳戶、商品、Setup 定義、模型、期限、開始與到期的時間、策略的版本與識別碼）。錯誤：

| 狀態 | `code` | 情況 |
|---|---|---|
| 401 | `UNAUTHORIZED` | 沒有或錯誤的 `X-API-Key` |
| 422 | `VALIDATION_ERROR` | `name`、`spec` 或 `max_days` 不合規則：含 `start` / `end`、成本是 0、超過一個模型、不認得的欄位、`max_days` 超過上限 |
| 422 | `VALIDATION_ERROR` | 這份設定跑到期限以前，一次重算要讀取的 K 線會超過 `BACKTEST_MAX_BARS`（暖機 + 整段期間，每個商品 × 每個時間框架）。訊息會寫出預估的根數 |
| 422 | `SYMBOL_NOT_FOUND` | 商品不存在 |
| 422 | `MODEL_NOT_FOUND` / `MODEL_NOT_USABLE` | 模型不存在 / 不能用在這份設定上（條件與回測相同） |
| 429 | `TOO_MANY_PAPER_SESSIONS` | 進行中的模擬交易已經達到上限 |
| 409 | `PAPER_SESSION_ALREADY_RUNNING` | 同名的模擬交易還在進行中 |
| 409 | `MARKET_DATA_NOT_READY` | 商品沒有合約規格，或某個要用到的時間框架完全沒有已收盤的 K 線。訊息會說明缺的是哪一個 |

使用沒有通過啟用檢查的模型**不會被拒絕**，但帳戶的 `warnings` 會明白標示。

同時送出的開始請求會一個一個處理：名額與名稱的檢查看得到前一個請求的結果，不會因為同時送出而超過名額或出現兩個同名的帳戶。

### `POST /api/v1/paper-trading/stop` — 停止模擬交易 🔒

需要 `X-API-Key`。回傳 **202** 與帳戶（`status` 是 `stopping`）。worker 下一次處理時照常處理到 `as_of`，
然後把部位以最後一根的收盤價平倉、取消還沒成交的進場單（原因都是 `session_end`），帳戶變成 `stopped`
（`stop_reason` 是 `requested`）。**worker 沒有在執行時，帳戶會停在 `stopping`。**
停止時的處理連續失敗 3 次時帳戶變成 `failed`：平倉與取消沒有完成，`error_message` 會寫明原因。

| 欄位 | 必填 | 說明 |
|---|---|---|
| `session_id` | | 要停止哪一個。省略時停止唯一進行中的那一個 |

已經是 `stopping` 的帳戶再停一次會回同樣的 202，不改變任何狀態，也不再寫一筆稽核紀錄（只會再通知 worker 一次）。
第一次要求停止時寫入稽核紀錄 `paper.session.stop`。錯誤：

| 狀態 | `code` | 情況 |
|---|---|---|
| 401 | `UNAUTHORIZED` | 沒有或錯誤的 `X-API-Key` |
| 404 | `NOT_FOUND` | 指定的帳戶不存在；或沒有指定、也沒有任何進行中的模擬交易 |
| 409 | `PAPER_SESSION_NOT_ACTIVE` | 指定的帳戶已經結束（`stopped` 或 `failed`） |
| 409 | `PAPER_SESSION_AMBIGUOUS` | 沒有指定 `session_id`，而進行中的模擬交易不只一個 |

### `GET /api/v1/paper-trading/sessions` — 模擬交易清單

查詢參數：`status`（`running` / `stopping` / `stopped` / `failed`）、`limit`（1 ～ 200，預設 50）。最新的在前。

| 欄位 | 說明 |
|---|---|
| `id`、`name`、`mode` | `mode` 固定是 `paper` |
| `status`、`stop_reason` | `running` / `stopping` / `stopped` / `failed`；停止的原因是 `requested` / `expired` / `depleted` |
| `exchange`、`symbols`、`execution_timeframe` | |
| `strategy` | 策略版本：`name`、`version`、`version_id`、`fingerprint`、`rule_version`、`setup_version`、`feature_version`、`engine_version`、`model_id`、`threshold` |
| `initial_equity`、`balance`、`equity`、`total_return_pct` | `as_of` 那一刻的餘額（已實現）、權益（含未實現損益）與報酬率；都已扣除成本 |
| `started_at`、`expires_at` | 從哪一刻開始交易、到哪一刻自動停止 |
| `as_of` | 已經處理到的時刻（某一根撮合 K 線的收盤時間）；還沒處理過任何一根時是空值 |
| `waiting_for` | 已經該有、但還沒進資料庫的那一筆市場資料；沒有在等時是空值 |
| `ticks`、`last_tick_at`、`last_advanced_at` | 處理過幾次、最近一次處理、最近一次 `as_of` 往前推進的時間 |
| `consecutive_failures`、`error_message` | 連續幾次處理失敗（重算或寫入出錯；行情來源暫時連不上不算）。成功一次就歸零，到上限（`PAPER_MAX_CONSECUTIVE_FAILURES`，預設 30；正在停止或已到期的是 3）時帳戶變成 `failed`。`error_message` 是最近一次的問題或 `failed` 的原因 |
| `requested_by`、`stop_requested_by`、`stop_requested_at`、`created_at`、`stopped_at` | |

### `GET /api/v1/paper-trading/sessions/{session_id}` — 單一模擬交易

清單的欄位，加上：

| 欄位 | 說明 |
|---|---|
| `spec` | 完整的策略設定（含補上的預設值與當時各模組的版本） |
| `model` | 使用的模型：`id`、`name`、`version`、`task`、`algorithm`、`passed_gates`（有沒有通過啟用檢查）；純規則策略是空值 |
| `snapshot` | 帳戶快照，見 `/performance` |
| `performance` | 績效報告，見 `/performance` |
| `source_data` | 最近一次重算使用的市場資料摘要（範圍、每個商品每個時間框架的根數與雜湊、`data_version`） |
| `warnings` | 對市場資料與模型的提醒（缺漏、資金費率不完整、模型沒有通過啟用檢查、進出場方式與模型的標籤不同…） |
| `history_checksum` | 到 `as_of` 為止所有紀錄的雜湊 |

錯誤：404 `NOT_FOUND`。

### `GET /api/v1/paper-trading/performance` — 帳戶快照與績效

查詢參數：`session_id`。

| 欄位 | 說明 |
|---|---|
| `session_id`、`status`、`as_of` | |
| `costs_included` | 固定是 `true` |
| `is_small_sample` | 已經出場的交易不到 30 筆：勝率、平均 R、報酬率的不確定性很大，**不能當作策略有效或無效的證據** |
| `snapshot` | 帳戶在 `as_of` 的樣子（見下表）；還沒處理過任何一根 K 線時是空值 |
| `metrics` | 績效報告：欄位與回測的 `results[].metrics` 相同（BACKTESTING.md 第 8 節），範圍是 `started_at` 到 `as_of`。`final_equity`、`net_profit`、`total_return_pct` 與年化的比率**包含還持有的部位的未實現損益**（與 `snapshot` 的權益一致）；交易統計（勝率、獲利因子、平均 R）、成本拆分（`costs`）與未扣成本的對照數字（`total_return_before_costs_pct`、`gross_profit_before_costs`）只算已經出場的交易，它們的淨損益另外放在 `closed_net_profit`；還持有部位時，未扣成本的數字不能直接和 `total_return_pct` 相減。一筆交易都還沒出場時，`warnings` 與 `unavailable` 寫的是「沒有已經出場的交易」。`orders` 裡停止時取消的進場單叫 `session_end` |
| `warnings` | 同帳戶的 `warnings` |

`snapshot`：

| 欄位 | 說明 |
|---|---|
| `as_of`、`initial_equity`、`balance`、`equity` | |
| `unrealized_pnl`、`realized_pnl`、`total_pnl`、`total_return_pct` | 未實現 = 權益 − 餘額；已實現 = 餘額 − 起始資金 |
| `day`、`day_start_equity`、`daily_pnl`、`daily_pnl_pct` | 當日（UTC）損益：權益減去今天第一次觀察到的權益 |
| `used_margin`、`available_margin` | |
| `open_positions`、`pending_orders`、`closed_positions` | 筆數 |
| `exposure` | `open_notional`、`pending_notional`、`open_risk`、`pending_risk`、`exposure_pct`，以及每一筆的明細 `items` |
| `risk` | 風險引擎的狀態：`peak_equity`、`drawdown_pct`、`daily_loss_pct`、`consecutive_losses`、`halted_at`、`blocked_by` / `blocked_detail`（帳戶現在不可以開新倉的原因；可以開倉時是空值） |

### `GET /api/v1/paper-trading/positions` — 還持有的部位

查詢參數：`session_id`。依進場的先後排列。

每一筆：`setup_id`、`symbol`、`definition`、`model`、`timeframe`、`direction`、`detected_at`、`entry_time`、
`entry_price`、`initial_contracts`、`contracts`（還持有的張數）、`notional`、`initial_stop_loss`、
`stop_loss`（目前的停損）、`take_profit`、`initial_risk`（1R 的金額）、`fees`、`funding`（到目前為止）、
`mark_price`（`as_of` 那一根的收盤價）、`unrealized_pnl`（只算價差：不含之後出場的成本，也不含這個部位已經付的 `fees` 與 `funding`——那些在成交時就從餘額扣掉了）、`holding_deadline`、
`sessions`、`trend`、`volatility`、`scores`、`notes`。

### `GET /api/v1/paper-trading/trades` — 已經出場的交易

查詢參數：`session_id`、`limit`（1 ～ 500，預設 100）、`offset`；`meta` 有 `total`、`limit`、`offset`。最後出場的在前。

每一筆：部位的欄位（`mark_price`、`unrealized_pnl`、`holding_deadline` 除外），加上 `sequence`（依出場的先後編號）、
`exit_time`、`exit_price`、`gross_pnl`、`slippage_cost`、`net_pnl`（= `gross_pnl − fees − slippage_cost − funding`）、
`r_gross`、`r_net`、`exit_reason`。

`exit_reason`：`stop_loss`、`break_even_stop`、`trailing_stop`、`take_profit`、`time_limit`，
以及 `session_end`（模擬交易停止時的強制平倉，不是策略自己的出場）。

### `GET /api/v1/paper-trading/trades/{sequence}` — 單一筆交易

上面的欄位，加上 `fills`（每一次成交）與 `signal`（進場當下的 Setup 與決策，欄位同 `/signals/{setup_id}`——為什麼進場）。
查詢參數：`session_id`。錯誤：404。

### `GET /api/v1/paper-trading/signals` — 每一個 Setup 與當時的決策

查詢參數：`session_id`、`action`（`buy` / `sell` / `wait` / `reject`）、`limit`、`offset`。最新的在前。
**沒有進場的 Setup 也都在裡面。**

每一筆：`setup_id`、`symbol`、`definition`、`definition_version`、`model`、`timeframe`、`direction`、
`setup_status`（規則引擎的判定：`valid` / `rejected` / `excluded`）、`detected_at`、`expires_at`、
`action`、`reason`（沒有進場的原因；有進場時是空值）、`entry_price`、`stop_loss`、`take_profit`、
`contracts`、`notional`、`margin`、`risk_amount`、`risk_budget`（算得出部位大小時才有）、
`score`、`threshold`、`scored_by`（模型的分數、門檻、模型的名稱與版本；純規則策略是空值）、
`sessions`、`trend`、`volatility`。

`action`：`buy` / `sell` 是送出了進場單；`wait` 是帳戶目前的狀態不允許（例如已經有部位、風險限制成立），
之後**不會**重新評估；`reject` 是這筆交易本身沒有通過檢查（規則、風報比、停損、模型門檻…）。

### `GET /api/v1/paper-trading/signals/{setup_id}` — 單一訊號

上面的欄位，加上 `checks`（決策依序做過的每一項檢查：名稱、有沒有通過、說明）、`risk_checks`（風險引擎的每一項限制）、
`setup`（Setup 成立當下規則引擎的輸出：條件與依據）、`features`（成立當下的特徵，也就是模型看到的輸入）。
查詢參數：`session_id`。錯誤：404。

### `GET /api/v1/paper-trading/orders` — 模擬的進場單

查詢參數：`session_id`、`status`、`limit`、`offset`。最新的在前。

每一筆：`setup_id`、`symbol`、`direction`、`order_type`（`limit` / `market` / `stop`）、`price`、`stop_loss`、
`take_profit`、`contracts`、`risk_amount`、`submitted_at`、`deadline`（到這一刻還沒成交就取消）、`status`、`closed_at`。

`status`：`pending`，或它的結局——`filled`、`partially_filled`、`expired`、`invalidated`、`risk_limit`、
`target_before_entry`、`stop_before_entry`、`price_moved`、`insufficient_margin`、`session_end`。

### `GET /api/v1/paper-trading/transactions` — 餘額的每一筆變動

查詢參數：`session_id`、`limit`、`offset`。最新的在前。每一次模擬成交與每一次資金費率結算各一筆；
`amount` 全部加起來就是「餘額 − 起始資金」。

每一筆：`sequence`、`time`（那一根撮合 K 線的收盤時間，或資金費率的結算時間）、`kind`（`entry`、出場的原因，或 `funding`）、
`setup_id`、`symbol`、`contracts`、`price`（已含滑價與點差）、`reference_price`（沒有滑價時的價格）、`is_taker`、
`fee`、`rate`（資金費率才有）、`amount`（餘額的變化）、`note`。

### `GET /api/v1/paper-trading/equity` — 權益曲線與回撤

查詢參數：`session_id`。最多約 2,000 個點，欄位與回測的 `/equity` 相同
（`time`、`balance`、`equity`、`equity_low`、`drawdown_pct`）。

---

## 9. Agents 與 Knowledge（V2：LLM 審查）

LLM 只在 worker 裡執行，只能產生「核准 / 不核准」的紀錄。要量測它有沒有用，建立一個以
`llm_reviews: [{"review_set_id": "..."}]` 引用審查的回測；回測只重播紀錄，不呼叫 LLM。
每個策略的摘要多了兩個欄位：`decision_mode`（`RULE_BASED` / `ML_ASSISTED` / `LLM_HYBRID`）與 `review_set_id`。

| Endpoint | 說明 |
|---|---|
| `GET /api/v1/agents/options` | 是否啟用、供應商、模型、是不是離線 provider、上限 |
| `POST /api/v1/agents/review-sets` 🔒 | 建立審查：`name`、`spec`（回測設定，不含 `llm_reviews`）、`pipeline`（`multi_agent` / `single_agent`）、`disabled_sources`（關掉 `memory`、`knowledge`，做對照組用）、`max_setups`（預設 100）、`max_total_tokens`（預設 5,000,000）。回 202。**使用真正的 LLM 會產生費用** |
| `POST /api/v1/agents/review-sets/{id}/retry` 🔒 | 接著做沒有完成的審查；做過的 Setup 不會再問一次。prompt、知識庫、工具、市場資料、模型或 effort 變過就會失敗並說明 |
| `GET /api/v1/agents/review-sets` | 清單（`status`、`limit`） |
| `GET /api/v1/agents/review-sets/{id}` | 設定、進度（`reviewed_count` / `setup_count`）、固定的版本、token 用量、估計費用 |
| `GET /api/v1/agents/review-sets/{id}/runs` | 每個 Setup 的結論（`outcome` = `approve` / `wait` / `reject` / `abstain`、`limit`、`offset`） |
| `GET /api/v1/agents/runs/{id}` | 一個 Setup 的完整紀錄：市場快照、每個 Agent 的報告與可見的對話、每一次工具呼叫 |
| `GET /api/v1/agents/review-sets/compare?ids=&ids=` | 比較 2～6 份同一設定的審查（第一份是基準）：條件的差異、品質、交易。不呼叫 LLM。判讀方式見 [LLM_EVALUATION.md](../training/LLM_EVALUATION.md) |
| `POST /api/v1/agents/evaluations` 🔒 | 用固定的題庫測目前的 LLM：`name`、`pipeline`（預設 `single_agent`）、`repeats`（1～5，預設 1）、`max_total_tokens`（預設 1,000,000）。回 202。**使用真正的 LLM 會產生費用** |
| `POST /api/v1/agents/evaluations/{id}/retry` 🔒 | 接著做沒有完成的評估；做完的題目不會再問一次 |
| `GET /api/v1/agents/evaluations`、`/{id}` | 清單（`limit`）；單一評估的總結（`summary.verdict` = `passed` / `failed` / `incomplete`）與每一題的紀錄 |
| `POST /api/v1/agents/observations` 🔒 | 請 LLM 旁觀一個進行中的模擬交易：`account_id`、`name`、`pipeline`（預設 `single_agent`）、`disabled_sources`、`max_setups`（預設 100）、`max_total_tokens`（預設 3,000,000）。回 201。不影響帳戶。**使用真正的 LLM 時，之後每個新的 Setup 都會產生費用**，直到停止、帳戶結束或用完上限 |
| `POST /api/v1/agents/observations/{id}/stop`、`/resume` 🔒 | 停止（不能恢復）；恢復 `failed` 的旁觀（停下來的期間到期的 Setup 記成錯過） |
| `GET /api/v1/agents/observations`、`/{id}` | 清單（`limit`）；單一旁觀的進度、`missed_count` 與成績（`trading`：聽 LLM 的和全部照做、全部不做比較）。每一筆判斷用 `/agents/review-sets/{id}/runs` 查 |
| `POST /api/v1/knowledge/sources` 🔒 | 匯入一份 Markdown，狀態是 `pending`；`findings` 列出清理掉的可疑內容 |
| `POST /api/v1/knowledge/sources/{id}/approve` 🔒 | 核准之後才檢索得到 |
| `POST /api/v1/knowledge/sources/{id}/revoke` 🔒 | 不再被檢索；紀錄保留 |
| `GET /api/v1/knowledge/sources`、`/{id}` | 清單；單一來源與所有段落 |
| `GET /api/v1/knowledge/search?q=&as_of=&top_k=` | 與 Agent 使用的檢索相同；`dated` 來源在 `available_at` 之前查不到 |

---

## 10. Memory（V2：交易記憶與反思）

案例由系統自動產生，不能由 API 新增或修改：LLM 審查過而且結果已知的 Setup（`origin=review`，假設照計畫下單的結果），
以及模擬交易已出場的部位（`origin=paper`，排程每一輪補上）。反思只是文字，不會改變規則、模型或策略。

| Endpoint | 說明 |
|---|---|
| `GET /api/v1/memory/episodes` | 案例清單，決策時間最新的在前（`origin`、`definition`、`limit`、`offset`） |
| `GET /api/v1/memory/episodes/{id}` | 當時的決定（`original`，不含事後才知道的事）、後來的結果（`result`）、版本與反思 |
| `GET /api/v1/memory/search?q=` | 與 Agent 的 `search_memory` 相同（`as_of`、`setup_type`、`trend`、`top_k`）。`summary` 是全部符合案例的統計。離線 provider 的決定預設不列入，`include_simulated=true` 才會 |
| `POST /api/v1/memory/episodes/{id}/reflections` 🔒 | 請 Reflection Agent 檢討一個案例（202）。內容是 `{"max_total_tokens": 100000}`，可省略欄位。**使用真的 LLM 時要花錢** |
| `POST /api/v1/memory/reflections/{id}/retry` 🔒 | 重試失敗的反思；只能用剩下的 token |
| `POST /api/v1/memory/reflections/{id}/approve` 🔒 | 核准草稿，可附 `{"note": "…"}`（會一起被檢索到）。核准之後才檢索得到 |
| `POST /api/v1/memory/reflections/{id}/reject` 🔒 | 退回草稿，可附 `note`；紀錄保留 |
| `POST /api/v1/memory/reflections/{id}/revoke` 🔒 | 撤回已核准的反思；紀錄保留 |
| `GET /api/v1/memory/reflections`、`/{id}` | 清單（`episode_id`、`review_status`、`limit`）；單一反思的報告、對話與工具呼叫 |

`approve`、`reject` 沒有補充時也要送出 `{}`。

---

## 11. Monitoring（監控與警示）

檢查由排程觸發的 worker 進行，API 只讀取結果。檢查的條件見 [`DEPLOYMENT.md`](../operations/DEPLOYMENT.md)「監控與警示」。

| Endpoint | 說明 |
|---|---|
| `GET /api/v1/monitoring` | `checks`（每一項檢查的結果）、`alerts`（進行中的警示，`critical` 在前）、`unacknowledged_count`、`notifications_enabled`。**`is_stale` 是 true 時監控本身停了，沒有警示不代表沒有問題** |
| `GET /api/v1/monitoring/patterns` | 每種型態最近一次的每週結果：`status`（`holding` 仍比隨機好、`unclear` 區間包含 0、`worse` 明顯變差、`insufficient` 樣本不足）、`difference`、`low`、`high`、`baseline_difference`、`z_score`。還沒有算過時是空的 |
| `GET /api/v1/monitoring/models` | 最近一週的模型漂移：每個模型的 `inputs`、`outputs`（`status` 是 `stable`、`drifted`、`insufficient` 或 `not_checked`；`score` 超過 `limit` 才算明顯不同）、`sample_count`、`problems`、`performance`。還沒有算過時 `data` 是 null。見 [`MODEL_DRIFT.md`](../concepts/MODEL_DRIFT.md) |
| `GET /api/v1/monitoring/alerts/resolved` | 已經恢復的警示，最近恢復的在前；`limit`（預設 20，最多 100）、`offset`，總筆數在 `meta.total` |
| `POST /api/v1/monitoring/alerts/{id}/acknowledge` 🔒 | 標示為看過了；重複呼叫不改變是誰、什麼時候看的 |
| `POST /api/v1/monitoring/test-notification` 🔒 | 送出一則測試通知。沒有設定 `ALERT_WEBHOOK_URL` 時 409 `NOTIFICATIONS_NOT_CONFIGURED`；對方沒有收下時 502 `NOTIFICATION_FAILED` |

---

## 12. Research（策略研究）

流程、評分方式與限制見 [`RESEARCH_LAB.md`](../concepts/RESEARCH_LAB.md)。結果不會改變規則、策略或模擬交易。

| Endpoint | 說明 |
|---|---|
| `GET /api/v1/research/catalog` | 可以用的型態、時間框架、特徵（含上下限）、檢驗標準、已經試過幾組（`used_trials`，包含登記系統之外做過的）、草案佔用幾組（`reserved_trials`）、封存資料打開過沒有 |
| `POST /api/v1/research/experiments` 🔒 | 登記並排入背景執行（202）。`name`、`hypothesis`（10～2000 字）、`pattern`、`timeframe`、`variants`（1～10 組，每組 0～3 個 `{feature, op, value}`；空的代表型態本身）。內容相同 409 `EXPERIMENT_ALREADY_REGISTERED`；超過上限 409 `TRIAL_BUDGET_EXCEEDED` |
| `GET /api/v1/research/experiments` | 所有實驗，含沒有通過的；`limit` 預設 50、最多 200 |
| `GET /api/v1/research/experiments/{id}` | 登記的內容與結果；`results` 與 `variants` 的順序相同 |
| `POST /api/v1/research/experiments/{id}/retry` 🔒 | 重跑沒有完成的實驗；不算新的嘗試 |
| `GET /api/v1/research/holdout` | 封存資料的驗收結果；還沒有打開時 `data` 是 null |
| `POST /api/v1/research/holdout` 🔒 | **只能做一次。** `experiment_ids`（1～20 個，都要有通過的條件）與 `confirm: true`。已經打開過 409 `HOLDOUT_ALREADY_USED`；不符合條件 409 `RESEARCH_NOT_ALLOWED` |
| `POST /api/v1/research/holdout/retry` 🔒 | 驗收沒有跑完時重跑；送驗的條件不能換 |
| `POST /api/v1/research/proposals` 🔒 | 請本機的 LLM 寫一份研究草案，背景執行（202）。`focus` 選填（2～200 字）。不是本機模型、或已經有一份正在寫時 409 `PROPOSAL_CONFLICT` |
| `GET /api/v1/research/proposals` | 所有草案，含被擋下與退回的；`limit` 預設 50、最多 200 |
| `GET /api/v1/research/proposals/{id}` | 一份草案，加上提示的雜湊與對話紀錄 |
| `POST /api/v1/research/proposals/{id}/register` 🔒 | **只登記，不執行。** `note` 選填（最多 2000 字）。登記前會再檢查一次；不能登記時 409 `PROPOSAL_CONFLICT` |
| `POST /api/v1/research/proposals/{id}/reject` 🔒 | 退回草案，紀錄會保留；只有 `review_status` 是 `draft` 的可以審核 |

沒有修改、刪除實驗的 API。

---

## 13. 尚未實作的 endpoint

以下為規格書要求、但**目前不存在**的 API，會在對應階段加入本文件：

| 分類 | 階段 |
|---|---|
