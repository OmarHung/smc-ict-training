# SMC / ICT AI Trading Research & Training Platform

一套用來**研究、驗證與持續改善** SMC / ICT 交易規則的平台：收集市場資料 → 以可重現的規則引擎辨識市場結構 → 偵測交易 Setup → 建立資料集 → 訓練並評估模型 → 回測 → Paper Trading。

> **重要聲明**
>
> - 本系統是研究工具，**不包含實盤下單功能**：程式裡沒有任何下單的呼叫。`LIVE_TRADING_ENABLED=true` 會讓後端（API、worker、排程）拒絕啟動；用 Docker Compose 啟動時這個值固定是 `false`。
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
| 5 | ML Training | ✅ 已完成並驗證（訓練流程、評估與校準、SHAP、模型登錄與啟用檢查、MLflow、模型訓練頁）；真實資料上沒有模型通過啟用檢查 |
| 6 | Backtesting | ✅ 已完成並驗證（事件驅動回測、決策引擎、風險引擎、績效報告、純規則與 AI 過濾的比較、回測頁）；真實資料上純規則策略扣除成本後是虧損的，沒有模型被證明能改善它 |
| 7 | Paper Trading | ✅ 已完成並驗證（行情更新、在最新行情上執行規則 / 模型 / 決策 / 風險、模擬下單與成交、部位與損益、每一筆的追溯紀錄、排程、模擬交易頁）；**只有模擬，沒有實盤**；成交在已收盤的 K 線上決定，不是逐筆即時撮合 |
| 8 | Continuous Learning & Monitoring | 🟡 監控、警示與型態衰退偵測已完成；模型漂移與重新訓練尚未開始（併入 V2 第 16 階段） |
| V2 | LLM 推理、多 Agent 審查、Hybrid 決策 | 🟡 進行中：審查、知識庫、交易記憶、評估與旁觀都有 API 和前端頁面；**還沒有證據顯示 LLM 能改善交易結果**。狀態見 [IMPLEMENTATION_STATUS.md](docs/IMPLEMENTATION_STATUS.md) |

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
- 用資料集版本訓練模型：Setup 分類（停利 / 停損 / 逾時的機率，Logistic Regression、Random Forest、XGBoost、LightGBM）
  與 Expected R（淨 R、MFE、MAE、持有時間）。機率經過校準；每個指標都與基準並列，
  並以信賴區間判斷「有沒有明確比基準好」；SHAP 說明模型依據哪些特徵；每一次訓練另存一份到 MLflow。
- 登錄模型版本、查看評估報告與每筆 Setup 的預測；模型要通過啟用檢查才能設為使用中（沒有略過的方法）。
- 在前端建立訓練工作、看進度、比較各模型版本在測試集上的數字、查看評估報告（校準曲線、與基準的比較、
  模型解釋、預測、來源），並啟用或停用模型；啟用被拒絕時列出每一項沒有通過的檢查與原因。
- 對指定的標的、日期範圍與 Setup 定義執行**可重現的事件驅動回測**：限價 / 市價 / 觸價進場、停損、停利、
  分批停利、保本、移動停損、持倉期限、掛單過期；手續費、滑價、點差、資金費率；部位大小、槓桿、合約面值與
  數量精度。**回測一定包含交易成本**（設成 0 會被拒絕），一根 K 線之內先後不明的地方往不利的方向判定
  （例外：保本與移動停損每根撮合 K 線收盤才更新，對即時移動的停損而言偏樂觀；預設不啟用，啟用時報告會計數並提醒），
  並有測試驗證不使用未來資料。
- 每一筆交易先通過**決策引擎**（規則 → 市場條件 → 風報比 → 停損 → 模型門檻 → 部位大小 → 風險限制），
  風險限制由**獨立的風險引擎**強制執行（單日虧損、最大回撤、持倉數、總曝險、槓桿、連續虧損、相關部位）。
  模型只能否決交易，不能促成交易。
- 查看績效報告（報酬、勝率與信賴區間、獲利因子、平均 R、最大回撤、Sharpe / Sortino / Calmar、成本拆解、
  多空 / 時段 / 月份 / 定義等分組）、權益曲線與回撤、逐筆交易與每一次成交、進場當下的依據。
