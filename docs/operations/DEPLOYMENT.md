# Deployment

> 本文件描述目前可實際執行的部署方式：**單機 Docker Compose**（研究用途）。
> 尚未提供、也未驗證過任何雲端或多節點部署方式。

最後更新：2026-12-26（Phase 7）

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
- `postgres`、`redis`、`mlflow`、`backend` 為 `healthy`，`worker`、`scheduler`、`frontend` 為 `Up`。
  `scheduler` 是 Celery beat：每分鐘把模擬交易的處理送進佇列，本身不執行運算、不連資料庫（它的容器沒有資料庫密碼與管理員金鑰）。
- health check 的 `status` 為 `ok`。

| 服務 | 位址 |
|---|---|
| 前端 | http://127.0.0.1:3000 |
| API | http://127.0.0.1:8000 |
| API 文件（Swagger UI） | http://127.0.0.1:8000/docs |
| MLflow（訓練紀錄的副本，沒有登入機制） | http://127.0.0.1:5001 |
| PostgreSQL | `127.0.0.1:5433` |
| Redis | `127.0.0.1:6380` |

所有連接埠只綁定 `127.0.0.1`，區域網路上的其他機器無法連線。

---

## 3. 設定項目

全部在 `.env`。Compose 內的容器會自動改用內部位址（`postgres:5432`、`redis:6379`、`http://mlflow:5000`），不需要為容器另外設定。

| 變數 | 必填 | 預設 | 說明 |
|---|---|---|---|
| `POSTGRES_PASSWORD` | ✅ | — | 資料庫密碼 |
| `ADMIN_API_KEY` | ✅ | — | 寫入類 / 高風險 API 的金鑰，只存在伺服器端 |
| `GRAFANA_ADMIN_PASSWORD` | ✅ | — | 即使不啟用 monitoring，Compose 也會檢查這個變數 |
| `ENVIRONMENT` | | `development` | `development` / `test` / `production` |
| `POSTGRES_HOST` / `POSTGRES_PORT` | | `localhost` / `5433` | 本機直接執行後端時的位址；`POSTGRES_PORT` 同時是 Compose 對外的連接埠 |
| `POSTGRES_DB` / `POSTGRES_USER` | | `smc_ict` / `smc` | |
| `REDIS_PORT` / `REDIS_URL` | | `6380` / `redis://localhost:6380/0` | |
| `API_PORT` / `FRONTEND_PORT` / `MLFLOW_PORT` | | `8000` / `3000` / `5001` | 對外連接埠 |
| `CORS_ORIGINS` | | `http://localhost:3000` | 逗號分隔；production 不可使用 `*` |
| `DEFAULT_EXCHANGE` | | `okx` | |
| `DEFAULT_SYMBOLS` | | `BTC-USDT-SWAP,ETH-USDT-SWAP` | 逗號分隔 |
| `DEFAULT_TIMEFRAMES` | | `1m,5m,15m,1H,4H,1D` | 逗號分隔 |
| `RATE_LIMIT_PER_MINUTE` | | `600` | 每個來源 IP 每分鐘的請求上限；`0` 為停用 |
| `ANALYSIS_MAX_BARS` | | `300000` | 單次 SMC / ICT 分析最多處理幾根 K 線；超過時請求會被拒絕（`TOO_MANY_BARS`） |
| `ANALYSIS_TIME_LIMIT_SECONDS` | | `1800` | 單次分析最多執行幾秒；超過時停止並標記為 `failed`，不留下結果。worker 另有兩道防線處理卡住的情況：多 60 秒時中止工作並照一般失敗處理（標記 `failed`），多 300 秒時強制結束子行程 |
| `DATASET_MAX_BARS` | | `1500000` | 單次資料集建置最多讀取幾根 K 線（所有商品、所有時間框架合計，含暖機與標籤用的後段）；超過時請求會被拒絕（`TOO_MANY_BARS`） |
| `DATASET_TIME_LIMIT_SECONDS` | | `3600` | 單次資料集建置最多執行幾秒；超過時停止並標記為 `failed`，不留下內容。worker 另有兩道防線（同上：多 60 秒中止並標記 `failed`，多 300 秒強制結束子行程） |
| `TRAINING_MAX_SAMPLES` | | `200000` | 單次訓練最多讀取幾筆樣本；資料集版本超過時訓練會失敗並說明 |
| `TRAINING_TIME_LIMIT_SECONDS` | | `1800` | 單次訓練最多執行幾秒；超過時停止並標記為 `failed`，不留下任何模型。worker 另有兩道防線（同上：多 60 秒中止並標記 `failed`，多 300 秒強制結束子行程） |
| `BACKTEST_MAX_BARS` | | `1500000` | 單次回測最多讀取幾根 K 線（所有商品、所有時間框架合計，含暖機）；超過時回測會失敗並說明。模擬交易的每一次重算也用這個上限：開始時會用「暖機 + 期限」預估，超過就回 422 |
| `BACKTEST_TIME_LIMIT_SECONDS` | | `1800` | 單次回測最多執行幾秒；超過時停止並標記為 `failed`，不留下任何結果。worker 另有兩道防線（同上：多 60 秒中止並標記 `failed`，多 300 秒強制結束子行程） |
| `BACKTEST_MAX_ACTIVE_JOBS` | | `20` | 同時最多有幾個還沒結束（`pending` / `running`）的回測；超過時建立與重新執行會回 429 `TOO_MANY_ACTIVE_BACKTESTS`。這是軟性上限：兩個同時送出的請求可能都通過 |
| `PAPER_MAX_RUNNING_SESSIONS` | | `3` | 同時進行（`running` / `stopping`）的模擬交易最多幾個；超過時開始會回 429 `TOO_MANY_PAPER_SESSIONS`。同時送出的開始請求會排隊檢查，不會超過 |
| `PAPER_DEFAULT_SESSION_DAYS` / `PAPER_MAX_SESSION_DAYS` | | `30` / `90` | 模擬交易預設、以及最多可以進行幾天（到期自動停止）。每次處理都從帳戶開始的那一刻重算，所以期限也是運算量的上限。預設不可以大於上限 |
| `PAPER_TICK_INTERVAL_SECONDS` | | `60` | `scheduler` 每隔幾秒送出一輪模擬交易的處理（最小 10）。改了之後要重新建立 `scheduler` |
| `PAPER_FEED_MAX_PAGES` | | `20` | 模擬交易更新行情時，每個序列一次最多向交易所補幾段；落後很多時分幾輪補完 |
| `PAPER_TICK_TIME_LIMIT_SECONDS` | | `600` | 一輪處理最多可以執行幾秒；時間用完時剩下的帳戶留給下一輪（下一輪從最久沒處理的開始）。worker 另有兩道防線（多 60 秒中止這一輪，多 120 秒強制結束子行程） |
| `PAPER_MAX_CONSECUTIVE_FAILURES` | | `30` | 一個模擬交易連續幾次處理失敗就標記為 `failed`（最小 1）。行情來源連不上不算失敗；正在停止或已經過了期限的帳戶固定是 3 次 |
| `ALLOWED_HOSTS` | | `localhost,127.0.0.1,backend` | 後端接受的 Host 標頭（逗號分隔的主機名稱，不含連接埠）；其他的回 400 `INVALID_HOST`。`backend` 是前端容器連後端用的名稱。要用其他網域名稱連後端時把它加進來；`*` 代表全部接受（等於關掉這項檢查，不建議） |
| `FRONTEND_ALLOWED_HOSTS` | | `localhost,127.0.0.1` | 前端的 API proxy 接受的 Host 標頭（逗號分隔的主機名稱，不含連接埠）；其他的回 400 `INVALID_HOST`，請求不會送到後端。要用其他主機名稱開啟前端時把它加進來；`*` 代表全部接受（不建議：proxy 會替寫入請求附上管理金鑰） |
| `MLFLOW_TRACKING_URI` | | （空） | **只給本機直接執行後端時使用**：留空 = 不記錄到 MLflow；要記錄到 Compose 啟動的 MLflow 請填 `http://localhost:5001`。Compose 內的容器固定連 `http://mlflow:5000`，不讀這個值。網址若帶帳號密碼，只寫在 `.env` |
| `MLFLOW_EXPERIMENT_NAME` | | `smc-ict-training` | MLflow 裡的實驗名稱 |
| `LLM_PROVIDER` | | `disabled` | `disabled` / `anthropic` / `offline`（寫死的規則，不是 LLM，只供測試與展示） |
| `ANTHROPIC_API_KEY` | | （空） | 使用 `anthropic` 時需要。Compose 只把它給 `worker` |
| `LLM_MODEL` / `LLM_EFFORT` / `LLM_KNOWLEDGE_CUTOFF` / `LLM_PRICE_*` | | 見 `.env.example` | 模型、effort、宣告的知識截止日（沒有填就不下結論）、每百萬 token 的價格（四個都填才估計費用） |
| `REVIEW_MAX_SETUPS` / `REVIEW_MAX_TOTAL_TOKENS` / `REVIEW_TIME_LIMIT_SECONDS` / `REVIEW_MAX_ACTIVE_JOBS` | | 見 `.env.example` | 一份審查的上限與同時進行的數量 |
| `REFLECTION_MAX_TOTAL_TOKENS` / `REFLECTION_MAX_ACTIVE_JOBS` | | `300000` / `2` | 一次反思最多可以要求的 token 與同時進行的數量 |
| `EVALUATION_MAX_TOTAL_TOKENS` | | `5000000` | 一次 LLM 評估最多可以要求的 token（同時只能有一份） |
| `OBSERVATION_INTERVAL_SECONDS` | | `300` | `scheduler` 每隔幾秒檢查一次被旁觀的模擬交易有沒有新的 Setup（最小 30）。沒有進行中的旁觀時不會呼叫 LLM。改了之後要重新建立 `scheduler` |
| `LIVE_TRADING_ENABLED` | | `false` | 本版本未實作實盤下單。**只在本機直接執行後端時讀取**：設為 `true` 時 API、worker、排程都拒絕啟動。Compose 內的容器固定是 `false`，不讀這個值 |

