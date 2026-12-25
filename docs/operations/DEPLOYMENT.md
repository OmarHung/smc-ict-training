# Deployment

> 本文件描述目前可實際執行的部署方式：**單機 Docker Compose**（研究用途）。
> 尚未提供、也未驗證過任何雲端或多節點部署方式。

最後更新：2026-12-25（Phase 1）

---

## 1. 需求

| 項目 | 版本 | 用途 |
|---|---|---|
| Docker + Docker Compose | Docker 24+ / Compose v2+ | 執行整個系統 |
| uv | 0.5+ | 本機開發後端（選用） |
| Node.js + pnpm | Node 22+ / pnpm 10+ | 本機開發前端（選用） |

只想執行系統的話，只需要 Docker。

---

## 2. 第一次啟動

```bash
# 1. 建立設定檔
cp .env.example .env

# 2. 產生必填的機密並填入 .env
openssl rand -hex 24   # → POSTGRES_PASSWORD
openssl rand -hex 32   # → ADMIN_API_KEY
openssl rand -hex 16   # → GRAFANA_ADMIN_PASSWORD

# 3. 建置並啟動
docker compose up -d --build

# 4. 確認狀態
docker compose ps -a
curl http://127.0.0.1:8000/api/v1/health
```

預期結果：

- `migrate` 顯示 `Exited (0)`（它是一次性工作：套用 migration、建立預設交易所與標的）。
- `postgres`、`redis`、`backend` 為 `healthy`，`worker`、`frontend` 為 `Up`。
- health check 的 `status` 為 `ok`。

| 服務 | 位址 |
|---|---|
| 前端 | http://127.0.0.1:3000 |
| API | http://127.0.0.1:8000 |
| API 文件（Swagger UI） | http://127.0.0.1:8000/docs |
| PostgreSQL | `127.0.0.1:5433` |
| Redis | `127.0.0.1:6380` |

所有連接埠只綁定 `127.0.0.1`，區域網路上的其他機器無法連線。

---

## 3. 設定項目

全部在 `.env`。Compose 內的容器會自動改用內部位址（`postgres:5432`、`redis:6379`），不需要為容器另外設定。

| 變數 | 必填 | 預設 | 說明 |
|---|---|---|---|
| `POSTGRES_PASSWORD` | ✅ | — | 資料庫密碼 |
| `ADMIN_API_KEY` | ✅ | — | 寫入類 / 高風險 API 的金鑰，只存在伺服器端 |
| `GRAFANA_ADMIN_PASSWORD` | ✅ | — | 即使不啟用 monitoring，Compose 也會檢查這個變數 |
| `ENVIRONMENT` | | `development` | `development` / `test` / `production` |
| `POSTGRES_HOST` / `POSTGRES_PORT` | | `localhost` / `5433` | 本機直接執行後端時的位址；`POSTGRES_PORT` 同時是 Compose 對外的連接埠 |
| `POSTGRES_DB` / `POSTGRES_USER` | | `smc_ict` / `smc` | |
| `REDIS_PORT` / `REDIS_URL` | | `6380` / `redis://localhost:6380/0` | |
| `API_PORT` / `FRONTEND_PORT` | | `8000` / `3000` | 對外連接埠 |
| `CORS_ORIGINS` | | `http://localhost:3000` | 逗號分隔；production 不可使用 `*` |
| `DEFAULT_EXCHANGE` | | `okx` | |
| `DEFAULT_SYMBOLS` | | `BTC-USDT-SWAP,ETH-USDT-SWAP` | 逗號分隔 |
| `DEFAULT_TIMEFRAMES` | | `1m,5m,15m,1H,4H,1D` | 逗號分隔 |
| `RATE_LIMIT_PER_MINUTE` | | `600` | 每個來源 IP 每分鐘的請求上限；`0` 為停用 |
| `LIVE_TRADING_ENABLED` | | `false` | **設為 `true` 會讓後端拒絕啟動**（本版本未實作實盤下單） |

### 啟動前檢查

後端啟動時會驗證設定，不符合就直接中止並說明原因：

- 未設定資料庫密碼。
- `LIVE_TRADING_ENABLED=true`。
- `ENVIRONMENT=production` 但未設定 `ADMIN_API_KEY`，或 `CORS_ORIGINS` 含 `*`。

### 交易所金鑰

**不需要。** 系統只使用交易所的公開市場資料 API。請不要在 `.env` 放入任何具有交易權限的金鑰。

---

## 4. 日常操作

