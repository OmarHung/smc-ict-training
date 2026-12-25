# API Reference

> 只列出**已實作**的 endpoint。完整且永遠與程式碼同步的規格，請以執行中服務的 OpenAPI 為準：
>
> - Swagger UI：`http://127.0.0.1:8000/docs`
> - OpenAPI JSON：`http://127.0.0.1:8000/openapi.json`

最後更新：2026-12-25（Phase 1）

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

### 權限

- 讀取（GET）不需要金鑰。
- 寫入類與高風險操作需要標頭 `X-API-Key: <ADMIN_API_KEY>`。
- 透過前端操作時，金鑰由 Next.js server-side proxy 附加，瀏覽器不會取得金鑰。

Phase 1 尚無寫入類 endpoint；權限機制已實作並有測試，會從 Phase 2 的 `POST /api/v1/market/sync` 開始使用。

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

## 3. 尚未實作的 endpoint

以下為規格書要求、但**目前不存在**的 API，會在對應階段加入本文件：

| 分類 | 階段 |
|---|---|
| `/api/v1/market/*` | 2 |
| `/api/v1/analysis/*` | 3 |
| `/api/v1/datasets/*` | 4 |
| `/api/v1/training/*`、`/api/v1/models/*` | 5 |
| `/api/v1/backtests/*` | 6 |
| `/api/v1/paper-trading/*` | 7 |