### 啟動前檢查

API 啟動時會驗證設定，不符合就直接中止並說明原因：

- 未設定資料庫密碼。
- `LIVE_TRADING_ENABLED=true`（worker 與排程也會檢查這一項並拒絕啟動）。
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

### 下載歷史資料

資料同步是背景工作：送出請求後立即返回，實際下載由 `worker` 執行。

```bash
KEY=$(grep '^ADMIN_API_KEY=' .env | cut -d= -f2-)

# 回補：合約規格 + 指定時間框架的 K 線
curl -X POST http://127.0.0.1:8000/api/v1/market/sync \
  -H "X-API-Key: $KEY" -H "Content-Type: application/json" \
  -d '{"symbols":["BTC-USDT-SWAP","ETH-USDT-SWAP"],
       "timeframes":["15m","1H","4H","1D"],
       "mode":"backfill","start":"2024-01-01T00:00:00Z"}'

# 之後要補到最新：增量同步（不需要指定時間）
curl -X POST http://127.0.0.1:8000/api/v1/market/sync \
  -H "X-API-Key: $KEY" -H "Content-Type: application/json" \
  -d '{"symbols":["BTC-USDT-SWAP","ETH-USDT-SWAP"],
       "timeframes":["15m","1H","4H","1D"],
       "mode":"incremental","data_types":["candles"]}'

# 進度、已收集的範圍、資料品質
curl "http://127.0.0.1:8000/api/v1/market/sync-jobs?limit=20"
curl  http://127.0.0.1:8000/api/v1/market/coverage
curl  http://127.0.0.1:8000/api/v1/market/quality-reports
```

- 實測（2026-12-25）：兩個標的 × 5 個時間框架共 10 個工作、343,014 根 K 線，從送出到全部完成 2 分 26 秒（worker 併發數 2）。
- 資料量參考：1 年的 1m K 線約 52 萬根 / 標的；5m 約 10 萬根。
- **增量同步目前需要手動觸發**（或自行以 cron 呼叫上面的 API）。唯一的例外是模擬交易：進行中的模擬交易會自動把
  **它用到的**商品與時間框架的 K 線與資金費率補到最新（見「模擬交易」一節）；其他的資料不會自動更新。
- 工作失敗時 `status=failed` 並帶有 `error_message`；重新送出相同的請求即可，已寫入的資料不會重複。

### 執行 SMC / ICT 分析

分析也是背景工作，而且只讀資料庫裡**已收盤**的 K 線——請先完成上面的資料同步。
每個時間框架產生一次獨立的分析；資料更新後要看新的結果，就再建立一次。

```bash
# 建立分析（省略 start / end 表示分析全部已收盤的 K 線；config 省略時使用預設的規則設定）
curl -X POST http://127.0.0.1:8000/api/v1/analysis/run \
  -H "X-API-Key: $KEY" -H "Content-Type: application/json" \
  -d '{"symbol":"BTC-USDT-SWAP","timeframes":["5m","15m","1H","4H","1D"]}'

# 進度與結果
curl "http://127.0.0.1:8000/api/v1/analysis/runs?symbol=BTC-USDT-SWAP"
curl "http://127.0.0.1:8000/api/v1/analysis/snapshot?symbol=BTC-USDT-SWAP"
curl "http://127.0.0.1:8000/api/v1/analysis/structure?symbol=BTC-USDT-SWAP&timeframe=1H&limit=50"
```

也可以在前端的「SMC / ICT 分析」頁操作，並在 K 線圖上疊加結果。
規則的定義與可調整的參數見 [`docs/concepts/SMC_RULES.md`](../concepts/SMC_RULES.md)，
API 的完整說明見 [`docs/api/API_REFERENCE.md`](../api/API_REFERENCE.md)。

實測（2026-12-26，BTC-USDT-SWAP，預設設定，worker 併發數 2，Apple M4 Pro 上的 Docker；
兩個標的共十個分析同時送出）：

| 時間框架 | K 線根數 | 產生的結果筆數 | 執行時間 |
|---|---|---|---|
| 5m | 103,305 | 254,306 | 12.4 秒 |
| 15m | 34,435 | 90,731 | 4.1 秒 |
| 1H | 26,152 | 85,126 | 3.5 秒 |
| 4H | 6,538 | 27,153 | 1.0 秒 |
| 1D | 1,089 | 9,808 | 0.3 秒 |

執行時間大致與 K 線根數成正比。以合成資料單獨量測規則引擎（不含資料庫）：30 萬根約 22 秒。

- 分析與資料同步共用同一組 worker；大量回補進行中時，分析會排在後面。
- 分析失敗時 `status=failed` 並帶有 `error_message`。訊息是「…內部錯誤…」時，細節在 `docker compose logs worker`
  （日誌會記錄失敗的 SQL 語句，但不含隨語句送出的資料）。
- 沒有完成的分析可以重新執行（使用原本的設定與範圍）：

  ```bash
  curl -X POST http://127.0.0.1:8000/api/v1/analysis/runs/$RUN_ID/retry -H "X-API-Key: $KEY"
  ```

- **worker 在分析途中被停止或重啟時**（例如 `docker compose up -d --build worker`），那次分析不會留下任何結果，
  狀態會停在 `running`。worker 下次啟動時會自動把它標記為 `failed`（訊息說明是執行中斷），再用上面的指令重新執行即可。
  只有執行工作的子行程被強制結束（超過強制上限）而 worker 沒有重啟時不會自動標記，同樣用上面的指令重新執行。
- 失敗的分析**只有在 retry 之後**才會再執行一次；佇列裡多出來的訊息（重複按 retry、佇列重新投遞）
  遇到已經結束的分析都會被略過，不會重跑。資料集建置也一樣。
- 分析超過 `ANALYSIS_TIME_LIMIT_SECONDS` 會自行停止並標記為 `failed`；請縮小時間範圍，或調高上限。
- **分析結果不會自動清除**，也沒有刪除的 API；每建立一次就多一份完整的結果（資料量見
  [`DATABASE_DESIGN.md`](../architecture/DATABASE_DESIGN.md) 第 4 節）。

### 建立訓練資料集

資料集建置也是背景工作，只讀資料庫裡**已收盤**的 K 線（與資金費率）——請先完成資料同步。
它直接以規則引擎重新逐根執行，**不需要**先建立上面的分析。

