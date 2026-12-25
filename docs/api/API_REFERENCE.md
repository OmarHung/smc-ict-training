# API Reference

> 只列出**已實作**的 endpoint。完整且永遠與程式碼同步的規格，請以執行中服務的 OpenAPI 為準：
>
> - Swagger UI：`http://127.0.0.1:8000/docs`
> - OpenAPI JSON：`http://127.0.0.1:8000/openapi.json`

最後更新：2026-12-26（Phase 2）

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

### 錯誤代碼

| HTTP | `error.code` | 說明 |
|---|---|---|
| 401 | `UNAUTHORIZED` | 缺少或無效的 `X-API-Key` |
| 404 | `NOT_FOUND` / `HTTP_404` | 資源或路由不存在 |
| 422 | `VALIDATION_ERROR` | 參數驗證失敗；`details` 為欄位錯誤清單 |
| 429 | `RATE_LIMITED` | 超過速率限制（預設每個來源每分鐘 600 次，`RATE_LIMIT_PER_MINUTE` 可調） |
| 500 | `INTERNAL_ERROR` | 未預期的錯誤；細節只寫入伺服器日誌 |
| 503 | `ADMIN_KEY_NOT_CONFIGURED` | 伺服器未設定 `ADMIN_API_KEY`，寫入類操作一律停用 |
| 503 | `DISPATCH_FAILED` | 背景工作無法排入佇列（Redis 或 worker 異常）；對應的工作會被標記為 `failed`，不會假裝已排入 |

### 權限

- 讀取（GET）不需要金鑰。
- 寫入類與高風險操作需要標頭 `X-API-Key: <ADMIN_API_KEY>`。
- 透過前端操作時，金鑰由 Next.js server-side proxy 附加，瀏覽器不會取得金鑰。

目前需要金鑰的 endpoint：`POST /api/v1/market/sync`。每次呼叫都會寫入一筆稽核紀錄（`audit_logs`）。

### 時間與時間框架

- 所有時間都是 UTC 的 ISO-8601 字串（結尾 `Z`）。
- **傳入的時間必須帶時區**（例如 `2026-12-01T00:00:00Z` 或 `…+08:00`）；沒有時區的時間會被拒絕（422），系統不會自行假設時區。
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
| `backfill` 沒有 `start`、`incremental` 帶了 `start`、`start` 晚於現在、時間沒有時區、`end` ≤ `start`、時間框架不支援、清單超過上限、`mode` 不是 `backfill` / `incremental` | 422 `VALIDATION_ERROR` |
| 標的或交易所不存在 | 404 `NOT_FOUND`（不會建立任何工作） |
| 無法排入背景佇列 | 503 `DISPATCH_FAILED`。第一個工作派送失敗後不再嘗試其餘的工作：尚未派送的工作全部標記為 `failed`（`error_message` 為「無法派送到背景工作佇列」），在此之前已派送成功的工作不受影響 |

### `GET /api/v1/market/sync-jobs` — 同步工作清單

| 參數 | 說明 |
|---|---|
| `status` | 選填：`pending` / `running` / `succeeded` / `failed` |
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

## 4. 尚未實作的 endpoint

以下為規格書要求、但**目前不存在**的 API，會在對應階段加入本文件：

| 分類 | 階段 |
|---|---|
| `/api/v1/analysis/*` | 3 |
| `/api/v1/datasets/*` | 4 |
| `/api/v1/training/*`、`/api/v1/models/*` | 5 |
| `/api/v1/backtests/*` | 6 |
| `/api/v1/paper-trading/*` | 7 |
