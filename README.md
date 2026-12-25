# SMC / ICT AI Trading Research & Training Platform

一套用來**研究、驗證與持續改善** SMC / ICT 交易規則的平台：收集市場資料 → 以可重現的規則引擎辨識市場結構 → 偵測交易 Setup → 建立資料集 → 訓練並評估模型 → 回測 → Paper Trading。

> **重要聲明**
>
> - 本系統是研究工具，**不包含實盤下單功能**。`LIVE_TRADING_ENABLED=true` 會讓後端拒絕啟動。
> - 歷史回測績效不代表未來獲利。
> - 系統只使用交易所的公開市場資料 API，不需要任何交易所金鑰。

---

## 目前進度

| Phase | 內容 | 狀態 |
|---|---|---|
| 1 | Project Foundation | ✅ 已完成並驗證 |
| 2 | Market Data Engine | ✅ 已完成並驗證（後端、資料收集頁、K 線圖） |
| 3 | SMC / ICT Rule Engine | ✅ 已完成並驗證（規則引擎、分析 API、分析頁、K 線圖疊加） |
| 4 | Setup & Dataset Engine | ✅ 已完成並驗證（Setup 引擎與六個模型、特徵、標籤、資料集、資料集頁、K 線圖的 Setup 圖層） |
| 5 | ML Training | ⬜ 尚未開始 |
| 6 | Backtesting | ⬜ 尚未開始 |
| 7 | Paper Trading | ⬜ 尚未開始 |
| 8 | Continuous Learning & Monitoring | ⬜ 尚未開始 |

**目前可以做的事**：

- 以 Docker Compose 啟動整個系統、查看系統健康狀態與設定。
- 指定標的與日期區間，從 OKX 下載歷史 K 線（回補與增量同步）、合約規格、資金費率，並以 API 查詢。
- 檢查資料品質（缺漏、重複、不合理的 K 線），匯入 / 匯出 CSV、Parquet、TradingView 檔案。
- 對已下載的 K 線執行 SMC / ICT 分析：Swing、BOS / CHoCH / MSS、Displacement、FVG、Order Block / Breaker、
  流動性與 Sweep、Premium / Discount / OTE、交易時段與 Kill Zone。每個概念的定義都可以用參數調整。
- 查詢任何過去時刻「當時已經確認」的分析結果（`as_of`）——分析不使用未來的資料，並有測試驗證。
- 在前端建立與重新執行分析、查看多時間框架的摘要，並在 K 線圖上疊加分析結果
  （Swing、BOS / CHoCH / MSS、FVG、Order Block、流動性、Premium / Discount、交易時段、Kill Zone / Macro）；
  每個圖層可以個別開關，點選標記可以看到它的時間、價格區間、判斷依據、規則版本與狀態。
- 以設定檔定義交易 Setup（必要 / 加分 / 排除條件、進場、停損、停利、失效），內建六個模型：
  Sweep + MSS + FVG、Order Block Retest、Breaker Retest、OTE Entry、Silver Bullet、Judas Swing。
- 用歷史資料建立**可重現、可檢查**的訓練資料集：偵測 Setup → 擷取成立當下的特徵 → 以 Triple Barrier 產生標籤
  （含手續費與滑價；同一根 K 線先後不明時保守判定）→ 依時間切成訓練 / 驗證 / 測試（purge + embargo，不隨機洗牌）
  → 自動品質檢查 → 匯出 CSV / Parquet。每個版本記錄配方、輸入資料與內容的雜湊，同樣的輸入一定得到同樣的內容。
- 在前端建立資料集、查看品質檢查、統計與樣本，並在 K 線圖上疊加 Setup 的進場區域、停損與停利。

**目前還不能做的事**：訓練、回測、Paper Trading（Phase 5–8）；即時的 Setup 偵測；
SMT Divergence、Power of Three、Turtle Soup 等其餘的 ICT 模型。
**資料集的統計是標籤的出現頻率，不是策略績效**：在目前的真實資料上，六個內建定義扣除成本後的平均結果都是負的
（見 [LABEL_GENERATION.md](docs/training/LABEL_GENERATION.md) 第 8 節）。它們是研究的起點，**沒有經過獲利能力的驗證**。
**永遠不會做的事**：實盤下單。系統沒有任何下單程式碼，也不需要交易所的 API Key。

詳細任務、驗收標準與驗證紀錄見 [docs/DEVELOPMENT_ROADMAP.md](docs/DEVELOPMENT_ROADMAP.md)。

---

## 快速開始

需求：Docker 與 Docker Compose。