- 比較**純規則策略**與**規則 + AI 過濾**：結論只根據模型沒看過的期間（樣本外），附信賴區間；
  包含樣本內交易的績效會被明確標示為高估，不會被呈現成成果。
- 在前端建立回測、看進度、並排比較各策略、切換策略查看報告 / 權益曲線 / 交易明細 / 分組績效。
- 開始**模擬交易（Paper Trading）**：排程每分鐘把最新的 K 線與資金費率補進資料庫（只用公開的市場資料 API），
  在已收盤的 K 線上執行同一套規則引擎、模型門檻、決策引擎、風險引擎與撮合，模擬下單、成交、停損 / 停利、
  資金費率與損益。**成交模型就是回測的那一份程式**：同一份策略設定、同一段行情，模擬交易與回測的結果相同（有測試）。
- 每一個訊號（含沒有進場的）、進場單、部位、每一筆成交都留下紀錄，並記下當時的策略版本、規則 / Setup / 特徵 / 引擎版本、
  模型與門檻、進場條件、預測分數、風險檢查與執行假設。已經記錄的歷史不會被改寫：重算的結果與紀錄不一致時帳戶會停下來。
- 在前端的「模擬交易」頁開始與停止模擬交易，查看帳戶餘額、權益、未實現 / 已實現 / 當日損益、曝險、持倉、
  已出場的交易、訊號與決策、使用中的策略與模型。

**目前還不能做的事**：持續學習與監控（Phase 8：漂移偵測、重新訓練、模型升級與 Rollback、告警）；
逐筆即時的撮合與 WebSocket 行情（模擬交易是每分鐘輪詢已收盤的 K 線）；手動下單 / 平倉；
超參數搜尋、Deep Learning；
SMT Divergence、Power of Three、Turtle Soup 等其餘的 ICT 模型；回測的參數最佳化與強制平倉模擬。
**資料集的統計是標籤的出現頻率，不是策略績效**：在目前的真實資料上，六個內建定義扣除成本後的平均結果都是負的
（見 [LABEL_GENERATION.md](docs/training/LABEL_GENERATION.md) 第 8 節）。它們是研究的起點，**沒有經過獲利能力的驗證**。
**目前沒有任何模型通過啟用檢查**：在真實資料上訓練的七個模型，測試集上都沒有證據比基準好
（見 [ML_TRAINING.md](docs/training/ML_TRAINING.md) 第 13 節）。模型的輸出是機率與預期值，不是交易建議。
**回測的結果是虧損**：2026-01-15 ～ 2026-12-25、BTC 與 ETH、六個內建定義、預設成本，純規則策略 144 筆交易、
報酬率 −13.98%（未扣成本 +4.09%），並在四月底觸發最大回撤限制；在模型沒看過的期間，三個模型的挑選都
「看不出差別」（見 [BACKTESTING.md](docs/backtesting/BACKTESTING.md) 第 12 節）。
回測引擎交付的是可以如實量測策略的工具，**不是有效的策略**。
**模擬交易也一樣**：它交付的是「在最新的行情上持續執行完整流程並如實記錄」的機制。幾天的模擬交易幾乎一定是小樣本，
不能當作策略有效或無效的證據（見 [PAPER_TRADING.md](docs/backtesting/PAPER_TRADING.md)）。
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
| MLflow（訓練紀錄的副本，沒有登入機制） | http://127.0.0.1:5001 |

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

### 訓練模型

```bash
curl -X POST http://127.0.0.1:8000/api/v1/training/jobs \
  -H "X-API-Key: $KEY" -H "Content-Type: application/json" \
  -d '{"name":"setup-outcome-lgbm","dataset_version_id":"'"$VERSION_ID"'",
       "spec":{"task":"classification","algorithm":"lightgbm"}}'

curl "http://127.0.0.1:8000/api/v1/training/jobs/$JOB_ID"                      # 進度與訓練出來的模型
curl "http://127.0.0.1:8000/api/v1/models?task=classification"                 # 各模型在測試集上與基準的比較
curl "http://127.0.0.1:8000/api/v1/models/$MODEL_ID/metrics"                   # 評估報告
curl -X POST -H "X-API-Key: $KEY" "http://127.0.0.1:8000/api/v1/models/$MODEL_ID/activate"   # 沒通過檢查會回 409 與原因
```