```bash
# 建立一個版本（definitions 可以是內建定義的名稱，或完整的定義內容）
curl -X POST http://127.0.0.1:8000/api/v1/datasets/build \
  -H "X-API-Key: $KEY" -H "Content-Type: application/json" \
  -d '{
    "name": "btc-eth-2026",
    "recipe": {
      "symbols": ["BTC-USDT-SWAP", "ETH-USDT-SWAP"],
      "start": "2026-04-01T00:00:00Z",
      "end": "2026-12-01T00:00:00Z",
      "definitions": ["sweep_mss_fvg_15m", "order_block_retest_1h", "breaker_retest_1h",
                      "ote_entry_1h", "silver_bullet_5m", "judas_swing_15m"]
    }
  }'

# 進度、品質檢查、統計
curl "http://127.0.0.1:8000/api/v1/datasets?name=btc-eth-2026"
curl "http://127.0.0.1:8000/api/v1/datasets/$VERSION_ID"
curl "http://127.0.0.1:8000/api/v1/datasets/$VERSION_ID/statistics"

# 樣本與匯出
curl "http://127.0.0.1:8000/api/v1/datasets/$VERSION_ID/samples?split=train&limit=50"
curl -o train.parquet "http://127.0.0.1:8000/api/v1/datasets/$VERSION_ID/export?format=parquet&split=train"
```

也可以在前端的「資料集」頁操作；K 線圖可以疊加 Setup 的進場區域、停損與停利。
概念與規則見 [`ICT_MODELS.md`](../strategies/ICT_MODELS.md)、
[`FEATURE_ENGINEERING.md`](../training/FEATURE_ENGINEERING.md)、
[`LABEL_GENERATION.md`](../training/LABEL_GENERATION.md)。

實測（2026-12-26，上面的請求，Apple M4 Pro 上的 Docker）：每個商品讀取 5m 97,944 根、15m 32,648 根、
1H 8,162 根、4H 2,041 根，建置約 22 秒，得到 4,584 個 Setup（其中 1,727 筆有效的樣本）。
獨立建置兩次，內容雜湊相同。

- 需要的時間框架：每個定義偵測用的與判斷 HTF Bias 用的、市場狀態用的（預設 4H），以及判斷同一根 K 線內先後用的
  小週期（選用；沒有資料時改用保守假設，品質檢查會提醒）。前兩類沒有資料時建置會失敗並說明缺哪一個。
- `start` 之前要有暖機資料（預設 90 天），`end` 之後要有足以判定標籤的資料；不足時品質檢查會提醒（`source_coverage`），
  資料到此為止而結果未知的樣本會標成 `incomplete`。
- 以同一個名稱再建一次會得到下一個版本；**建好的版本不會更動**，有新的 K 線之後要再建一個版本。
- 沒有完成的版本可以重新建置：`POST /api/v1/datasets/$VERSION_ID/retry`。worker 在途中被停止時的行為與分析相同。
- 資料集與資料同步、分析共用同一組 worker。
- **資料集不會自動清除**，也沒有刪除的 API。
- 匯出一次最多 50,000 筆樣本；超過時用 `split` 或 `start` / `end`（成立時間的範圍）分批。
  各批的欄位相同，可以直接接起來。同時最多 2 個匯出（超過的回 429 `EXPORT_BUSY`）；
  匯出不需要金鑰，這兩個上限讓它使用的記憶體有界線。名額從開始產生握到檔案送完為止；
  檔案 300 秒內沒被讀完就中止並關閉連線，不讀的客戶端不會一直佔著名額與記憶體。
- API 的請求內容最多 1,000,000 bytes（413）；配方遠小於這個大小。

### 訓練模型

訓練也是背景工作，讀的是**已建好的資料集版本**——請先建立資料集。

```bash
# 可以選的演算法、超參數的範圍與預設值、啟用檢查的門檻
curl http://127.0.0.1:8000/api/v1/training/options

# 建立訓練工作（params 只需要列出想改的超參數）
curl -X POST http://127.0.0.1:8000/api/v1/training/jobs \
  -H "X-API-Key: $KEY" -H "Content-Type: application/json" \
  -d '{
    "name": "setup-outcome-lgbm",
    "dataset_version_id": "'"$VERSION_ID"'",
    "spec": {"task": "classification", "algorithm": "lightgbm"}
  }'

# 進度（status、stage）與訓練出來的模型（model_id）
curl "http://127.0.0.1:8000/api/v1/training/jobs/$JOB_ID"

# 模型清單（headline 是測試集上與基準的比較）、評估報告、每筆 Setup 的預測
curl "http://127.0.0.1:8000/api/v1/models?task=classification"
curl "http://127.0.0.1:8000/api/v1/models/$MODEL_ID"
curl "http://127.0.0.1:8000/api/v1/models/$MODEL_ID/metrics"
curl "http://127.0.0.1:8000/api/v1/models/$MODEL_ID/predictions?split=test&limit=50"

# 啟用 / 停用（啟用前會重新執行所有檢查；沒通過回 409 並列出每一項的原因）
curl -X POST -H "X-API-Key: $KEY" "http://127.0.0.1:8000/api/v1/models/$MODEL_ID/activate"
curl -X POST -H "X-API-Key: $KEY" "http://127.0.0.1:8000/api/v1/models/$MODEL_ID/deactivate"
```

也可以在前端的「模型訓練」頁操作。概念、指標的定義與限制見 [`ML_TRAINING.md`](../training/ML_TRAINING.md)。

實測（2026-12-26，Apple M4 Pro 上的 Docker，`btc-eth-2026` v2：有成交的樣本 1,031 筆、91 個特徵，預設超參數）：
每個訓練工作 0.25 ～ 3.5 秒（各跑四次：LightGBM 0.4 ～ 1.2 秒、XGBoost 0.6 ～ 0.9 秒、Logistic Regression 0.25 ～ 1.1 秒、
Random Forest 分類 0.9 ～ 1.6 秒、Random Forest 的 Expected R 四個目標 2.7 ～ 3.5 秒；含讀取樣本、SHAP 與寫入）。
**七個模型都沒有通過啟用檢查**（測試集不到 200 筆，而且沒有證據比基準好），
結果見 ML_TRAINING.md 第 13 節。

- 新模型一律是「未使用」。啟用是另一個動作，**沒有略過檢查的參數**。
- 以同一個名稱再訓練一次會得到下一個版本；模型登錄之後不會更動。
- 訓練是確定性的：同樣的設定與資料集版本會得到檢查碼相同的模型檔。
- 沒有完成的訓練可以重新執行：`POST /api/v1/training/jobs/$JOB_ID/retry`。worker 在途中被停止時的行為與分析相同。
- 訓練與資料同步、分析、資料集共用同一組 worker。
- **模型與訓練工作不會自動清除**，也沒有刪除的 API。
- 每次訓練成功之後，設定、指標與模型檔會多存一份到 MLflow（http://127.0.0.1:5001）。
  MLflow 停掉或連不上時訓練照常成功，模型的 `tracking_error` 會說明沒有記錄；事後不會自動補記。
- **不要載入從 MLflow 下載回來的模型檔**：它是 pickle，而 MLflow 沒有登入機制。系統自己只從資料庫載入。
- 套件版本（Python、numpy、scikit-learn、XGBoost、LightGBM、joblib）升級之後，舊模型的 `library_versions`
  檢查不會通過，不能啟用；要用新的環境重新訓練。
- 評估方法改版（程式裡的 `TRAINING_VERSION`，目前是 1.1.0）之後，用舊版評估的模型 `training_version`
  檢查不會通過，同樣要重新訓練。開發資料庫裡 1.0.0 的模型就是這個狀態。

### 執行回測

回測也是背景工作，直接讀資料庫裡已收盤的 K 線——請先同步資料。不需要先建資料集；要加上模型的門檻時才需要已經訓練好的模型。

```bash
# 可以選的 Setup 定義、撮合與風險設定的預設值、上限
curl http://127.0.0.1:8000/api/v1/backtests/options

# 純規則策略（spec 只需要列出想改的設定；手續費、滑價等都有預設值）
curl -X POST http://127.0.0.1:8000/api/v1/backtests \
  -H "X-API-Key: $KEY" -H "Content-Type: application/json" \
  -d '{
    "name": "rule-2026",
    "spec": {
      "exchange": "okx",
      "symbols": ["BTC-USDT-SWAP", "ETH-USDT-SWAP"],
      "start": "2026-01-15T00:00:00Z",
      "end": "2026-12-25T00:00:00Z",
      "definitions": ["sweep_mss_fvg_15m", "order_block_retest_1h"]
    }
  }'

# 規則 + 模型的門檻：每列一個模型就多一個策略，並附上與純規則的比較
#   "ai_filters": [{"model_id": "'"$MODEL_ID"'", "threshold": 0.4}]

# 進度（status、stage）與每個策略的摘要
curl "http://127.0.0.1:8000/api/v1/backtests/$JOB_ID"

# 逐筆交易、權益曲線（含回撤）、分組績效
curl "http://127.0.0.1:8000/api/v1/backtests/$JOB_ID/trades?limit=50"
curl "http://127.0.0.1:8000/api/v1/backtests/$JOB_ID/equity"
curl "http://127.0.0.1:8000/api/v1/backtests/$JOB_ID/metrics?dimension=definition"
```