```bash
cp .env.example .env

# 產生三個必填機密，填入 .env
openssl rand -hex 24   # POSTGRES_PASSWORD
openssl rand -hex 32   # ADMIN_API_KEY
openssl rand -hex 16   # GRAFANA_ADMIN_PASSWORD

docker compose up -d --build
curl http://127.0.0.1:8000/api/v1/health
```

| 服務 | 位址 |
|---|---|
| 管理介面 | http://127.0.0.1:3000 |
| API | http://127.0.0.1:8000 |
| API 文件 | http://127.0.0.1:8000/docs |

### 下載歷史資料

```bash
KEY=$(grep '^ADMIN_API_KEY=' .env | cut -d= -f2-)

curl -X POST http://127.0.0.1:8000/api/v1/market/sync \
  -H "X-API-Key: $KEY" -H "Content-Type: application/json" \
  -d '{"symbols":["BTC-USDT-SWAP"],"timeframes":["1H","4H","1D"],
       "mode":"backfill","start":"2024-01-01T00:00:00Z"}'

curl "http://127.0.0.1:8000/api/v1/market/sync-jobs?limit=10"      # 進度
curl  http://127.0.0.1:8000/api/v1/market/quality-reports          # 資料品質
curl "http://127.0.0.1:8000/api/v1/market/candles?symbol=BTC-USDT-SWAP&timeframe=1D&limit=5"
```

### 執行 SMC / ICT 分析

```bash
curl -X POST http://127.0.0.1:8000/api/v1/analysis/run \
  -H "X-API-Key: $KEY" -H "Content-Type: application/json" \
  -d '{"symbol":"BTC-USDT-SWAP","timeframes":["1H","4H","1D"]}'

curl "http://127.0.0.1:8000/api/v1/analysis/runs?symbol=BTC-USDT-SWAP"          # 進度
curl "http://127.0.0.1:8000/api/v1/analysis/snapshot?symbol=BTC-USDT-SWAP"      # 各時間框架的摘要
curl "http://127.0.0.1:8000/api/v1/analysis/fvg?symbol=BTC-USDT-SWAP&timeframe=1H&open_only=true&limit=20"
```

同樣的操作也可以在前端的「SMC / ICT 分析」頁進行；結果會疊加在「K 線圖」頁。
規則的定義與可調整的參數見 [docs/concepts/SMC_RULES.md](docs/concepts/SMC_RULES.md)。

### 建立訓練資料集

下面三個定義只需要上面下載的 1H 與 4H K 線（有 15m 的話會用來判斷同一根 K 線內的先後，沒有則保守判定）。

```bash
curl -X POST http://127.0.0.1:8000/api/v1/datasets/build \
  -H "X-API-Key: $KEY" -H "Content-Type: application/json" \
  -d '{"name":"btc-1h","recipe":{"symbols":["BTC-USDT-SWAP"],
       "start":"2024-06-01T00:00:00Z","end":"2026-12-01T00:00:00Z",
       "definitions":["order_block_retest_1h","breaker_retest_1h","ote_entry_1h"]}}'

curl "http://127.0.0.1:8000/api/v1/datasets?name=btc-1h"                      # 進度與品質檢查
curl "http://127.0.0.1:8000/api/v1/datasets/$VERSION_ID/statistics"             # 統計
curl -o train.csv "http://127.0.0.1:8000/api/v1/datasets/$VERSION_ID/export?format=csv&split=train"
```

同樣的操作也可以在前端的「資料集」頁進行。Setup 的定義見 [docs/strategies/ICT_MODELS.md](docs/strategies/ICT_MODELS.md)，
特徵見 [docs/training/FEATURE_ENGINEERING.md](docs/training/FEATURE_ENGINEERING.md)，
標籤、切分與品質檢查見 [docs/training/LABEL_GENERATION.md](docs/training/LABEL_GENERATION.md)。

### 沒有網路時

可以改匯入 repo 內附的真實資料（[`data/raw/demo/`](data/raw/demo/README.md)）：

```bash
docker compose exec backend python -m scripts.import_candles \
  --file /workspace/data/raw/demo/okx_BTC-USDT-SWAP_1H_2026-01-01_2026-12-01.parquet \
  --symbol BTC-USDT-SWAP --timeframe 1H
```

完整的設定說明、日常操作、備份與疑難排解見 [docs/operations/DEPLOYMENT.md](docs/operations/DEPLOYMENT.md)。

---

## 技術組成

| 層 | 技術 |
|---|---|
| Backend | Python 3.12、FastAPI、SQLAlchemy 2.x（API 為 async、worker 為 sync）、Alembic、Polars（檔案匯入 / 匯出） |
| 背景工作 | Celery + Redis |
| 資料庫 | PostgreSQL 16 |
| Frontend | Next.js（App Router）、TypeScript、Tailwind CSS、Lightweight Charts |
| 監控 | Prometheus + Grafana（選用） |
| 部署 | Docker Compose |