```bash
make up          # 建置並啟動
make ps          # 服務狀態
make logs        # 追蹤 backend / worker 日誌
make health      # readiness health check
make down        # 停止（保留資料）
```

### 更新程式碼後

```bash
docker compose up -d --build
```

`migrate` 會在 `backend` / `worker` 啟動前自動套用新的 migration。

### 監控（選用）

```bash
docker compose --profile monitoring up -d
```

| 服務 | 位址 | 帳號 |
|---|---|---|
| Prometheus | http://127.0.0.1:9090 | — |
| Grafana | http://127.0.0.1:3030 | `GRAFANA_ADMIN_USER` / `GRAFANA_ADMIN_PASSWORD` |

Grafana 會自動建立 Prometheus 資料來源。目前**尚未提供預設儀表板**（Phase 8）。

---

## 5. 資料與備份

| 資料 | 位置 |
|---|---|
| PostgreSQL | Docker named volume `smc-ict_postgres_data` |
| Redis | Docker named volume `smc-ict_redis_data` |
| 資料集 / 匯出檔 | repo 的 `data/`（掛載到容器的 `/workspace/data`） |
| 模型與實驗紀錄 | repo 的 `ml/`（掛載到容器的 `/workspace/ml`） |

備份與還原資料庫：

```bash
# 備份
docker compose exec -T postgres sh -c 'pg_dump -U "$POSTGRES_USER" -d "$POSTGRES_DB" -Fc' > backup.dump

# 還原（會覆蓋現有資料）
docker compose exec -T postgres sh -c 'pg_restore -U "$POSTGRES_USER" -d "$POSTGRES_DB" --clean --if-exists' < backup.dump
```

`docker compose down -v` 會**刪除所有 volume（包含資料庫）**，執行前請先備份。

---

## 6. 本機開發（不透過容器執行應用程式）

```bash
make infra            # 只啟動 PostgreSQL 與 Redis
make backend-install
make migrate
make backend-dev      # API：http://127.0.0.1:8000
make worker-dev       # 另一個終端機
make frontend-install
make frontend-dev     # 前端：http://127.0.0.1:3000
```

測試：

```bash
make test             # 後端全部測試（會自動啟動 PostgreSQL / Redis）
make test-unit        # 只跑不需要外部服務的單元測試
make lint             # ruff + bandit
make frontend-check   # 前端 lint + 測試 + 建置
```

整合測試使用獨立的 `<POSTGRES_DB>_test` 資料庫，不會動到開發資料。

---

## 7. 疑難排解

| 現象 | 原因與處理 |
|---|---|
| `required variable … is missing a value` | `.env` 缺少必填機密，見第 2 節 |
| 連接埠被占用 | 修改 `.env` 的 `POSTGRES_PORT` / `REDIS_PORT` / `API_PORT` / `FRONTEND_PORT` |
| `backend` 一直重啟，日誌顯示「設定檢查未通過」 | 依訊息修正 `.env`，見第 3 節「啟動前檢查」 |
| health 的 `migrations` 為 `down` | 資料庫版本落後於程式碼：執行 `docker compose up -d migrate` |
| health 的 `worker` 為 `down` | `docker compose logs worker` 查看原因 |

---

## 8. 已知限制

- Redis 未設定密碼，只適合目前「僅綁定 127.0.0.1 + Compose 內部網路」的部署方式。
- Rate limit 為行程內實作；若以多個 API 行程部署，需改為以 Redis 為後端。
- 沒有 TLS、沒有使用者帳號系統；管理金鑰是唯一的權限機制。**不適合直接暴露在公開網路上。**
- **前端沒有登入機制。** 寫入請求由前端的 server-side proxy 代為附上管理金鑰，所以「連得到前端連接埠的人」就等同擁有管理權限。
  前端連接埠因此只綁定 `127.0.0.1`；若要讓其他機器使用，必須先在前面加上有身分驗證的反向代理。
- 前端 proxy 會拒絕來自其他網站的寫入請求（依 `Sec-Fetch-Site` / `Origin` 判斷），但不帶這些標頭的非瀏覽器用戶端（curl、腳本）不在此防護範圍內。
- 經過前端 proxy 的請求在後端的 rate limit 中會被視為同一個來源。
- 前端 proxy 不跟隨後端的重新導向（避免金鑰被帶到其他主機）；API 路徑結尾多一個 `/` 會得到 `502 BACKEND_REDIRECT_BLOCKED`。
- 前端的 Content-Security-Policy 是靜態的，`script-src` 含 `'unsafe-inline'`（改用 nonce 會讓所有頁面變成動態渲染，目前未採用）。
