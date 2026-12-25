# API Reference

> 只列出**已實作**的 endpoint。完整且永遠與程式碼同步的規格，請以執行中服務的 OpenAPI 為準：
>
> - Swagger UI：`http://127.0.0.1:8000/docs`
> - OpenAPI JSON：`http://127.0.0.1:8000/openapi.json`

最後更新：2026-12-26（Phase 3）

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
| 409 | `RUN_NOT_READY` | 指定的分析尚未完成或已失敗，沒有可用的結果 |
| 409 | `RUN_ALREADY_SUCCEEDED` | 要重新執行的分析已經完成 |
| 422 | `VALIDATION_ERROR` | 參數驗證失敗；`details` 為欄位錯誤清單 |
| 422 | `NO_CANDLES` | 要分析的範圍內沒有已收盤的 K 線 |
| 422 | `TOO_MANY_BARS` | 要分析的 K 線超過單次分析的上限（`ANALYSIS_MAX_BARS`） |
| 429 | `RATE_LIMITED` | 超過速率限制（預設每個來源每分鐘 600 次，`RATE_LIMIT_PER_MINUTE` 可調） |
| 500 | `INTERNAL_ERROR` | 未預期的錯誤；細節只寫入伺服器日誌 |
| 503 | `ADMIN_KEY_NOT_CONFIGURED` | 伺服器未設定 `ADMIN_API_KEY`，寫入類操作一律停用 |
| 503 | `DISPATCH_FAILED` | 背景工作無法排入佇列（Redis 或 worker 異常）；沒送出的工作會被標記為 `failed`，不會假裝已排入。`details` 為 `{"dispatched": [...], "not_dispatched": [...]}`（工作的 id） |

### 權限

- 讀取（GET）不需要金鑰。
- 寫入類與高風險操作需要標頭 `X-API-Key: <ADMIN_API_KEY>`。
- 透過前端操作時，金鑰由 Next.js server-side proxy 附加，瀏覽器不會取得金鑰。

目前需要金鑰的 endpoint：`POST /api/v1/market/sync`、`POST /api/v1/analysis/run`、
`POST /api/v1/analysis/runs/{run_id}/retry`。每次呼叫都會寫入一筆稽核紀錄（`audit_logs`）。

### 名稱的格式

所有 endpoint 的 `symbol` 與 `exchange`（不論在查詢字串或 JSON 內）都只接受下列字元，其他一律回 422：

| 參數 | 允許的內容 | 長度 |
|---|---|---|
| `symbol` | 英數字開頭，之後可以有英數字與 `.` `_` `:` `/` `-` | 1–64 |
| `exchange` | 英數字開頭，之後可以有英數字與 `_` `-` | 1–32 |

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
- worker 在分析途中被強制結束時，那次分析會停在 `running`。worker 下次啟動時會把這類分析標記為
  `failed`（`error_message` 說明是執行中斷），之後可以重新執行。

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
| `pending` / `running` | 只重新派送，狀態不變。用在訊息遺失、或 worker 中斷後還沒重啟的情況。分析確實還在執行時，這次派送會被 worker 略過，不會重複執行 |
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

---

## 5. 尚未實作的 endpoint

以下為規格書要求、但**目前不存在**的 API，會在對應階段加入本文件：

| 分類 | 階段 |
|---|---|
| `/api/v1/analysis/setups` | 4 |
| `/api/v1/datasets/*` | 4 |
| `/api/v1/training/*`、`/api/v1/models/*` | 5 |
| `/api/v1/backtests/*` | 6 |
| `/api/v1/paper-trading/*` | 7 |