也可以在前端的「回測」頁操作。撮合規則、指標的定義與限制見 [`BACKTESTING.md`](../backtesting/BACKTESTING.md)，
風險限制見 [`RISK_MANAGEMENT.md`](../backtesting/RISK_MANAGEMENT.md)。

實測（2026-12-26，Apple M4 Pro 上的 Docker，預設設定）：BTC 與 ETH、六個定義、2026-01-15 ～ 2026-12-25，
以 5 分鐘 K 線撮合，約 24 秒（回測引擎 `1.1.0`）。**純規則策略在這段期間是虧損的，而且沒有證據顯示任何一個已訓練的模型能改善它**；
結果見 BACKTESTING.md 第 12 節。

- **績效一律已扣除交易成本**；手續費或滑價設成 0 的設定會被拒絕。
- 回測是確定性的：同一份設定加上同一批市場資料，每個策略的 `checksum` 完全相同。
  市場資料有變動（補了 K 線、補了資金費率）時 `source_data_version` 會不同，結果也可能不同。
- **資金費率只在資料庫有資料的期間計入**；沒有資料的期間當成 0，回測的 `warnings` 會寫明。
- 模型只能用在與它的資料集**完全相同**的 Setup 定義與規則設定上，否則建立回測時就會被拒絕（422 `MODEL_NOT_USABLE`）並說明差在哪裡；worker 開始執行時會再檢查一次。
- 「模型有沒有改善策略」只看模型訓練資料結束之後的交易。回測期間與模型的訓練期間重疊時，
  結論會是「資料不足」，並寫明有幾筆交易落在模型看過的期間——那些交易的績效不能當成模型有效的證據。
- 沒有完成的回測可以重新執行：`POST /api/v1/backtests/$JOB_ID/retry`。worker 在途中被停止時的行為與分析相同。
- 回測與資料同步、分析、資料集、訓練共用同一組 worker。
- **回測不會自動清除**，也沒有刪除的 API。被回測用過的模型不能從資料庫刪除。

### 模擬交易（Paper Trading）

模擬交易在最新的行情上持續執行完整的流程（規則引擎 → 模型 → 決策與風險 → 模擬撮合），**只有模擬，沒有實盤**。
它需要 `worker` 與 `scheduler` 兩個服務都在執行：`scheduler` 每分鐘送出一輪處理，`worker` 執行它。

開始之前要先同步資料：策略用到的每一個時間框架（撮合用的 5m、Setup 的時間框架、判斷方向的較大時間框架）
都要有歷史 K 線，暖機才有結構可看；之後的新資料由模擬交易自己補。

```bash
# 可以選的內容、上限、排程的間隔
curl http://127.0.0.1:8000/api/v1/paper-trading/options

# 開始（策略設定 = 回測設定去掉 start 與 end；最多一個模型）
curl -X POST http://127.0.0.1:8000/api/v1/paper-trading/start \
  -H "X-API-Key: $KEY" -H "Content-Type: application/json" \
  -d '{
    "name": "live-rule-v1",
    "spec": {
      "exchange": "okx",
      "symbols": ["BTC-USDT-SWAP", "ETH-USDT-SWAP"],
      "definitions": ["sweep_mss_fvg_15m", "order_block_retest_1h"]
    },
    "max_days": 30
  }'

# 帳戶清單與單一帳戶（狀態、處理到哪一刻、在等什麼、錯誤訊息）
curl "http://127.0.0.1:8000/api/v1/paper-trading/sessions"
curl "http://127.0.0.1:8000/api/v1/paper-trading/sessions/$SESSION_ID"

# 帳戶快照與績效、持倉、已出場的交易、訊號與決策、進場單、餘額的每一筆變動、權益曲線
# （省略 session_id 時是最近建立的那一個）
curl "http://127.0.0.1:8000/api/v1/paper-trading/performance?session_id=$SESSION_ID"
curl "http://127.0.0.1:8000/api/v1/paper-trading/positions?session_id=$SESSION_ID"
curl "http://127.0.0.1:8000/api/v1/paper-trading/trades?session_id=$SESSION_ID"
curl "http://127.0.0.1:8000/api/v1/paper-trading/signals?session_id=$SESSION_ID&action=reject"
curl "http://127.0.0.1:8000/api/v1/paper-trading/orders?session_id=$SESSION_ID"
curl "http://127.0.0.1:8000/api/v1/paper-trading/transactions?session_id=$SESSION_ID"
curl "http://127.0.0.1:8000/api/v1/paper-trading/equity?session_id=$SESSION_ID"

# 停止：部位以最後一根的收盤價平倉、還沒成交的進場單取消
curl -X POST http://127.0.0.1:8000/api/v1/paper-trading/stop \
  -H "X-API-Key: $KEY" -H "Content-Type: application/json" \
  -d '{"session_id": "'"$SESSION_ID"'"}'
```

也可以在前端的「模擬交易」頁操作。運作方式、留下的紀錄與限制見 [`PAPER_TRADING.md`](../backtesting/PAPER_TRADING.md)。

- **成交只發生在已經收盤的撮合 K 線上**，加上每分鐘輪詢一次，所以帳戶的數字是「處理到 `as_of`」那一刻的，
  比實際的時間晚（最多約一根撮合 K 線加一分鐘）。這不是逐筆即時的撮合。
- 帳戶只會處理到「資料完整」的那一刻：某個時間框架的 K 線或資金費率還沒到時，`waiting_for` 會寫明在等什麼。
  交易所晚幾秒才提供剛收盤的 K 線是正常的，下一輪就會補上。
- **不怕重啟**：`worker`、`scheduler` 或整台機器重啟之後，下一輪處理會補齊行情並算到同樣的狀態，不需要任何復原動作。
  停機期間的行情會被補回來並照樣撮合（成交是由已收盤的 K 線決定的）。
- **已經記錄的歷史不會被改寫**：重算的結果與已經記錄的內容不一致時（那段期間的市場資料之後被修改或補上、
  或程式的行為改變），帳戶變成 `failed` 並保持原樣。要繼續請用同一份設定開始新的模擬交易。
  **進行中的模擬交易用到的期間（含暖機的那一段），不要手動匯入、回補或覆寫那些商品的 K 線與資金費率**；
  要補資料請先停止帳戶。
- **升級程式之後**：規則、Setup、特徵或撮合引擎的版本改變時，進行中的帳戶會在下一輪變成 `failed`（訊息是「版本不符」）。
  升級之前先停止它們（`POST /paper-trading/stop`），升級之後重新開始。
- 資料來源連不上不會讓帳戶停下來，也不算失敗：`error_message` 寫「更新行情失敗」，帳戶用已經有的資料等到連得上為止。
- 處理本身失敗（模型載入失敗、合約規格不見、非預期的錯誤）時 `consecutive_failures` 加一，下一輪再試；
  **連續 `PAPER_MAX_CONSECUTIVE_FAILURES` 次（預設 30）就變成 `failed`**。`consecutive_failures` 在增加時
  請看 `error_message` 與 `docker compose logs worker`。
- 正在停止（`stopping`）或已經過了期限的帳戶連續失敗 3 次也會變成 `failed`：這時平倉與取消**沒有完成**，
  部位與進場單停在最後一次記錄的樣子（`error_message` 會寫明）。
- 模擬交易與資料同步、分析、資料集、訓練、回測**共用同一組 worker**（預設同時 2 個工作）。兩個位置都被長時間的工作
  占住時，模擬交易的處理會延後——結果不受影響，只是 `as_of` 比較舊。
- `scheduler` 只需要一個。多開不會造成重複成交（同一個帳戶同時只有一個執行者），只是浪費。
- 使用沒有通過啟用檢查的模型不會被拒絕，但帳戶的 `warnings` 會明白標示。**目前沒有任何模型通過啟用檢查。**
- **模擬交易不會自動清除**，也沒有刪除的 API。帳戶失敗、停住與行情中斷由監控提醒（見下面「監控與警示」）；進場與出場沒有通知。