機器學習相關的套件（scikit-learn、LightGBM、XGBoost、MLflow…）會在 Phase 5 加入，不預先安裝未使用的依賴。

---

## 專案結構

```
backend/
  app/
    api/v1/        REST API 路由
    core/          設定、錯誤處理、權限、rate limit、指標
    database/      Engine / Session
    models/        SQLAlchemy ORM model
    schemas/       API request / response schema
    services/      應用層流程
    repositories/  資料存取
    adapters/      外部系統實作（交易所…）
    modules/       領域邏輯：market_data（資料驗證與同步策略）、smc（規則引擎）、setups（Setup 引擎與模型）、
                   features（特徵）、labels（標籤）、datasets（資料集）；其餘各階段陸續加入
    workers/       Celery 工作
  alembic/         資料庫 migration
  scripts/         維運腳本
  tests/           unit / integration / leakage（資料洩漏防護）
frontend/          Next.js 管理介面
docs/              文件
infra/             監控設定
data/              資料集與匯出檔（不納入版控）
ml/                模型與實驗紀錄（不納入版控）
```

---

## 開發

```bash
make help            # 列出所有指令
make infra           # 只啟動 PostgreSQL 與 Redis
make migrate         # 套用 migration + 建立初始參考資料
make backend-dev     # 本機啟動 API
make worker-dev      # 本機啟動 Celery worker
make frontend-dev    # 本機啟動前端
```

## 測試

```bash
make test            # 後端：單元 + 整合測試（含覆蓋率）
make test-unit       # 後端：只跑不需要外部服務的單元測試
make lint            # 後端：ruff + bandit
make frontend-check  # 前端：lint + 測試 + 建置
```

- 整合測試使用獨立的 `<POSTGRES_DB>_test` 資料庫。
- 測試會驗證：migration 可往返（upgrade → downgrade → upgrade）、ORM model 與 migration 一致。
- 市場資料的測試使用假的資料來源與 mock transport，不需要網路；另有以 repo 內附的真實資料（`data/raw/demo/`）進行的匯入測試。
- 規則引擎的測試：以合成 K 線建立「結果可以事先推算」的案例逐一比對；`tests/leakage/` 驗證不使用未來資料
  （只給前 N 根與給全部，在第 N 根的結果相同；改變未來的 K 線不影響過去的結果），並以內附的真實 K 線再驗證一次。
- Setup、特徵、標籤與資料集的測試：每個模型以手算的合成情境驗證（多、空各一）；`tests/leakage/` 驗證
  Setup 與特徵不受之後的 K 線影響、標籤不使用成立之前與結果決定之後的 K 線、切分沒有時間上的重疊、內容雜湊可重現；
  標籤另以隨機產生的逐筆價格當作真相，驗證 K 線判定的結果不會比真相樂觀。

---

## 文件

| 文件 | 內容 |
|---|---|
| [DEVELOPMENT_ROADMAP.md](docs/DEVELOPMENT_ROADMAP.md) | 各階段任務、驗收標準、實際驗證紀錄 |
| [ARCHITECTURE.md](docs/architecture/ARCHITECTURE.md) | 系統架構、模組邊界、防止 look-ahead 的設計 |
| [DATABASE_DESIGN.md](docs/architecture/DATABASE_DESIGN.md) | 資料表、索引、約束、保留政策 |
| [API_REFERENCE.md](docs/api/API_REFERENCE.md) | 已實作的 API |
| [SMC_RULES.md](docs/concepts/SMC_RULES.md) | SMC / ICT 規則的實際定義、參數、驗證方式與已知限制 |
| [ICT_MODELS.md](docs/strategies/ICT_MODELS.md) | Setup 定義的格式、六個進場模型、內建定義、尚未實作的模型 |
| [FEATURE_ENGINEERING.md](docs/training/FEATURE_ENGINEERING.md) | 特徵清單、計算原則、已知限制 |
| [LABEL_GENERATION.md](docs/training/LABEL_GENERATION.md) | Triple Barrier 標籤的判定規則、資料集的切分 / 權重 / 品質檢查、真實資料上的結果 |
| [DEPLOYMENT.md](docs/operations/DEPLOYMENT.md) | 安裝、設定、操作、備份 |

以下文件會在對應功能實作時建立（**目前不存在**，不建立空白文件）：
`ML_TRAINING.md`、`BACKTESTING.md`、`RISK_MANAGEMENT.md`、`PAPER_TRADING.md`。