同樣的操作也可以在前端的「模型訓練」頁進行；每一次訓練的紀錄另存一份在 MLflow（http://127.0.0.1:5001）。
指標的定義、啟用檢查與限制見 [docs/training/ML_TRAINING.md](docs/training/ML_TRAINING.md)。

### 回測

撮合預設用 5 分鐘 K 線：要先下載回測範圍的 `5m` K 線（上面的範例只下載了 1H / 4H / 1D），
或在設定裡用 `execution.timeframe` 指定其他時間框架。缺少資料時回測會失敗，錯誤訊息會說明缺的是哪一個
（模擬交易則是開始時就回 `409 MARKET_DATA_NOT_READY`）。

```bash
curl -X POST http://127.0.0.1:8000/api/v1/backtests \
  -H "X-API-Key: $KEY" -H "Content-Type: application/json" \
  -d '{"name":"rule-only-1h","spec":{"exchange":"okx","symbols":["BTC-USDT-SWAP"],
       "start":"2026-06-01T00:00:00Z","end":"2026-12-01T00:00:00Z",
       "definitions":["order_block_retest_1h","ote_entry_1h"]}}'

curl "http://127.0.0.1:8000/api/v1/backtests/$BACKTEST_ID"                   # 進度與各策略的摘要
curl "http://127.0.0.1:8000/api/v1/backtests/$BACKTEST_ID/metrics"           # 績效報告
```

同樣的操作也可以在前端的「回測」頁進行。撮合規則、成本與限制見 [docs/backtesting/BACKTESTING.md](docs/backtesting/BACKTESTING.md)。

### 模擬交易（Paper Trading）

策略設定就是回測設定去掉 `start` 與 `end`。需要 `worker` 與 `scheduler` 兩個服務都在執行（`docker compose up -d` 會一起啟動）。

```bash
curl -X POST http://127.0.0.1:8000/api/v1/paper-trading/start \
  -H "X-API-Key: $KEY" -H "Content-Type: application/json" \
  -d '{"name":"paper-1h","spec":{"exchange":"okx","symbols":["BTC-USDT-SWAP"],
       "definitions":["order_block_retest_1h","ote_entry_1h"]}}'

curl http://127.0.0.1:8000/api/v1/paper-trading/performance                   # 帳戶快照與績效（最近的那一個帳戶）
curl http://127.0.0.1:8000/api/v1/paper-trading/positions                     # 還持有的部位
curl http://127.0.0.1:8000/api/v1/paper-trading/trades                        # 已經出場的交易
curl http://127.0.0.1:8000/api/v1/paper-trading/signals                       # 每一個 Setup 與當時的決策
curl -X POST -H "X-API-Key: $KEY" -H "Content-Type: application/json" -d '{}' \
  http://127.0.0.1:8000/api/v1/paper-trading/stop                             # 停止（部位以最後一根的收盤價平倉）
```

同樣的操作也可以在前端的「模擬交易」頁進行。運作方式、留下的紀錄與限制見
[docs/backtesting/PAPER_TRADING.md](docs/backtesting/PAPER_TRADING.md)。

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
| 背景工作 | Celery + Redis（worker；模擬交易的排程由 Celery beat 的 `scheduler` 服務送出） |
| 資料庫 | PostgreSQL 16 |
| 機器學習 | scikit-learn、XGBoost、LightGBM、SHAP；MLflow（實驗追蹤，模型的正本在 PostgreSQL） |
| Frontend | Next.js（App Router）、TypeScript、Tailwind CSS、Lightweight Charts |
| 監控 | Prometheus + Grafana（選用） |
| 部署 | Docker Compose |