實測（2026-12-26，Apple M4 Pro 上的 Docker，預設設定）見 PAPER_TRADING.md 第 16 節。

### 監控與警示

排程每 `MONITORING_INTERVAL_SECONDS` 秒（預設 300）請 worker 檢查一次，結果在前端的「監控」頁與 `GET /api/v1/monitoring`。
**監控只提醒，不會停止帳戶、改變策略或補資料。**

| 檢查 | 什麼時候提醒 |
|---|---|
| `paper_accounts` | 進行中的帳戶太久沒有被處理（`PAPER_TICK_TIME_LIMIT_SECONDS` + 5 輪）；連續失敗 3 次；帳戶失敗、權益歸零或到期（提醒保留 7 天） |
| `market_feed` | 進行中的帳戶用到的 K 線收盤後 15 分鐘還沒到、資金費率結算後 1 小時還沒到；最近 7 天的 K 線中間有缺漏 |
| `strategy_performance` | 滿 `MONITORING_REVIEW_TRADES` 筆（預設 40）時，前幾筆的平均 R 不是正的；滿 20 筆之後虧損大到不太像運氣；回撤超過策略上限的一半，或風控已停止進場 |
| `observations` | 進行中帳戶的 LLM 旁觀失敗（提醒保留 7 天） |
| `pattern_health` | 型態最近兩年的命中率明顯低於當初（低 2.9 個標準誤以上）；或每週的計算超過 11 天沒有更新 |
| `model_drift` | 固定的模型最近的輸入或分數和訓練期明顯不同；模型檔的內容改變；每週的計算超過 11 天沒有更新 |
| `model_retraining` | 使用中的模型用的行情超過 90 天，而且這段時間內沒有比較過；只提醒，不會自動重新訓練 |

- 問題消失時警示自動結案；再發生是新的一筆。按「看過了」只是不再計入數量，問題還在時警示會留著。
- **監控自己停了**（worker 或 scheduler 沒有在跑）時沒有人能送出通知：`is_stale` 變成 true，頁面與狀態列會顯示「監控已停止」。
  要在整台機器停掉時也收到通知，必須用機器以外的服務。
- 電腦睡眠或服務重啟之後的第一輪不提醒「落後」：模擬交易也剛恢復，正在補資料。
- 主動通知（選用）：在 `.env` 設定 `ALERT_WEBHOOK_URL`（Slack 或 Discord 的 incoming webhook），`docker compose up -d` 之後
  到「監控」頁按「送出測試通知」。網址是憑證，不會出現在 API、畫面與日誌裡。每個問題通知一次、恢復時再通知一次；送不出去下一輪再試。

**模型漂移**由主機上的腳本每週計算（模型檔在主機上），規則見 [`MODEL_DRIFT.md`](../concepts/MODEL_DRIFT.md)。
同一個排程會先更新 4H 神經網路的模擬交易帳本（需要 `ml/.venv`），其中一項失敗不影響另一項，失敗的隔 30 分鐘重試，最多三次。
在 Windows 以 PowerShell 於專案根目錄登錄每週一上午 9 點的排程；錯過時開機後會補跑：

```powershell
$script = (Resolve-Path scripts/run-model-drift.ps1).Path
$action = New-ScheduledTaskAction -Execute powershell.exe -WorkingDirectory (Get-Location).Path `
  -Argument "-NoProfile -NonInteractive -WindowStyle Hidden -ExecutionPolicy Bypass -File `"$script`""
$trigger = New-ScheduledTaskTrigger -Weekly -DaysOfWeek Monday -At 9:00
$settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -ExecutionTimeLimit (New-TimeSpan -Hours 2)
Register-ScheduledTask -TaskName 'SMC-ICT model drift' -Action $action -Trigger $trigger -Settings $settings
```

**型態準度**每週一 00:00 UTC 之後計算一次（排程每小時看一次，行情到齊才算，約半分鐘），標準與限制見
[`PATTERN_VALIDATION.md`](../concepts/PATTERN_VALIDATION.md)「型態準度監控」。它需要研究資料的檔案（見下一節），
以及資料庫裡持續更新的 BTC、ETH 5 分鐘 K 線。**行情只有在模擬交易進行時才會自動更新**；沒有進行中的帳戶時要自己同步，
否則不會有新結果。從來沒有算過時不提醒。

### 策略研究（選用）

使用前要先下載研究資料（見 [`RESEARCH_LAB.md`](../concepts/RESEARCH_LAB.md)「準備資料」）；沒有檔案時實驗會失敗並說明，
其他功能不受影響。一個實驗大約 10～30 秒，和模擬交易共用同一個 worker。

### LLM 審查（V2，選用）

預設停用；不設定時其他功能完全不受影響。

```bash
# 1. .env：LLM_PROVIDER=anthropic、ANTHROPIC_API_KEY=...、LLM_KNOWLEDGE_CUTOFF=...（或 LLM_PROVIDER=offline 試流程）
docker compose up -d backend worker

# 2. 知識庫（選用）：匯入專案的規則文件，看過內容之後逐一核准
cd backend && uv run python -m scripts.seed_knowledge
curl -s -X POST -H "X-API-Key: $ADMIN_API_KEY" http://127.0.0.1:8000/api/v1/knowledge/sources/$SOURCE_ID/approve

# 3. 審查一份回測設定（spec 與 POST /backtests 相同）。先用很小的範圍與 max_setups 估計費用
curl -s -X POST -H "X-API-Key: $ADMIN_API_KEY" -H 'Content-Type: application/json' \
  http://127.0.0.1:8000/api/v1/agents/review-sets \
  -d '{"name": "trial", "spec": {...}, "max_setups": 20, "max_total_tokens": 1000000}'

# 4. 完成之後，用相同的 spec 加上 "llm_reviews": [{"review_set_id": "..."}] 建立回測
```

審查中斷或失敗時已完成的 Setup 會保留，用 `POST /agents/review-sets/{id}/retry` 接著做。
沒有自動重試，因為重試會再花錢。審查與回測、同步共用同一批 worker，跑很久的審查會占用一個位置。

#### 在 Windows 使用本地 Ollama

用 [Ollama Windows 版](https://docs.ollama.com/windows) 啟動本地服務。可用 standalone 版在目前的終端執行 `ollama serve`。在啟動的終端設定 `OLLAMA_HOST=127.0.0.1:11434`、`OLLAMA_NO_CLOUD=1`、`OLLAMA_NUM_PARALLEL=1`、`OLLAMA_MAX_LOADED_MODELS=1` 與 `OLLAMA_MAX_QUEUE=1`。目前單卡驗收使用 [Qwen3.5 4B](https://ollama.com/library/qwen3.5:4b)。

```powershell
ollama pull qwen3.5:4b
$api = 'http://127.0.0.1:11434'
(Invoke-RestMethod "$api/api/version").version
(Invoke-RestMethod "$api/api/tags").models |
  Where-Object name -eq 'qwen3.5:4b' |
  Select-Object name,digest,@{n='quantization';e={$_.details.quantization_level}}
```

在 `.env` 設定 `LLM_PROVIDER=ollama`、`LLM_MODEL=qwen3.5:4b`，並把查到的版本及完整 digest 分別填入 `OLLAMA_RUNTIME_VERSION` 與 `OLLAMA_MODEL_DIGEST`。直接執行 backend 時使用 `OLLAMA_BASE_URL=http://127.0.0.1:11434`。Docker Desktop 可用 `OLLAMA_BASE_URL=http://host.docker.internal:11434`，先確認容器能連到 Windows 主機的 API。更新程式時依一般流程重建並套用遷移，再從原有審查頁或 API 建立工作。

工作會保存模型 digest 和推理設定。模型或 runtime 升級後，以新設定建立新工作。本地單 Agent 預設由 Tool Gateway 先查 Setup、風險預覽、同方向成熟歷史統計、已收盤行情、核准知識與成熟記憶。工具與證據依照 `as_of` 過濾。原始工具稽核照常保存。模型從使用者訊息收到有界摘錄，Ollama 接受輸入後記下結果 ID 與內容雜湊。

`snapshot-v4` 預設只接受定性信心。程式把統計與風險數字連同來源 ID 存入 `run_context.verified_numbers`，並由工具數值產生正式報告的量化陳述。模型撰寫的統計陳述及含獨立數字的文字留在稽核原文，K 線週期名稱可保留在報告。觸發週期行情缺失、風險預覽未過、扣成本後的目標淨報酬風險比不為正、缺少候選統計工具結果，或同方向成熟歷史至少 30 筆成交且平均淨 R 不為正時，程式關卡會阻擋方向性提案。知識和記憶供模型解讀行情，交易許可由程式關卡判定。

續跑舊工作時，可設定 `OLLAMA_REVIEW_EVIDENCE_VERSION=snapshot-v2` 以符合該工作的 profile，或用 `OLLAMA_REVIEW_EVIDENCE=false` 重現最初由模型呼叫工具的配置。由模型呼叫工具的流程使用 `OLLAMA_TOOL_ROUNDS`。

本地多 Agent 預設使用 `OLLAMA_MULTI_AGENT_CONTEXT=bounded-v6`。各角色由 Tool Gateway 在權限內預取自己的資料。行情保留 Setup 觸發週期和下一個較高週期，每個週期至多兩根已收盤 K 線，另提供近期結構事件與必要的流動性層級。市場區域全表保留於工具稽核。單筆工具摘錄上限為 1,900 UTF-8 bytes，每份上游交接摘要上限為 780 UTF-8 bytes。若 Ollama 仍因 context 拒絕，該角色保留自己的工具輸入及上游角色狀態，縮短交接後再試一次。

反證前先核對風險預覽與成熟統計。已確認缺少觸發週期行情時，程式記錄 WAIT。風險預覽不合格、目標淨報酬不為正，或成熟歷史平均淨 R 不為正時，程式依已核對的證據記錄 REJECT。未登記預測器時，由候選統計工具判定資料是否可用。零筆樣本記為資料不足；工具成功回報的假設性虧損仍是有效資料。必要工具失效時，中止審查並記錄錯誤。

決策角色收到實際的必須條件、選配條件和時段篩選。候選仍有效、風險預覽通過、成熟成交樣本達工具門檻且淨 R 信賴區間下界為正時，模型可明確選擇提出符合 Setup 的方向或棄權。決策交接保留直接引用行情工具的反證警告，程式把原計畫識別碼、停損停利所屬的進場計畫與有效期限綁到模型明確提出的方向，再套用原風險關卡。其餘案例使用一般決策格式。續跑舊工作時，使用原本保存的 `bounded-v5` 至 `bounded-v2`，或 `native` profile。

#### 單 GPU 排隊與復原

- Windows 原生 worker、Docker worker 和訓練包裝器須連到同一個 Redis DB、使用同一個 `OLLAMA_GPU_SLOT`（預設 `gpu0`）及同一個 Ollama 實例。預設同時執行一份推理，最多 8 份等待，等待最長 60 秒並受原呼叫時限限制。Celery 中斷可取消等待，程序直接退出後票券會到期。需要受控排隊的工作由此入口送出。
- 後端維護一個常駐模型，切換模型或 context 時先卸載，再用 `/api/ps` 確認。預設模型顯存預算 12,288 MiB。在能執行 `nvidia-smi` 的 worker 上，另檢查整張卡有至少 1,024 MiB 的保留量，並在冷載入前考量模型檔案大小。Docker worker 若沒有 NVIDIA 工具，只能檢查 Ollama 回報的常駐顯存。Context 超限直接記錄錯誤，避免靜默捨棄交易證據。 [Ollama 模型狀態](https://docs.ollama.com/api/ps) · [Ollama 載入與卸載](https://docs.ollama.com/faq)
- OOM 發生時，卸載確認並仍有原本的呼叫時間，才允許同一輪以同樣的模型與參數重試一次。逾時或 worker 死亡會保留復原標記。如果能觀察到舊 runner，再確認卸載，才繼續受理。若是冷載入中斷而無法確認，先重啟專用 Ollama，並確認訓練程序已結束，再由主機執行 `uv run python -m scripts.local_gpu acknowledge-reset`。Redis 資料若被清空或還原，也先重啟專用 Ollama 並確認舊訓練結束後再接收新工作。
- 訓練命令透過 `uv run python -m scripts.local_gpu train --timeout-seconds 14400 -- <Python 執行檔> <訓練參數>` 進入同一佇列。程式先取得租約並卸載 Ollama，再啟動命令。訓練應以前景程序執行並負責結束其子程序。已在執行的獨立訓練，需等它完成後再測單卡排程。

在 `backend/` 執行下列 smoke。測試只使用隔離的測試資料庫與合成行情。選填 `OLLAMA_SMOKE_REPORT` 可將驗收報告匯出到既有的 git 忽略目錄。

```powershell
$api = 'http://127.0.0.1:11434'
$env:PYTHONUTF8 = '1'
$env:RUN_OLLAMA_SMOKE = '1'
$env:OLLAMA_BASE_URL = $api
$env:LLM_MODEL = 'qwen3.5:4b'
$env:OLLAMA_RUNTIME_VERSION = (Invoke-RestMethod "$api/api/version").version
$env:OLLAMA_MODEL_DIGEST = (
  (Invoke-RestMethod "$api/api/tags").models | Where-Object name -eq $env:LLM_MODEL
).digest
$env:OLLAMA_SMOKE_REPORT = '../ml/experiments/local_llm/phase_2b_smoke.json'
uv run pytest -q -s tests/integration/test_ollama_smoke.py
uv run pytest -q tests/integration/test_gpu_queue.py tests/unit/test_ollama_gpu.py
```

### 匯入與匯出 K 線檔案

支援 CSV（含 TradingView 匯出）與 Parquet。目前只提供命令列工具，沒有上傳檔案的 API。

```bash
# 匯入（檔案要放在 repo 的 data/ 底下，容器內的路徑是 /workspace/data）
docker compose exec backend python -m scripts.import_candles \
  --file /workspace/data/raw/demo/okx_BTC-USDT-SWAP_1H_2026-11-01_2026-12-01.csv \
  --symbol BTC-USDT-SWAP --timeframe 1H

# 匯出
docker compose exec backend python -m scripts.export_candles \
  --symbol BTC-USDT-SWAP --timeframe 1H \
  --start 2026-11-01T00:00:00Z --end 2026-12-01T00:00:00Z \
  --out /workspace/data/processed/btc_1h_2026-11.parquet
```

匯入檔案的格式：

| 項目 | 規則 |
|---|---|
| 必要欄位 | 時間（`open_time` / `timestamp` / `datetime` / `time` / `date` / `ts` 擇一）、`open`、`high`、`low`、`close`、`volume`（或 `vol`）；欄位名稱不分大小寫 |
| 選填欄位 | `volume_contracts`、`quote_volume`、`trade_count`、`is_closed`（或 `confirm`） |
| 時間格式 | ISO-8601 字串，或 epoch（秒 / 毫秒 / 微秒 / 奈秒，依數值大小自動判斷；必須落在 2000–2100 年之間）。`20260101` 或 `20260101000000` 這類緊湊格式無法與 epoch 區分，會被拒絕 |
| 時區 | 帶時區的時間會轉成 UTC。**沒有時區的時間必須用 `--timezone`（IANA 名稱，例如 `Asia/Taipei`）指定**，否則該列會被拒絕；換算時會套用該時區的日光節約規則 |
| 成交量單位 | 預設視為 base asset 數量。若是合約張數，加上 `--volume-unit contracts`，系統會用已同步的合約面值（× 合約乘數，沒有乘數時是 1）換算。尚未同步合約規格時會拒絕（不會自行假設面值）；合約面值不是以 base asset 計價的合約（例如面值 100 USD 的反向合約）也會拒絕，因為張數 × 面值不是 base asset 數量 |
| 時間框架必須相符 | K 線之間的最小間隔必須等於 `--timeframe`：把 15m 的檔案當成 1H 匯入、或把 1H 的檔案當成 15m 匯入，整個檔案都會被拒絕。個別沒有對齊邊界的列視為不合理的資料列 |
| 不可以有未來的 K 線 | 只要有一根 K 線的開盤時間晚於現在，整個檔案都會被拒絕（通常是時間格式或時區弄錯） |
| 是否已收盤 | 有 `is_closed` 欄位時以它為準。**沒有這個欄位時，系統無法得知最後一根 K 線在匯出當下是否還在形成**：請用 `--as-of` 提供檔案匯出的時間（需帶時區，例如 `--as-of 2026-12-01T02:10:00Z`），收盤時間晚於它的 K 線會存成未收盤；沒有提供時，最後一根 K 線一律存成未收盤，品質報告會是 `warn`（`stale_unclosed`），下一次增量同步會以交易所的資料確認它 |

匯入的行為：

- 已存在且已收盤的 K 線**不會被覆寫**，所以重複匯入是安全的。也因為寫入後無法再修正，匯入對可疑的檔案一律拒絕。
- 收盤時間還沒到的 K 線會存成「未收盤」，不論檔案怎麼標示。
- 只要有任何一列無法解析或不合理，**預設整個檔案都不匯入**，並列出前幾個問題。確認要略過那些列時加上 `--allow-rejected`：有效的列會被匯入，被拒絕的列記錄在品質報告的 `issues`（報告狀態為 `fail`），不會被修正或補值。
- 每次匯入都會建立一筆 `mode=import` 的工作紀錄、一份品質報告，以及一筆含檔案 SHA-256 的稽核紀錄。
- 整個檔案在同一個交易內寫入：要嘛全部成功，要嘛完全不寫。

repo 內附一份可以直接匯入的真實資料：[`data/raw/demo/`](../../data/raw/demo/README.md)。

### 輪替資料庫密碼

資料庫密碼只在第一次建立 volume 時套用；之後修改 `.env` 不會改變資料庫裡的密碼，要先在資料庫內變更：

```bash
NEW=$(openssl rand -hex 24)
printf "ALTER ROLE \"%s\" PASSWORD '%s';\n" "$(grep '^POSTGRES_USER=' .env | cut -d= -f2-)" "$NEW" \
  | docker compose exec -T postgres sh -c 'psql -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d "$POSTGRES_DB"'
# 接著把 .env 的 POSTGRES_PASSWORD 改成 $NEW，再重新建立服務
docker compose up -d
```

### 更新程式碼後

```bash
docker compose up -d --build
```

`migrate` 會在 `backend` / `worker` / `scheduler` 啟動前自動套用新的 migration。
有進行中的模擬交易時，先看上面「模擬交易」一節的「升級程式之後」。

**從 V2 回到 V1**：V1 的映像不認得 migration 0008 ～ 0014，要先用 V2 的映像降級，再換回 V1 的程式碼重新建置：

```bash
docker compose run --rm migrate alembic downgrade 0007   # 先備份；有旁觀、評估、反思、審查案例或引用 LLM 審查的回測時會停下來說明
git switch main && docker compose up -d --build
```

降級會刪除知識庫、審查紀錄、交易記憶與 LLM 評估；市場資料、模型、回測與模擬交易不受影響。

### Prometheus 與 Grafana（選用）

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
| 模型（模型檔、評估報告、預測） | PostgreSQL（`model_registry`、`model_artifacts` 等，見 DATABASE_DESIGN.md） |
| MLflow 的實驗紀錄與模型檔的副本 | Docker named volume `smc-ict_mlflow_data` |
| `ml/` | repo 的 `ml/`（掛載到容器的 `/workspace/ml`）；**目前沒有任何程式寫入**，保留給之後的階段 |

備份與還原資料庫：

```bash
# 備份
docker compose exec -T postgres sh -c 'pg_dump -U "$POSTGRES_USER" -d "$POSTGRES_DB" -Fc' > backup.dump

# 還原（會覆蓋現有資料）
docker compose exec -T postgres sh -c 'pg_restore -U "$POSTGRES_USER" -d "$POSTGRES_DB" --clean --if-exists' < backup.dump
```

模型的正本在資料庫裡，備份資料庫就包含模型。MLflow 的 volume 只是副本，遺失不影響系統運作（已登錄模型的 `mlflow_run_id` 會指向不存在的 run）。

`docker compose down -v` 會**刪除所有 volume（包含資料庫）**，執行前請先備份。

---

## 6. 本機開發（不透過容器執行應用程式）

```bash
make infra            # 只啟動 PostgreSQL 與 Redis
make mlflow           # （選用）只啟動 MLflow；要讓本機的 worker 記錄實驗才需要，並在 .env 設定 MLFLOW_TRACKING_URI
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

整合測試使用獨立的 `<POSTGRES_DB>_test` 資料庫，不會動到開發資料；測試一律不連 MLflow（即使 `.env` 設定了網址）。

**macOS**：LightGBM 需要 OpenMP 執行庫（libomp），系統沒有內建。`make` 的後端指令會借用 scikit-learn 套件裡附的那一份，
不必另外安裝。不透過 `make` 直接執行時的作法見 [`ML_TRAINING.md`](../training/ML_TRAINING.md) 第 12 節——
沒有設定的話，LightGBM 的測試會被略過（不是失敗），本機 worker 的 LightGBM 訓練會以「無法載入」失敗。

---

## 7. 疑難排解

| 現象 | 原因與處理 |
|---|---|
| `required variable … is missing a value` | `.env` 缺少必填機密，見第 2 節 |
| 連接埠被占用 | 修改 `.env` 的 `POSTGRES_PORT` / `REDIS_PORT` / `API_PORT` / `FRONTEND_PORT` |
| `backend` 一直重啟，日誌顯示「設定檢查未通過」 | 依訊息修正 `.env`，見第 3 節「啟動前檢查」 |
| health 的 `migrations` 為 `down` | 資料庫版本落後於程式碼：執行 `docker compose up -d migrate` |
| health 的 `worker` 為 `down` | `docker compose logs worker` 查看原因 |
| 建立分析得到 `NO_CANDLES` | 那個時間框架在指定的範圍內沒有已收盤的 K 線：先同步資料，或調整 `start` / `end` |
| 建立分析得到 `TOO_MANY_BARS` | 縮小 `start` / `end` 的範圍，或調高 `.env` 的 `ANALYSIS_MAX_BARS` 後重新建立 `backend` 與 `worker` |
| 分析一直停在 `pending` | worker 沒有在執行，或正忙於其他工作：`make ps`、`docker compose logs worker`。worker 正常而分析仍沒有開始時（訊息遺失），用 `POST /analysis/runs/{id}/retry` 再送一次 |
| 分析一直停在 `running` | worker 在途中被強制結束。重啟 worker 後它會被標記為 `failed`；也可以直接用 retry 重新執行 |
| 分析失敗，訊息是「超過時間上限」 | 縮小 `start` / `end` 的範圍，或調高 `.env` 的 `ANALYSIS_TIME_LIMIT_SECONDS` 後重新建立 `worker` |
| 建立資料集得到 `NO_CANDLES` | 必要的時間框架在讀取範圍內沒有已收盤的 K 線（訊息會指出是哪一個）：先同步資料 |
| 建立資料集得到 `TOO_MANY_BARS` | 縮小時間範圍、減少商品或定義，或調高 `.env` 的 `DATASET_MAX_BARS` 後重新建立 `backend` 與 `worker` |
| 資料集的品質檢查是 `fail` | 看 `quality` 裡是哪一項：最常見的是樣本太少、切不出訓練 / 驗證 / 測試（`split`）——拉長時間範圍或增加商品。`fail` 的資料集不應該拿來訓練 |
| 資料集的樣本是 0 筆 | 範圍內沒有任何有效的 Setup。看 `/statistics` 的 `setups.by_definition`：型態有出現但都是 `rejected` / `excluded` 時，是定義的必要條件或排除條件太嚴 |
| K 線圖的 Setup 圖層顯示「沒有建好的資料集」 | Setup 來自資料集版本：先為那個標的建立一個資料集 |
| 建立訓練工作得到 `DATASET_NOT_USABLE` | 資料集版本的品質檢查是 `fail`（或是 Phase 4 之前建的、沒有特徵清單）：依品質檢查的說明重新建一個版本 |
| 訓練失敗，訊息是「訓練集只有 N 筆有成交的樣本」 | 資料集太小（訓練集至少 50 筆、驗證與測試各 20 筆有成交的樣本）：拉長時間範圍、增加商品或定義 |
| 訓練失敗，訊息是「切分有時間上的重疊」 | 資料集的切分有問題，不能用來訓練。正常建出來的版本不會這樣；請重新建置並查看品質檢查 |
| 訓練失敗，訊息是「LightGBM 無法載入」 | 本機（macOS）缺少 libomp：用 `make worker-dev` 啟動，或見 ML_TRAINING.md 第 12 節。容器內不會發生 |
| 訓練失敗，訊息是「超過時間上限」 | 減少樹的數量、降低深度，或調高 `.env` 的 `TRAINING_TIME_LIMIT_SECONDS` 後重新建立 `worker` |
| 啟用模型得到 `MODEL_GATES_FAILED` | `error.details.checks` 列出每一項檢查的結果與原因。沒有略過的方法：要嘛資料不夠，要嘛模型真的沒有比基準好 |
| 建立回測得到 422，訊息提到手續費或滑價 | 回測一定要含交易成本：`execution.taker_fee_pct` 要大於 0，`slippage_pct` 與 `spread_pct` 不能同時是 0 |
| 建立回測得到 429 `TOO_MANY_ACTIVE_BACKTESTS` | 還沒結束的回測已經到上限：等它們跑完，或調高 `.env` 的 `BACKTEST_MAX_ACTIVE_JOBS` 後重新建立 `backend` |
| 建立回測得到 422 `MODEL_NOT_USABLE` | 模型只能用在與它的資料集完全相同的 Setup 定義與規則設定上：訊息會指出差在哪裡。把回測的定義改成與資料集相同，或拿掉那個模型 |
| 回測失敗，訊息是「超過時間上限」或 K 線太多 | 縮小時間範圍、減少商品或定義、改用較大的撮合時間框架，或調高 `.env` 的 `BACKTEST_TIME_LIMIT_SECONDS` / `BACKTEST_MAX_BARS` 後重新建立 `worker` |
| 回測成功但交易很少，`warnings` 提到最大回撤 | 帳戶的回撤到了 `risk.max_drawdown_pct` 之後就不再開新倉（這是風險限制，不是錯誤）。要看整段期間的訊號，可以把起點往後移或調整風險設定——但調整之後的結果不能當成原本策略的績效 |
| AI 過濾的結論是「資料不足」 | 樣本外的交易不到 30 筆（或留下、濾掉的不到各 10 筆），或有交易落在模型看過的期間：把回測的起點設在模型訓練資料結束之後、拉長期間。這是如實呈現，不是故障 |
| 開始模擬交易得到 409 `MARKET_DATA_NOT_READY` | 商品沒有合約規格，或某個要用到的時間框架完全沒有已收盤的 K 線（訊息會指出是哪一個）：先用 `POST /market/sync` 同步那個時間框架 |
| 開始模擬交易得到 429 `TOO_MANY_PAPER_SESSIONS` | 進行中的模擬交易已經到上限：先停止不需要的，或調高 `.env` 的 `PAPER_MAX_RUNNING_SESSIONS` 後重新建立 `backend` |
| 模擬交易的 `as_of` 一直沒有前進 | 依序檢查：`docker compose ps` 的 `worker` 與 `scheduler` 是不是都在執行；帳戶的 `waiting_for`（在等哪一筆資料）與 `error_message`；`docker compose logs worker` 裡 `paper_trading.tick_all` 的結果。worker 正忙於長時間的工作時也會延後 |
| 模擬交易停在 `stopping` | 停止是由 worker 執行的：確認 `worker` 與 `scheduler` 在執行，下一輪就會處理。處理一直失敗時看 `error_message`；連續失敗 3 次後帳戶會變成 `failed`（平倉沒有完成） |
| 模擬交易變成 `failed`，訊息提到與已經記錄的歷史不一致 | 那段期間的市場資料在記錄之後被修改或補上了，或程式的行為改變了。已經記錄的內容保持原樣；要繼續請開始新的模擬交易 |
| 模擬交易變成 `failed`，訊息提到「版本不符」 | 程式升級之後規則 / Setup / 特徵 / 撮合引擎的版本改變了：用同一份設定開始新的模擬交易 |
| 模擬交易的 `error_message` 是「更新行情失敗」 | 連不上交易所的公開 API（網路、被限流）：帳戶留在 `running`，下一輪會再試，不計入連續失敗的次數。訊息提到「資金費率不合理」時是資料來源給了不能用的費率：帳戶停在那一次結算之前，等資料來源給出正確的值 |
| 模擬交易變成 `failed`，訊息是「連續 N 次處理失敗」 | 訊息的後半是最後一次失敗的原因（例如合約規格不見、模型載不進來、一次重算要讀的 K 線超過上限）。排除原因之後用同一份設定開始新的模擬交易；已經記錄的內容保持原樣 |
| 開始模擬交易得到 422，訊息是「一次重算要讀取約 N 根 K 線，超過上限」 | 這份設定跑到期限以前一定會超過 `BACKTEST_MAX_BARS`：縮短 `max_days`、減少商品，或改用較大的撮合時間框架 |
| API 回 400 `INVALID_HOST` | 用了 `ALLOWED_HOSTS` 沒有列出的主機名稱連後端：改用 `localhost` / `127.0.0.1`，或把那個名稱加進 `.env` 的 `ALLOWED_HOSTS` 後重新建立 `backend` |
| 前端的清單或明細顯示 `INVALID_RESPONSE`（後端的回應不符合前端預期的格式） | 前端與後端的版本不一致，通常是只重建了其中一個（例如前端要求回測摘要有 `is_small_sample`，舊的後端沒有這個欄位）：`docker compose up -d --build backend worker frontend` 三個一起重建 |
| 前端每個頁面都顯示無法取得資料，`/api/v1/*` 回 400 `INVALID_HOST` | 用了 `FRONTEND_ALLOWED_HOSTS` 沒有列出的主機名稱開啟前端（例如區網 IP 或自訂網域）：改用 `http://localhost:3000`，或把那個名稱加進 `.env` 的 `FRONTEND_ALLOWED_HOSTS` 後重新建立 `frontend` |
| 模型的 `tracking_error` 有內容 | 訓練成功但沒有記錄到 MLflow：`docker compose ps mlflow`、`docker compose logs worker`。模型本身不受影響 |
| MLflow 回 `Invalid Host header` | MLflow 只接受 `mlflow:5000`、`localhost:*`、`127.0.0.1:*` 這幾種 Host。用其他名稱連線時要修改 `docker-compose.yml` 的 `--allowed-hosts` |

---

## 8. 已知限制

- Redis 未設定密碼，只適合目前「僅綁定 127.0.0.1 + Compose 內部網路」的部署方式。
- MLflow 沒有登入機制，連得到它的人可以讀寫所有實驗紀錄與模型檔的副本，所以同樣只綁定 `127.0.0.1`。系統不會從 MLflow 載入模型。MLflow 的映像以 root 執行（官方映像的預設）。
- 模型檔存在 PostgreSQL 裡（單一模型上限 64 MB）。模型很多、很大的時候資料庫與備份會跟著變大；目前沒有清除機制。
- Rate limit 為行程內實作；若以多個 API 行程部署，需改為以 Redis 為後端。
- 沒有 TLS、沒有使用者帳號系統；管理金鑰是唯一的權限機制。**不適合直接暴露在公開網路上。**
- **前端沒有登入機制。** 寫入請求由前端的 server-side proxy 代為附上管理金鑰，所以「連得到前端連接埠的人」就等同擁有管理權限。
  前端連接埠因此只綁定 `127.0.0.1`；若要讓其他機器使用，必須先在前面加上有身分驗證的反向代理。
- 前端 proxy 會拒絕來自其他網站的寫入請求（依 `Sec-Fetch-Site` / `Origin` 判斷），但不帶這些標頭的非瀏覽器用戶端（curl、腳本）不在此防護範圍內。
- 經過前端 proxy 的請求在後端的 rate limit 中會被視為同一個來源；稽核紀錄的 `request_ip` 也是 proxy 的位址，不是使用者的。
- 稽核紀錄的操作者一律是 `admin`（只有一把金鑰）；被拒絕的請求不留稽核紀錄。
- 回測的同時數量上限是軟性的，而且沒有「每個使用者」的配額；回測結果沒有清除機制。
- 模擬交易：成交在已收盤的 K 線上決定，不是逐筆即時撮合；每次處理從頭重算，所以帳戶有期限、數量有上限；
  與其他背景工作共用 worker；進場與出場沒有通知、沒有清除機制；`failed` 的帳戶不能修復後繼續。完整的清單見 PAPER_TRADING.md 第 14 節。
- 前端 proxy 不跟隨後端的重新導向（避免金鑰被帶到其他主機）；API 路徑結尾多一個 `/` 會得到 `502 BACKEND_REDIRECT_BLOCKED`。
- 前端的 Content-Security-Policy 是靜態的，`script-src` 含 `'unsafe-inline'`（改用 nonce 會讓所有頁面變成動態渲染，目前未採用）。