機器學習的套件只在 worker 內載入，API 行程不載入它們。Deep Learning 的套件沒有安裝（這一版沒有使用）。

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
                   features（特徵）、labels（標籤）、datasets（資料集）、training（訓練、校準、評估、解釋、啟用檢查）、
                   backtesting（回測引擎與報告）、decision（決策引擎）、risk_management（風險引擎與部位大小）、
                   paper_trading（資料完整到哪裡、帳本、帳戶快照、策略設定）
    workers/       Celery 工作
  alembic/         資料庫 migration
  scripts/         維運腳本
  tests/           unit / integration / leakage（資料洩漏防護）
frontend/          Next.js 管理介面
docs/              文件
infra/             監控設定
data/              資料集與匯出檔（不納入版控）
ml/                GPU 訓練環境的套件清單與實驗結果（見 docs/concepts/PATTERN_NET.md；V1 的模型存在 PostgreSQL，實驗紀錄的副本在 MLflow）
```

---

## 開發

```bash
make help            # 列出所有指令
make infra           # 只啟動 PostgreSQL 與 Redis
make mlflow          # （選用）只啟動 MLflow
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
- 模型訓練的測試：以「特徵與結果的關係已知」的合成資料驗證模型學得到真的關係、在沒有訊號的資料上不會被報告成有效；
  `tests/leakage/` 驗證測試集的答案不影響模型與校準器、標籤欄位進不了模型的輸入、有時間重疊的切分會被拒絕；
  另驗證訓練是確定性的、失敗不留下半成品、沒通過檢查的模型不能啟用。
- 回測的測試：每一種進出場與成本以手算的情境驗證；`tests/leakage/` 驗證之後的 K 線、資金費率與模型分數不改變之前的交易。
- 模擬交易的測試：用假的資料來源一段一段放出行情，逐欄比對資料庫的內容與直接計算的結果；分很多次處理與一次處理到底相同；
  停止之後與同一段範圍的回測相同；`tests/leakage/` 驗證現在之後的資料不被使用、未收盤的 K 線不被信任、
  之後的行情不改變已經記錄的歷史。
- macOS 上請用 `make` 的指令執行後端測試：LightGBM 需要 libomp，`make` 會自動處理
  （見 [ML_TRAINING.md](docs/training/ML_TRAINING.md) 第 12 節）。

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
| [ML_TRAINING.md](docs/training/ML_TRAINING.md) | 模型、校準、評估指標與基準、SHAP、啟用檢查、MLflow、真實資料上的結果、限制 |
| [LLM_EVALUATION.md](docs/training/LLM_EVALUATION.md) | LLM 評估：檢索測驗、行為題庫、有無 LLM / 記憶的成對比較，以及什麼情況不能下結論 |
| [BACKTESTING.md](docs/backtesting/BACKTESTING.md) | 回測的流程、事件順序、撮合規則、成本、績效指標、與基準的比較、真實資料上的結果、限制 |
| [RISK_MANAGEMENT.md](docs/backtesting/RISK_MANAGEMENT.md) | 決策流程、合約規格、部位大小、風險限制、限制 |
| [PAPER_TRADING.md](docs/backtesting/PAPER_TRADING.md) | 模擬交易的運作方式、時間與資料完整性、留下的紀錄與追溯、停止與失敗、API、排程、安全、限制 |
| [DEPLOYMENT.md](docs/operations/DEPLOYMENT.md) | 安裝、設定、操作、備份 |
| [V2_GAP_ANALYSIS.md](docs/V2_GAP_ANALYSIS.md)、[V2_MIGRATION_PLAN.md](docs/V2_MIGRATION_PLAN.md)、[IMPLEMENTATION_STATUS.md](docs/IMPLEMENTATION_STATUS.md) | V2 的差異分析、遷移計畫與實際進度 |
| [V2 本地 AI 升級計畫](docs/V2_LOCAL_AI_PLAN.md)、[Coding Agent Prompt](docs/V2_LOCAL_AI_CODING_AGENT_PROMPT.md) | RTX 5070 Ti 16GB 的模型候選、單 GPU 架構、訓練與增量驗收 |
| [THREAT_MODEL.md](docs/THREAT_MODEL.md)、[adr/](docs/adr/) | LLM 的威脅模型、設計決策 |

