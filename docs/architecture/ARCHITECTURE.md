# Architecture

> 本文件同時包含「已實作的架構」與「後續階段的設計」。
> 每一節標題都會標示狀態：**［已實作］** 或 **［設計，尚未實作］**。設計內容在實作時可能調整，調整後會回頭更新本文件。

最後更新：2026-12-26（Phase 7）

---

## 1. 系統定位

SMC / ICT AI Trading **Research & Training** Platform：一套用來研究、驗證與持續改善 SMC / ICT 交易規則的平台。

它要回答的問題是「這個 Setup 在歷史上的統計表現如何、模型如何評估它、依據是什麼」，而不是產生一個黑箱訊號。

**不在範圍內**：實盤下單。系統目前沒有任何實盤下單程式碼，`LIVE_TRADING_ENABLED=true` 會讓後端（API、worker、排程）拒絕啟動；Docker Compose 固定傳 `false`。

### 不可妥協的原則

| 原則 | 在架構上如何落實 |
|---|---|
| 不使用未來資料 | 規則引擎是逐根 K 線更新的狀態機，只接收**已收盤**的 K 線（第 4 節） |
| 判斷可追溯 | 每個偵測結果都記錄來源 K 線、確認時間、參數與規則版本（第 5 節） |
| 定義明確且可配置 | 每個 SMC / ICT 概念都有獨立的設定物件，設定會被雜湊成版本識別 |
| 規則、模型、風險、執行分離 | 四個獨立模組，彼此只透過明確的資料結構溝通（第 3 節） |
| 不假裝模型有效 | 資料量不足或未優於基準時如實呈現；啟用模型需通過預先定義的門檻 |
| 回測必須含成本 | 手續費、滑價、Funding 是執行模型的必要輸入，不是選項；手續費或滑價設成 0 的回測會被拒絕 |

---

## 2. 執行期架構［已實作］

```mermaid
flowchart LR
    Browser["瀏覽器"]
    subgraph compose["Docker Compose（對外只綁定 127.0.0.1）"]
        FE["frontend<br/>Next.js :3000"]
        BE["backend<br/>FastAPI :8000"]
        WK["worker<br/>Celery"]
        SC["scheduler<br/>Celery beat"]
        MG["migrate<br/>（一次性）"]
        PG[("postgres :5432")]
        RD[("redis :6379")]
        MF["mlflow :5000<br/>訓練紀錄的副本"]
        PM["prometheus<br/>（選用）"]
        GF["grafana<br/>（選用）"]
    end
    EX["交易所公開 API<br/>（唯讀市場資料）"]

    Browser -->|"/api/v1/* 與頁面"| FE
    FE -->|"server-side proxy<br/>寫入請求附加 X-API-Key"| BE
    BE -->|async| PG
    BE -->|"派送工作 / 快取"| RD
    RD --> WK
    SC -->|"每分鐘送出<br/>模擬交易的處理"| RD
    WK -->|sync| PG
    WK -->|"下載市場資料、更新模擬交易的行情<br/>（rate limit + 重試）"| EX
    WK -->|"訓練成功之後記錄<br/>（失敗不影響訓練）"| MF
    MG -->|"alembic upgrade head<br/>+ 初始參考資料"| PG
    PM -->|"/metrics"| BE
    GF --> PM
```

| 服務 | 職責 | 備註 |
|---|---|---|
| `frontend` | 管理介面；同時是瀏覽器與後端之間的 proxy | 管理金鑰只存在 server-side 環境變數 |
| `backend` | 版本化 REST API；只做查詢與派送工作，不執行耗時運算 | async SQLAlchemy；不載入 scikit-learn、XGBoost、LightGBM、SHAP、MLflow |
| `worker` | 所有耗時工作：資料同步、分析、資料集、訓練、回測、模擬交易的處理 | sync SQLAlchemy |
| `scheduler` | Celery beat：每隔 `PAPER_TICK_INTERVAL_SECONDS` 把 `paper_trading.tick_all`、每隔 `OBSERVATION_INTERVAL_SECONDS` 把 `agents.observe_all` 送進佇列 | 只送出工作，不執行任何運算、不連資料庫；只能有一個 |
| `migrate` | 套用 migration、建立初始參考資料後結束 | `backend` / `worker` 等它成功才啟動 |
| `postgres` | 唯一的事實來源（source of truth） | named volume |
| `redis` | Celery broker / result backend、快取 | |
| `mlflow` | 實驗追蹤：每一次訓練的設定、指標與模型檔的**副本** | 正本在 `postgres`；這個服務停掉不影響訓練、查詢與啟用。沒有登入機制 |
| `prometheus` / `grafana` | 指標收集與儀表板 | `--profile monitoring` 才啟動 |

### 後端分層［已實作］

```
backend/app/
  api/v1/        路由：只做參數驗證、呼叫 service、包裝回應（保持精簡）
  schemas/       Pydantic request / response schema（與 ORM model 分離）
  services/      應用層流程（組合 repository 與領域模組）
  repositories/  資料存取（查詢語句集中管理，sync / async 共用同一份語句）
  models/        SQLAlchemy ORM model
  modules/       領域邏輯：純 Python，不依賴 FastAPI / 資料庫
  adapters/      外部系統的實作（交易所 API…），實作 modules 定義的介面
  workers/       Celery 應用程式與工作定義
  core/          設定、日誌、錯誤處理、權限、rate limit、指標
  database/      Engine / Session / Declarative Base
```

依賴方向：`api → services → (repositories, modules)`；`adapters → modules`。
`modules/` 內的領域邏輯不可以 import `api`、`services`、`models` 或任何交易所專屬的程式碼。

### 統一回應格式［已實作］

```json
{ "success": true, "data": { }, "error": null, "meta": null }
```

錯誤時 `success=false`、`error={code, message, details}`。未預期的例外只回傳 `INTERNAL_ERROR`，細節只寫入伺服器日誌。

---

## 3. 模組邊界

### 3.1 資料流［到 Paper Trading 為止已實作；Monitoring / Retraining 為設計］

```mermaid
flowchart TD
    MD["Market Data<br/>(Phase 2)"] --> RE["SMC / ICT Rule Engine<br/>(Phase 3)"]
    RE --> MTF["Multi-Timeframe Context<br/>(Phase 3)"]
    MTF --> SD["Setup Detection<br/>(Phase 4)"]
    MTF --> FE["Feature Engineering<br/>(Phase 4)"]
    SD --> LB["Label Generation<br/>(Phase 4)"]
    FE --> DS["Dataset Store<br/>(Phase 4)"]
    LB --> DS
    DS --> ML["ML Training / Evaluation<br/>(Phase 5)"]
    ML --> DE["Decision Engine<br/>(Phase 6)"]
    SD --> DE
    DE --> RK["Risk Engine<br/>(Phase 6)"]
    RK --> EXE["Execution Model<br/>(Phase 6)"]
    EXE --> BT["Backtest<br/>(Phase 6)"]
    EXE --> PT["Paper Trading<br/>(Phase 7)"]
    PT --> MON["Monitoring / Retraining<br/>(Phase 8)"]
    BT --> MON
```

### 3.2 各模組的職責與禁止事項

| 模組 | 階段 | 負責 | 輸入 | 輸出 | 不可以做的事 |
|---|---|---|---|---|---|
| `market_data` | 2 ✅ | 收集、驗證、儲存市場資料 | 交易所 API、檔案 | 已驗證的 K 線等 | 產生不存在的資料；把未收盤 K 線當成已確認 |
| `smc` | 3 ✅ | 結構、流動性、OB、FVG、Displacement、Premium/Discount、Sessions / Kill Zones / 開盤價 | 已收盤 K 線 | 帶有確認時間的偵測結果 | 讀取未來 K 線；依賴 ML 或資料庫；把 UTC 時段寫死 |
| `smc.multi_timeframe` | 3 ✅ | 依「收盤時間」對齊各時間框架 | 各時間框架的引擎狀態 | 某一時刻的市場脈絡 | 讓低週期看到尚未收盤的高週期 K 線 |
| `setups`（含模型 plugin） | 4 ✅ | 依設定檔判斷交易 Setup；六個進場模型各自是獨立的 plugin，有自己的規則、參數與測試 | 市場脈絡 | Setup（進場區、SL、TP、條件明細、依據） | 用單一總分決定進場；修改 `smc` 的核心判定 |
| `features` | 4 ✅ | 產生可重現、有版本的特徵 | Setup 成立當下的市場脈絡 | 特徵（名稱 → 數值） | 使用該時間點之後的任何資訊；補值 |
| `labels` | 4 ✅ | Triple Barrier 標籤 | 交易計畫 + 成立之後的 K 線 | 標籤與判定依據 | 把標籤資訊回流到特徵；假設 TP 先成交 |
| `datasets` | 4 ✅ | 配方、市場狀態、組裝、切分、權重、統計、品質檢查 | Setup + 特徵 + 標籤 | 資料集版本 | 隨機打亂後切分；用驗證 / 測試集的資訊計算權重 |
| `training` | 5 ✅ | 訓練、校準、評估（與基準比較）、解釋、啟用檢查 | 資料集版本 + 訓練設定 | 模型 + 評估報告 + 每筆 Setup 的預測 | 把未校準的輸出稱為勝率；未經評估就啟用模型；重新切分或洗牌；用驗證集 / 測試集配適模型；決定進場或部位大小 |
| `decision` | 6 ✅ | 把 Setup 變成 BUY / SELL / WAIT / REJECT；每一步都留下原因 | Setup、模型分數（可以沒有）、帳戶狀態 | 決策 + 核准的下單內容 | 因為模型分數高就放行沒通過規則或風險檢查的 Setup |
| `risk_management` | 6 ✅ | 合約規格、部位大小、帳戶的風險限制 | 帳戶狀態、交易計畫、合約規格 | 允許 / 拒絕 + 下單張數 | 被 ML 預測覆寫；做任何預測 |
| `backtesting` | 6 ✅ | 事件驅動回測、成交模擬、績效、與基準的比較 | 已收盤的 K 線、資金費率、Setup、執行假設 | 逐筆交易、權益曲線、績效報告 | 用未來資料決定成交；不計成本；用模型看過的期間下結論 |
| `paper_trading` | 7 ✅ | 在最新的行情上持續執行完整流程並記錄：資料完整到哪一刻、帳本、帳戶快照、策略設定 | 最新的已收盤 K 線與資金費率 + 以上所有模組 | 訊號與決策、模擬進場單、部位、交易明細、權益、帳戶快照 | 連接實盤下單；使用還沒收盤的 K 線；改寫已經記錄的歷史；自己實作另一套撮合 |
| `monitoring` | 8 | 漂移、績效衰退、重新訓練流程 | 預測與實際結果 | 警示、候選模型 | 自動升級未通過門檻的模型 |

### 3.3 Market Data 模組［已實作］

```
modules/market_data/        純領域邏輯（不碰資料庫、不知道是哪一家交易所）
  types.py                  不可變的領域型別：Candle、InstrumentSpec、FundingRate…
  provider.py               MarketDataProvider 介面與能力宣告（DataCapability）
  validation.py             K 線驗證、去重、缺漏偵測、完整性摘要（串流）、收盤確認
  backfill.py               翻頁策略：回補（新→舊）、增量（舊→新，逐段確認連續）
  resilience.py             rate limiter、重試策略
  candle_files.py           CSV / Parquet 讀寫
adapters/exchanges/
  okx.py                    OKX 公開 REST API 的實作（唯一知道 OKX 細節的地方）
  registry.py               交易所代碼 → provider
repositories/market_data.py 查詢語句與寫入（upsert）
services/
  market_sync.py            同步工作的執行流程（worker 內，同步）
  market_import.py          檔案匯入
  market_export.py          檔案匯出
  market_quality.py         品質報告
  market_api.py             API 用的查詢與「建立工作 → 派送」（非同步）
workers/market_tasks.py     Celery 工作：自動重試、從進度游標繼續
```

**加入新的交易所**只需要：實作 `MarketDataProvider`、在 `registry.py` 註冊、在 `exchanges` 表新增一筆。
同步流程、驗證、儲存、API 都不需要修改；策略與規則邏輯完全不知道資料來自哪一家交易所。

同步的關鍵設計：

| 設計 | 原因 |
|---|---|
| 每抓完一頁就 commit 並更新 `progress_cursor` | 中斷時已完成的部分不會遺失；重跑從游標繼續 |
| 回補由新到舊、增量由舊到新 | 回補遇到上市日之前沒有資料時自然停止；增量的進度永遠連續，失敗也不會留下沒被發現的空洞 |
| 已收盤的 K 線不可覆寫（`ON CONFLICT … WHERE is_closed = false`） | 歷史資料是不可變的事實；資料集與回測才能重現 |
| 收盤時間還沒到 → 一律存成未收盤 | 不信任來源的「已收盤」標記；未收盤的 K 線不會進入任何分析 |
| 不合理的 K 線被拒絕並記錄，不會被修正或補值 | 系統不產生不存在的市場資料 |
| 增量同步的每一段都確認「最舊的一根接得上起點」，接不上就繼續往回要 | 不假設資料來源一次就給滿整段；來源每次少給時也不會留下空洞 |
| 增量同步的起點取「最後一根已收盤」與「最早一根未確認」中較早者 | 先前沒有被確認到的 K 線不會被永遠跳過 |
| 同一個工作執行期間持有 PostgreSQL advisory lock（獨立連線） | 佇列重複投遞長時間的工作時不會同時執行兩份；worker 異常終止時鎖自動釋放 |
| 品質報告檢查的是資料庫裡實際存下來的資料，並以串流方式讀取 | 報告反映的是後續分析真正會用到的內容；一分鐘線回補數年也不會耗盡記憶體 |
| 檔案匯入對可疑的內容一律整檔拒絕（間隔與時間框架不符、未來的 K 線、預設任何一列被拒絕） | 已收盤的 K 線寫入後無法再修正，寧可不匯入 |
| 寫進工作紀錄的錯誤訊息只保留本模組自己定義的例外內容 | 這個欄位可以透過 API 讀到；資料庫或程式錯誤的文字可能夾帶 SQL 與參數 |
| 資料庫連線固定使用 UTC | 讀出的時間不受伺服器或資料庫預設時區影響 |
| 資料來源不支援的資料類型拋出 `UnsupportedDataError` | 明確回報「沒有」，而不是回傳空值或假資料 |

### 3.4 SMC / ICT 規則引擎模組［已實作］

```
modules/smc/                    純領域邏輯（不碰資料庫、不知道是哪一家交易所）
  types.py                      不可變的領域型別：Bar、SwingPoint、StructureBreak、Zone、LiquidityLevel…
                                以及「由時間欄位重建歷史狀態」的函式
  config.py / config_io.py      規則設定、規則版本、識別碼；由 JSON 還原並嚴格驗證
  indicators.py                 遞增式的 ATR 與移動平均
  swings.py                     Swing High / Low
  structure.py                  BOS / CHoCH / MSS
  displacement.py               Displacement
  fvg.py / order_blocks.py      FVG 與 Order Block 的判定
  zones.py                      價格區域的生命週期：回測、填補、失效、反轉、過期
  liquidity.py                  流動性價位、Raid、Sweep
  premium_discount.py           Dealing Range、Premium / Discount、OTE
  windows.py / sessions.py      時間視窗（日 / 週 / 月、交易時段）、開盤價；時區與日光節約時間
  engine.py                     SmcEngine：依固定順序組合以上元件；每根 K 線結束時自我檢查
  multi_timeframe.py            依收盤時間合併多個時間框架
  summary.py                    狀態摘要（標準化輸出）
repositories/analysis.py        讀取已收盤的 K 線；查詢結果（時間視窗、as_of）
repositories/analysis_rows.py   引擎結果 → 資料列；批次寫入
services/analysis_run.py        一次分析的執行流程（worker 內，同步）
services/analysis_api.py        API 用的查詢與「建立分析 → 派送」（非同步）
workers/analysis_tasks.py       Celery 工作
```

規則的定義見 [`docs/concepts/SMC_RULES.md`](../concepts/SMC_RULES.md)。關鍵設計：

| 設計 | 原因 |
|---|---|
| 引擎是逐根更新的狀態機，對外只有 `on_bar(已收盤的 K 線)` | 結構上拿不到未來的資料，不是靠「小心撰寫」來避免 |
| 每根 K 線處理完後，檢查這根產生的每筆結果的確認時間都落在這根 K 線內 | 規則的實作有誤時立刻失敗（`LookAheadError`），不會悄悄產生有洩漏的結果 |
| 一次分析是不可變的快照，記錄規則版本、完整設定、輸入 K 線的檢查碼 | 結果可以重現；不同定義的結果可以並存而不混淆 |
| 一次分析的全部結果在單一交易內寫入 | 失敗時不會留下只寫了一半的結果 |
| 有生命週期的結果只存「最後的狀態 + 每次變化的時間」，歷史狀態由一份共用的函式重建 | 不必為每根 K 線存一份狀態，仍然能回答任何時刻的狀態；引擎與 API 不會各寫一套而不一致 |
| 所有結果查詢都支援 `as_of` | 圖表、之後的 Setup 偵測與除錯，都能重現「當時看得到什麼」 |
| 由 JSON 還原設定時，不認得的參數、錯誤的型別與範圍一律拒絕；型別不做轉換，數值有上限 | 打錯參數名稱時不會被默默忽略，讓人以為設定已經生效；極端的值不能拿來耗盡記憶體或時間 |
| 執行前重新核對設定的識別碼、每根 K 線的收盤時間 | 設定或資料被改壞時直接失敗，不產生「看起來正常」的結果 |
| 單次分析有 K 線根數上限（`ANALYSIS_MAX_BARS`）與時間上限（`ANALYSIS_TIME_LIMIT_SECONDS`） | 避免一次請求長時間占用 worker 與資料庫 |
| 執行中的分析持有 advisory lock；worker 啟動時把「狀態是執行中、卻沒有人持有鎖」的分析標成失敗 | worker 被強制結束後，狀態不會永遠停在執行中；仍在執行的分析不會被誤判 |
| 派送失敗時，只把資料庫裡仍是 `pending` 的工作標成失敗 | 佇列回報失敗但訊息其實已送達時，不會蓋掉 worker 已經寫入的狀態 |
| 查詢結果的視窗不可以從 `as_of` 之後開始 | 否則有生命週期的結果會透露 `as_of` 之後才發生的事 |
| 尋找 Equal Highs / Lows 的對象時，只查價格相近、尚未被取走的價位（依價格排序的索引） | 處理時間與 K 線數量成正比；原本每次掃過歷來所有價位，資料一多就變成平方成長 |
| 規則引擎不 import 資料庫、FastAPI 或交易所的程式碼 | 之後的資料集產生、回測與 Paper Trading 可以直接使用同一份引擎 |

### 3.5 Setup、特徵、標籤與資料集模組［已實作］

```
core/trading.py                 TradeDirection（做多 / 做空），規則、標籤、資料集共用
modules/setups/                 純領域邏輯
  definition.py / definition_io.py   Setup 定義：必要 / 加分 / 排除條件、進場、停損、停利、失效；由 JSON 還原並嚴格驗證
  definitions/*.json            六份內建定義
  models/                       六個進場模型（plugin）：各自宣告名稱、專屬條件、參數型別，實作「這根 K 線有沒有新的候選」
  registry.py                   模型的登記
  plan.py                       共用：候選 → 交易計畫（進場價、停損、停利、期限）與狀態（valid / rejected / excluded）
  engine.py                     SetupEngine：以共用時鐘逐根執行多個時間框架的規則引擎，再評估 Setup
modules/features/
  extractor.py                  特徵的擷取（Setup 成立當下）
  tracker.py / price_action.py  逐根累積的已確認事件、價格行為指標
modules/labels/
  triple_barrier.py             判定規則
  candles.py                    方向正規化（多空共用一套規則）
  lower_timeframe.py            小週期資料的採用條件
modules/datasets/
  recipe.py / recipe_io.py      建置配方：驗證、展開內建定義、識別碼；由 JSON 還原
  regime.py                     市場狀態（趨勢、波動）
  builder.py                    單一商品：偵測 → 特徵 → 市場狀態 →（之後）標籤
  splits.py                     時間序切分、purge / embargo、walk-forward、平均唯一性
  assembly.py / records.py      多商品合併、篩選、切分、權重、內容雜湊
  statistics.py / quality.py    統計、品質檢查
models/dataset.py               feature_datasets、dataset_versions、detected_setups、feature_records、labels
repositories/datasets.py        寫入與查詢
services/dataset_source.py      讀取已收盤的 K 線與資金費率；輸入資料的雜湊與檢查
services/dataset_build.py       一次建置的執行流程（worker 內，同步）
services/dataset_api.py         API 用的查詢與「建立版本 → 派送」（非同步）
services/dataset_export.py      CSV / Parquet 匯出
services/job_runner.py          分析與資料集建置共用的工作執行流程（鎖、狀態、重試、時間上限）
workers/dataset_tasks.py        Celery 工作 `datasets.build`
```

概念與規則見 [`ICT_MODELS.md`](../strategies/ICT_MODELS.md)、
[`FEATURE_ENGINEERING.md`](../training/FEATURE_ENGINEERING.md)、
[`LABEL_GENERATION.md`](../training/LABEL_GENERATION.md)。關鍵設計：

| 設計 | 原因 |
|---|---|
| 建置分成「逐根處理（只看過去）」與「產生標籤（只看未來）」兩個階段 | 時間的界線一目了然：特徵在 Setup 成立的那一刻擷取完畢，標籤之後才算，不會回頭影響特徵 |
| Setup 偵測直接使用 Phase 3 的 `MultiTimeframeEngine` 逐根執行，不讀資料庫裡的分析結果 | 與分析流程是同一份規則引擎；大週期的資料只會用到當下已收盤的 |
| 條件分成必要 / 加分 / 排除三種角色，逐項記錄成立與否 | 不用單一總分決定進場；每個 Setup 為什麼成立、為什麼不算都查得到 |
| 模型只負責「找候選」，交易計畫由共用的 `plan.py` 產生 | 進場、停損、停利的規則只有一份；新增模型不需要重寫 |
| Setup 記錄成立當下的價格（`reference_price`） | 標籤要知道停利在成立時是否還在價格前方，才不會把回撤型的進場誤判成「先到停利」 |
| 配方在建立時展開內建定義並完成所有檢查 | 之後內建設定檔改了，舊版本的配方不會跟著變；拿得到配方就代表可以建置 |
| 每個版本記錄配方識別碼、輸入資料的雜湊、內容的雜湊 | 同一份配方加上同一批資料一定得到同樣的內容，可以驗證 |
| 資料庫的內容、匯出的檔案、內容雜湊都由同一份標準表示產生 | 三者不會各說各話 |
| 所有商品共用時間的切分界線；較早一段的標籤區間伸進下一段就剔除（purge / embargo） | 不同商品高度相關；只依成立時間切開，訓練集仍然會用到測試期間的價格 |
| 切分完成之後再獨立檢查一次時間上的重疊 | 切分的實作有誤時，品質檢查會是 `fail`，不會悄悄產生有洩漏的資料集 |
| 一次建置的全部內容在單一交易內寫入；版本建好之後不再更動 | 失敗時不會留下只寫了一半的資料集；要換設定就建立新的版本 |
| 單次建置有 K 線根數上限（`DATASET_MAX_BARS`）與時間上限（`DATASET_TIME_LIMIT_SECONDS`） | 避免一次請求長時間占用 worker |
| 建置中的版本持有 advisory lock；worker 啟動時把被中斷的版本標成失敗 | 與分析共用 `job_runner.py`，行為一致 |
| 已經結束的工作（成功或失敗）不會因為又收到一則訊息就重跑；失敗的工作要先由 retry 改回 `pending` | 同一個工作的訊息可能不只一則（重複按 retry、佇列重新投遞）。每多一則就重跑的話，一個會跑到時間上限的建置會白白多跑好幾個小時 |
| 時間上限有三層：工作自己的檢查（逐根處理與產生標籤時）→ worker 的軟性上限（多 60 秒，照一般失敗處理）→ 硬性上限（多 300 秒，強制結束子行程） | 工作卡在自己的檢查到不了的地方（例如等資料庫）時，仍然會留下清楚的失敗狀態，而不是停在 `running` |
| 多時間框架引擎檢查每根 K 線的長度等於它的時間框架 | 大週期的 K 線以收盤時間排進時間軸；收盤時間標錯的資料會讓「還沒收盤的大週期」提早被看到 |
| 匯出的欄位由版本的特徵清單決定，分批從資料庫串流讀取；單次筆數與同時進行的數量都有上限 | 每一段、每個時間範圍的檔案欄位相同，可以直接接起來；匯出不需要金鑰，記憶體用量必須有界線 |

### 3.6 模型訓練模組［已實作］

```
modules/training/               純領域邏輯（不碰資料庫）；scikit-learn 等套件在用到時才載入
  spec.py / spec_io.py          訓練設定：task、演算法、超參數的範圍與預設值、識別碼；由 JSON 還原並嚴格驗證
  samples.py                    資料集的樣本 → 特徵矩陣、目標、權重；只用有成交的樣本，沿用資料集的切分並再檢查一次時間順序
  algorithms.py                 設定 → 尚未訓練的模型（固定種子、單執行緒）；缺值的處理
  classifier.py                 分類模型：訓練集配適、驗證集校準、三段評估、結論與警告
  regressor.py                  Expected R 模型：四個目標各一個模型
  calibration.py                機率校準（sigmoid / isotonic）；只儲存參數
  metrics.py                    Log Loss、Brier、校準曲線、ECE、與基準的比較（區塊拔靴法的信賴區間）
  ranking.py                    排序分數、風險分數、信心；依分數取前 20% 的實際結果
  explain.py                    SHAP：整體、依 Setup 定義、虧損的交易、每筆預測
  gates.py                      啟用檢查
  artifact.py                   模型檔的序列化、檢查碼、套件版本
  tracking.py                   MLflow 的記錄（Protocol + MlflowTracker / NullTracker）
models/training.py              training_jobs、model_registry、model_artifacts、model_evaluations、prediction_records
repositories/training.py        寫入與查詢（模型版本的取號）
services/training_jobs.py       輕量：工作的建立、中斷的處理、資料集能不能用（API 與 worker 共用）
services/training_source.py     讀出資料集版本的樣本
services/training_run.py        一次訓練的執行流程（worker 內，同步）：loading → training → explaining → saving
services/training_store.py      把訓練結果登錄成模型
services/training_tracking.py   訓練成功之後把紀錄送到 MLflow
services/training_api.py        API 用的「建立工作 → 派送」、重新執行與查詢（非同步）
services/model_api.py           模型的查詢、啟用與停用（非同步）
workers/training_tasks.py       Celery 工作 `training.train`
```

概念、指標與限制見 [`ML_TRAINING.md`](../training/ML_TRAINING.md)。關鍵設計：

| 設計 | 原因 |
|---|---|
| 訓練只讀取**已建好的資料集版本**，切分沿用資料集的結果，使用前再檢查一次時間順序 | 切分的規則只有一份（Phase 4）；訓練不會自己發明另一種切法，也不會在有洩漏的切分上訓練 |
| 模型的輸入只取資料集版本記錄的特徵清單；清單裡出現標籤欄位的名稱就拒絕訓練 | 清單是建置時所有特徵紀錄的鍵的聯集，本身擋不住「答案被寫進特徵紀錄」；訓練端的名單是另一道獨立的檢查（只認名稱） |
| 基準是「同一套流程但沒有特徵」：訓練集的類別比例，有校準時再經過同樣的校準 | 校準器用驗證集配適，知道比較新的類別比例；只拿訓練集的比例當基準，類別比例一改變，雜訊模型也會贏 |
| 訓練集配適模型、驗證集配適校準器、測試集只評估 | 校準不會被訓練時的過度配適誤導；測試集的數字沒有被任何一步看過 |
| 每個指標都附基準，結論看「改善的信賴區間有沒有包含 0」 | 「比基準好一點」可能只是運氣；樣本依時間相關，所以用區塊拔靴法 |
| 評估報告的結論與警告是程式依數字產生的固定句式 | 不會把沒有證據的模型描述成有效 |
| 新模型一律未使用；啟用是管理員的動作，啟用時重新檢查，沒有略過的參數 | 規格：禁止未經測試就自動把新模型換成正式模型 |
| 每一種 task 最多一個使用中的模型，由資料庫的部分唯一索引保證；啟用與停用以 advisory lock 排隊 | 兩個管理員同時啟用時不會出現兩個使用中的模型 |
| 模型、模型檔、指標、預測與「工作成功」在同一個交易內寫入 | 訓練失敗不會留下只寫了一半的模型 |
| 進入每個階段時先 commit 階段名稱 | 進度查得到；那個時刻還沒有寫入任何結果，所以不會留下半成品 |
| 模型的正本在 PostgreSQL；MLflow 在交易 commit 之後才記錄，失敗只留下原因 | 追蹤伺服器連不上不會讓訓練失敗；訓練失敗不會在 MLflow 留下孤兒紀錄 |
| API 行程不載入訓練用的套件，只檢查套件有沒有安裝 | API 啟動快、記憶體小；載入失敗由 worker 以工作失敗呈現 |
| 所有模型固定種子、單執行緒 | 同樣的設定與資料訓練出位元組相同的模型檔，可以用檢查碼驗證 |
| 模型檔載入前核對檢查碼與套件版本；沒有上傳模型的 API | pickle 會執行程式碼；信任邊界見 ML_TRAINING.md 第 11 節 |
| 訓練工作與資料集建置共用 `job_runner.py` | 鎖、狀態、重試、時間上限、中斷的處理行為一致 |

### 3.7 回測、決策與風險模組［已實作］

```
modules/backtesting/            純領域邏輯（不碰資料庫）
  config.py / spec_io.py        回測設定（spec）與它的識別碼；由 JSON 還原並嚴格驗證
  types.py                      訊號、失效、成交、交易、權益（全部不可變）
  signals.py                    規則引擎的輸出 → 訊號與「之後才發生」的失效事件；沿用資料集的偵測
  simulator.py                  事件迴圈：依時間把 K 線、資金費率、失效、訊號送進決策與撮合
  broker.py                     撮合：進場、停損、停利、部分停利、保本、移動停損、手續費、滑價、資金費率
  metrics.py                    績效指標（報酬、風險、成本、信賴區間）
  report.py                     分組績效、權益曲線、AI 過濾與純規則的比較、結果的雜湊
modules/risk_management/        純領域邏輯
  contract.py                   合約規格：面值、價格與數量的最小單位（只支援正向合約）
  sizing.py                     部位大小：Fixed Fractional / Fixed Risk，含預估成本
  limits.py / state.py          風險限制的設定；帳戶的風險狀態（不可變）
  engine.py                     風險引擎：沒有狀態、不做預測，逐項檢查並回報原因
modules/decision/engine.py      決策引擎：規則 → 市場條件 → 風報比 → 停損 → 模型門檻 → 部位大小 → 風險限制
core/bootstrap.py               區塊拔靴法（訓練的評估與回測共用）
models/backtest.py              backtest_jobs、backtest_results、backtest_trades、backtest_equity_curves、backtest_metrics
repositories/backtests.py       寫入與查詢
services/backtest_jobs.py       輕量：工作的建立與錯誤（API 與 worker 共用）
services/backtest_source.py     讀取 K 線、資金費率、合約規格；檢查並記下用了哪些資料
services/backtest_model_rules.py  一個已登錄的模型能不能用在這次回測上
services/backtest_models.py     載入模型、替每個 Setup 算分數（worker 內）
services/backtest_run.py        一次回測的執行流程（worker 內，同步）：loading → detecting → simulating → saving
services/backtest_store.py      把結果存下來
services/backtest_api.py        API 用的「建立工作 → 派送」、重新執行與查詢（非同步）
workers/backtest_tasks.py       Celery 工作 `backtesting.run`
```

概念、撮合規則、指標與限制見 [`BACKTESTING.md`](../backtesting/BACKTESTING.md) 與
[`RISK_MANAGEMENT.md`](../backtesting/RISK_MANAGEMENT.md)。關鍵設計：

| 設計 | 原因 |
|---|---|
| Setup 的偵測直接呼叫資料集的那一段程式（`datasets.builder.detect_setups`） | 回測與資料集對「哪些 Setup 會成立、成立當下的特徵是什麼」的認定只有一份；模型在回測看到的輸入與訓練時相同 |
| 同一時刻的事件固定依「在這一刻收盤的 K 線 → 資金費率 → 持倉到期的出場 → 風險狀態（過期的單移除、帳戶層級的限制成立時取消掛單）→ 失效 → 新的 Setup」處理；新單只能在**之後**開盤的 K 線成交 | Setup 是用這一刻收盤的 K 線算出來的，所以不能回頭在同一根 K 線成交；先後順序固定，結果才可重現 |
| 帳戶層級的風險限制（最大回撤、單日虧損、連續虧損）成立時，風險引擎的 `account_block` 讓模擬器取消所有還沒成交的進場單；單日虧損當天碰過上限就不解除 | 限制的意思是不再承擔新的風險；已經掛出去的單成交了也是新的風險。判定與每一筆單的檢查是同一段程式 |
| 市價 / 觸價進場的實際成交價離停損比預計的遠時，張數依比例縮小（只會縮小） | 部位大小是依預計的進場價算的；成交價偏離時同樣的張數會超過風險預算 |
| 保本與移動停損在每一根撮合 K 線收盤時更新、下一根才生效，並記錄「那一根的價格也到過新停損價」的次數 | 一根 K 線之內看不出「先創高還是先回落」；這是可以照著執行的做法（收盤時才改停損），但比即時的移動停損樂觀，所以把受影響的次數列出來 |
| 資金費率的收付用實際結算的費率（沒有才用公布的）；模型的特徵用公布的費率 | 損益要用實際發生的數字；特徵要與訓練時相同 |
| 一根 K 線之內先後不確定的地方往不利的方向判定（同一根碰到停損與停利算停損；保本與移動停損例外，它們每根收盤才更新，見上面保本與移動停損那一列），並直接共用標籤的價位判斷 | K 線看不出一根之內的先後；回測與標籤對同一筆交易的認定一致（有測試逐筆比對） |
| 手續費與滑價有預設值、可以調整，但不能設成 0（設成 0 的回測會被拒絕）；主要的數字同時提供「扣除成本前」與「扣除成本後」 | 規格：所有回測都要含成本，績效要標明是否已扣除成本 |
| 模型只能否決：決策引擎先跑完規則、市場條件、風報比、停損的檢查，才看模型分數；之後還要過部位大小與風險限制 | 規格：AI 不可以僅因預測機率高就直接進場 |
| 風險引擎是獨立的模組：沒有狀態、不 import 模型或撮合；決策引擎呼叫它，它的拒絕不能被覆寫 | 規格：風險限制由獨立的 Risk Engine 強制執行。Paper Trading 沿用同一個引擎 |
| 模型只能用在與訓練時**完全相同**的 Setup 定義與規則設定上，否則拒絕回測 | 特徵是規則引擎算出來的；定義或設定不同，同一個特徵名稱代表的不是同一件事 |
| 「AI 有沒有改善策略」的結論只用**樣本外**的交易（Setup 成立在模型的測試段開始之後，或成立在模型的訓練資料開始之前；後者是往回測，報告會另外標明）；只要有一筆交易落在模型看過的期間，整段期間的比較就不下結論，並寫明有幾筆 | 模型在看過的資料上一定比較準。實際資料上出現過「+220%，但 179 筆裡有 135 筆是模型看過的」 |
| 比較的是基準策略的交易裡「模型留下的」與全部的平均 R 差距，附區塊拔靴法的信賴區間；樣本太少不下結論。「留下 / 濾掉」依**模型的分數有沒有達到門檻**判定，不看加上模型的那一次回測有沒有交易到 | 過濾之後的報表比較好看，可能只是交易變少或剛好避開一段虧損；要看的是模型有沒有挑對。加上模型之後帳戶走的路不同，模型核准的 Setup 也可能沒有交易到，那不是模型的選擇 |
| 回測的進出場方式與模型訓練時的標籤不同時（不是限價進場、持倉期限不同、用了分批 / 保本 / 移動停損）提醒，但不拒絕 | 模型學的是標籤的那一種進出場方式；換一種方式不是錯誤，但同一個門檻的意義不一樣 |
| 每個策略的結果有一個檢查碼（逐筆交易與權益曲線的雜湊）；設定有識別碼，所用的市場資料有版本雜湊 | 同一份設定加上同一批資料必須得到同一個檢查碼；可以驗證「可重現」 |
| 純規則的基準一定會跑，各個模型共用同一份訊號 | 每一次回測都有可以比較的對象；差別只有模型門檻 |
| 結果與「工作成功」在同一個交易內寫入 | 回測失敗不會留下只寫了一半的報告 |
| 進行中的回測有數量上限（預設 20），超過回 429 | 回測是最耗資源的工作；上限是軟性的（兩個同時送出的請求可能都通過） |
| 回測工作與資料集建置、訓練共用 `job_runner.py` | 鎖、狀態、重試、時間上限、中斷的處理行為一致 |

### 3.8 模擬交易模組［已實作］

```
modules/paper_trading/          純領域邏輯（不碰資料庫）
  strategy.py                   策略設定 = 回測設定去掉時間範圍；最多一個模型；設定的識別碼
  horizon.py                    資料完整到哪一刻（as_of）：每個時間框架的 K 線與資金費率都到齊的最後一刻
  ledger.py                     帳本：把一次重算的結果攤成資料表的列；歷史的雜湊；「上一次之後才變動的列」
  account.py                    帳戶快照：餘額、權益、損益、當日損益、保證金、曝險、風險狀態
modules/backtesting/simulator.py  `simulate_session`：與回測同一個事件迴圈，結束時不平倉（`is_final` 時才平倉）
models/trading.py               trading_strategies、strategy_versions、trading_accounts、trading_signals、
                                trading_orders、trading_positions、trading_transactions、trading_equity_points
repositories/trading.py         寫入與查詢
services/paper_sessions.py      輕量：帳戶的建立、狀態、開始之前的檢查（API 與 worker 共用）
services/paper_feed.py          把這個策略用到的 K 線與資金費率補到現在（只用公開的市場資料 API）
services/paper_tick.py          一次處理（worker 內，同步）：更新行情 → 算出 as_of → 重算 → 核對歷史 → 寫入 → 停止
services/paper_store.py         把帳本寫進資料庫（只寫有變動的列）
services/paper_api.py           API 用的開始、停止與查詢（非同步）
workers/paper_tasks.py          Celery 工作 `paper_trading.tick`（單一帳戶）、`paper_trading.tick_all`（排程）
```

概念、時間的規則、留下的紀錄與限制見 [`PAPER_TRADING.md`](../backtesting/PAPER_TRADING.md)。關鍵設計：

| 設計 | 原因 |
|---|---|
| **每次處理都從帳戶開始的那一刻重算到現在**，用的是回測的同一個事件迴圈（`simulate_session`），不在記憶體裡維持部位 | 規格：Paper Trading 的成交模型與回測使用一致的執行假設——不是另一份「盡量相同」的實作，而是同一個函式。附帶的好處：worker 重啟、漏掉幾輪、處理到一半被中斷都不需要復原程序；晚處理算出來的成交相同 |
| 只處理到「資料完整」的那一刻（`as_of`）：那一刻以前收盤的每一根 K 線（策略用到的每個時間框架）與每一次資金費率結算都已經在資料庫裡 | 之後再重算時，已經處理過的這一段不會因為晚到的資料而改變 |
| K 線有沒有收盤，用它的收盤時間對照現在的時間判斷，不相信資料來源的標示 | 資料來源把還在形成的 K 線標成已收盤時，系統不能把它當成確認的資料 |
| 已經記錄的歷史有雜湊（`history_checksum`）；重算的結果與它不一致時帳戶變成 `failed`，已經記錄的內容保持原樣 | 寧可停下來讓人知道，也不默默改寫已經告訴使用者的交易紀錄 |
| 模型的分數在 Setup 第一次出現時算一次、存在 `trading_signals.score`，之後的重算沿用 | 「當時的預測」不會因為重算而改變；也不受數值運算在不同批次大小下最後一位差異的影響 |
| 策略設定存成不可變的策略版本（`strategy_versions`），帶著當時規則 / Setup / 特徵 / 撮合引擎的版本；任何一個版本改變之後，舊的帳戶不再處理（`failed`） | 換了版本重算出來的歷史可能不同；每一筆交易當時用的設定與版本要查得到 |
| 每一個 Setup 與它的決策都逐筆保存（`trading_signals`），包含沒有進場的 | 規格：保留每一筆的進場條件、預測、風險參數。回測只保存各個原因的筆數，模擬交易逐筆保存 |
| 停止時先照常處理、核對歷史，再用同樣的輸入多算一次並在最後一刻平倉（`is_final`）。平倉與取消記在 `as_of` 那一刻，即使那一刻沒有 K 線收盤 | 停止之後的帳戶與「同一段範圍的回測」完全相同，可以互相驗證。停止是 `as_of` 那一刻的事：記在更早的時刻等於改寫已經記錄的歷史，也會被「只寫之後變動的列」漏掉 |
| 暫時的問題不馬上改變帳戶的狀態，那一次處理不留下任何內容。行情來源連不上不算失敗；處理失敗（模型載入失敗、非預期的錯誤）會累計，連續到上限（`PAPER_MAX_CONSECUTIVE_FAILURES`；正在停止或已到期的是 3 次）就變成 `failed` | 模擬交易要能長時間執行；一次失敗不應該讓帳戶停下來，也不應該留下寫了一半的紀錄。但一直失敗的帳戶不會自己結束（停止與到期都要先重算成功），留著只會佔住名額與 worker 的時間 |
| 資金費率先把頁收齊、確認接上資料庫裡最新的一筆才一次寫入；不合理的費率不存，它之後的也不存 | 資料來源由新到舊分頁：只寫要到的那幾頁，中間會留下不會再補的洞，帳戶會越過沒有紀錄的結算。存下來的資金費率不會被覆寫，寧可等也不存錯的 |
| 還持有部位時，績效的期末權益、淨損益與報酬率含未實現損益；交易統計只算已經出場的交易 | 只算餘額的話，浮虧中的帳戶在績效報告裡看起來沒有虧損，也與帳戶的權益對不起來 |
| 開始模擬交易的請求以一把 advisory lock 排隊（到交易結束為止）；開始時就預估到期限時一次重算要讀的 K 線數 | 名額與名稱都是「先查、再寫」，同時送出的請求會各自通過檢查。一定會超過上限的設定跑到一半才每次都失敗，不如開始時就拒絕 |
| 同一個帳戶同時只有一個執行者（advisory lock）；排程的那一輪依序處理每個帳戶，一個帳戶出問題不影響其他帳戶 | 排程與 API 派送的工作會撞在一起；多開排程不會造成重複成交 |
| `trading_accounts.mode` 在資料庫層只能是 `paper`；整個系統沒有下單的程式碼 | 規格：預設禁止實盤下單，實盤功能必須獨立隔離 |
| 帳戶有期限（預設 30 天、最多 90 天）、同時進行的數量有上限（預設 3 個） | 每次處理都從頭重算，成本隨帳戶進行的時間增加 |

### 3.9 四個責任的分離

```
Rule Engine   辨識市場結構、產生 Setup            → 確定性、可重現
ML Model      根據歷史資料評估 Setup              → 只提供機率與預期值，不能自行進場
Risk Engine   部位大小與風險限制                  → 擁有否決權，不受 ML 影響
Execution     下單與成交模擬                      → 回測與 Paper Trading 共用同一套假設
```

Decision Engine 把前三者接起來：它只會讓一筆單**更難**成立，不會讓它更容易成立。
回測與 Paper Trading 共用的不只是假設，而是同一段撮合程式（`modules/backtesting/simulator.py` 與 `broker.py`）：有測試確認停止之後的模擬帳戶與同一段範圍的回測，交易與權益完全相同。

LLM（V2）是決策引擎裡另一道**只能否決**的關卡，見 3.10；它不能取代以上任何一個確定性模組。

### 3.10 LLM 審查［回測已實作；模擬交易尚未支援］

```
回測設定 ─→ 規則引擎 ─→ 每個成立的 Setup ─→ 唯讀工具 + Agent ─→ 驗證報告 ─→ 決定性關卡 ─→ review set（資料庫）
                                                                                          │ 重播，不呼叫 LLM
回測（同一份設定 + llm_reviews）─→ 規則 → 市場條件 → … → llm_review → 部位大小 → 風險引擎 ←─┘
```

| 模組 | 負責 | 不可以做的事 |
|---|---|---|
| `llm`、`adapters/llm` | 與供應商無關的介面；Anthropic adapter；離線 provider（寫死的規則，只供測試與展示） | 讓領域程式知道是哪一家；把離線 provider 當成 LLM 的證據 |
| `knowledge` | 清理、切分、檢索；來源要人工核准 | 檢索到分析時刻之後才有的內容 |
| `memory` | 過去的決策案例與核准過的反思；依 `as_of` 檢索，同一個 Setup 只算一次 | 給出分析時刻還沒有結果的案例；讓結果的好壞影響排序 |
| `tool_gateway` | 12 個唯讀工具（反思另有自己的 4 個）：參數驗證、角色權限、次數與時間上限、逐次紀錄 | 寫入、下單、執行 SQL、讀取快照時刻之後的資料 |
| `llm_evaluation` | 固定的行為題庫與評分、幾份審查的成對比較；全部由程式評分 | 用 LLM 當評審；依成績啟用或停用任何東西 |
| `agents` | 8 個審查角色（或 1 個，作為對照）、事後檢討的 Reflection、結構化報告、引用驗證、決定性關卡 | 讓沒有通過驗證的報告核准交易；改價位、部位或風險限制 |
| `decision.modes` | `RULE_BASED` / `ML_ASSISTED` / `LLM_HYBRID` | |

- 交易記憶有兩條時間界線：案例看 `available_at`（市場時間）；反思是事後寫的，看**人工核准的時刻**，所以歷史回測的審查看不到。
  另外只載入審查建立之前就存在的內容，重試時看到的記憶與第一次相同。
- 反思只產生文字草稿，核准之後可以被檢索；沒有任何路徑會改變規則、模型或策略。
- 失敗、逾時、資料不足、預算用完都記成 `abstain`，等同沒有通過。
- 一份審查固定 prompt、知識庫、工具、市場資料與模型的版本；任何一項變了就不能接著做。
- 樣本外從宣告的模型知識截止日（`LLM_KNOWLEDGE_CUTOFF`）起算；沒有宣告或使用離線 provider 時，結論一律是「資料不足」。
- 決策的理由見 [`adr/`](../adr/)，威脅模型見 [`THREAT_MODEL.md`](../THREAT_MODEL.md)。

---

## 4. 防止 Look-ahead 的核心設計［已實作］

這是整個系統最重要的設計決策。

### 4.1 時間語意［已實作］

- 一根 `open_time = t`、時間框架為 `tf` 的 K 線，在 `close_time = t + tf` 才算「可知」。
- 每個偵測結果都有兩個時間：
  - `candle_time`（程式內的欄位名稱是 `time`）：型態所在的**來源 K 線**的開盤時間（例如 Swing High 那根 K 線）。
  - `confirmed_at`：這個結果**實際可以被知道**的時間（例如 Swing High 右側第 N 根 K 線的收盤時間）。
- 任何特徵、Setup、交易決策在時間 `T` 只能使用 `confirmed_at <= T` 的結果。
- 引擎只輸出已確認的結果。尚未確認的候選（例如右側還沒走完的 Swing）只能另外查詢供顯示，不會寫入資料庫。

### 4.2 遞增式引擎［已實作］

規則引擎不是對整段歷史做向量化運算，而是狀態機：

```
SmcEngine.on_bar(closed_bar) -> 這根 K 線產生的事件
```

- 引擎永遠只收到已收盤的 K 線，**結構上**無法取得未來資料。
- 每根 K 線處理完後自我檢查：這根產生的每一筆結果，`confirmed_at` 必須落在
  「前一根的收盤時間（不含）到這一根的收盤時間（含）」之間，否則丟出 `LookAheadError`。
- 使用引擎的是分析流程（`services/analysis_run.py`）與資料集建置（`modules/datasets/builder.py`）；
  回測與 Paper Trading 經由資料集的偵測（`detect_setups`）使用同一份引擎程式碼，所以結果可以互相驗證。
- 資料洩漏測試（`backend/tests/leakage/`）以通用形式撰寫：
  - **確認時間**：每筆結果都在產生它的那根 K 線內確認，而且結果裡沒有任何時間欄位晚於確認時間。
    以五個時間框架的合成 K 線（含有缺漏的序列）、三組不同的規則設定、以及 repo 內附的真實 OKX K 線（15m / 1H / 4H / 1D，預設設定）檢查。
  - **prefix invariance**：以 `bars[:n]` 執行得到的結果與狀態，必須等於以全部 K 線執行到第 `n` 根時的結果與狀態（合成 K 線，三個切點）。
  - **改變未來不影響過去**：修改第 `n` 根之後的 K 線，前 `n` 根的結果不變（合成 K 線，三個切點）。
  - **歷史狀態可重建**：由時間欄位重建的狀態，等於當時引擎實際的狀態（三組不同的規則設定）。
  - 經過資料庫與 API 之後再驗證一次（`tests/integration/test_analysis_api.py`）：API 的 `as_of` 查詢結果，等於只給到那個時刻為止的 K 線直接執行引擎的結果。

### 4.3 多時間框架對齊［已實作］

把所有時間框架的 K 線依 `close_time` 排序成單一事件流（`merge_bars`）；同一時刻收盤時，較大的時間框架先處理。在時間 `T`：

1. 先把所有 `close_time == T` 的 K 線（不論時間框架）送進各自的引擎。
2. 再以當下的各引擎狀態評估 Setup（`SetupEngine`）。

因此 15m 在 10:15 做判斷時，1H 引擎只處理到 10:00 收盤的那根，不可能看到 11:00 才收盤的 1H K 線。
`MultiTimeframeEngine` 另外維護一個共用的時鐘，收盤時間早於時鐘的 K 線一律拒絕。

目前 API 的 `GET /analysis/snapshot` **不是**用這個方式組成的：它把各時間框架「最新一次完成的分析」的摘要放在一起，
每個時間框架各有自己的 `as_of`，只用來檢視目前的狀態。需要某個過去時刻的多時間框架脈絡時，
必須使用 `MultiTimeframeEngine` 逐根執行——Setup 偵測與資料集建置就是這樣做的。

### 4.4 標籤與特徵的隔離［已實作］

標籤（Triple Barrier）必然需要未來 K 線，所以它是獨立模組，也是整個平台唯一可以使用「Setup 成立之後」資料的地方：

- 特徵在 Setup 成立（`detected_at`）的那一刻擷取。擷取函式只讀規則引擎當下的狀態、逐根累積的已確認事件、
  引擎保留的最近幾根已收盤 K 線；事後才要求擷取會被拒絕。
- 標籤在整段逐根處理結束之後才計算，另外儲存（`labels`），兩者不共用任何中間狀態。
- 每筆標籤記錄 `label_end_time`（結果變成已知的時刻）。切分用它剔除標籤區間伸進下一段的樣本。
- `detected_setups` 裡只有 `invalidated_at` / `invalidation_reason` 是成立之後才發生的事；
  API 與前端都把它和標籤標示為「事後」資訊。

資料洩漏測試（`backend/tests/leakage/`）：

- **Setup 與特徵**：把某個時刻之後的 K 線截掉、或換成完全不同的價格，那個時刻以前成立的 Setup 與特徵一個值都不變。
- **標籤**：改動 `detected_at` 之前、或 `label_end_time` 之後的 K 線，標籤不變；需要的 K 線還不存在時結果是 `incomplete`，不是猜的。
- **標籤的設定不影響特徵**：換一組標籤參數，Setup 與特徵完全相同。
- **切分**：較早一段的標籤區間加上 embargo 不晚於下一段的起點；各段在時間上不交錯。
- **可重現**：同樣的輸入得到同樣的內容雜湊（包含在另一個行程、不同的雜湊種子下）。

---

## 5. 核心資料模型

### 5.1 已實作（Phase 1–7）

```mermaid
erDiagram
    exchanges ||--o{ trading_symbols : "has"
    trading_symbols ||--o{ market_candles : "has"
    trading_symbols ||--o{ funding_rates : "has"
    trading_symbols ||--o{ open_interest : "has"
    trading_symbols ||--o{ order_book_snapshots : "has"
    trading_symbols ||--o{ data_sync_jobs : "has"
    data_sync_jobs ||--o{ data_quality_reports : "produces"
    trading_symbols ||--o{ analysis_runs : "has"
    analysis_runs ||--o{ swing_points : "produces"
    analysis_runs ||--o{ market_structures : "produces"
    analysis_runs ||--o{ displacements : "produces"
    analysis_runs ||--o{ fair_value_gaps : "produces"
    analysis_runs ||--o{ order_blocks : "produces"
    analysis_runs ||--o{ liquidity_zones : "produces"
    analysis_runs ||--o{ liquidity_events : "produces"
    analysis_runs ||--o{ premium_discount_zones : "produces"
    analysis_runs ||--o{ trading_sessions : "produces"
    analysis_runs ||--o{ opening_prices : "produces"
    feature_datasets ||--o{ dataset_versions : "has"
    dataset_versions ||--o{ detected_setups : "contains"
    trading_symbols ||--o{ detected_setups : "has"
    detected_setups ||--o| feature_records : "valid 才有"
    detected_setups ||--o| labels : "valid 才有"
    dataset_versions ||--o{ training_jobs : "用來訓練"
    training_jobs ||--o| model_registry : "成功才有"
    dataset_versions ||--o{ model_registry : "訓練資料"
    model_registry ||--|| model_artifacts : "模型檔"
    model_registry ||--o{ model_evaluations : "各段的指標"
    model_registry ||--o{ prediction_records : "produces"
    detected_setups ||--o{ prediction_records : "有成交的才有"
    backtest_jobs ||--o{ backtest_results : "每個策略一筆"
    model_registry ||--o{ backtest_results : "AI 過濾用的模型"
    backtest_results ||--o{ backtest_trades : "逐筆交易"
    backtest_results ||--o{ backtest_equity_curves : "權益曲線"
    backtest_results ||--o{ backtest_metrics : "分組績效"
    trading_strategies ||--o{ strategy_versions : "每一個版本"
    model_registry ||--o{ strategy_versions : "策略用的模型"
    strategy_versions ||--o{ trading_accounts : "模擬帳戶"
    trading_accounts ||--o{ trading_signals : "每個 Setup 與決策"
    trading_accounts ||--o{ trading_orders : "模擬進場單"
    trading_accounts ||--o{ trading_positions : "部位"
    trading_accounts ||--o{ trading_transactions : "餘額的每一筆變動"
    trading_accounts ||--o{ trading_equity_points : "權益"
    strategy_versions {
        uuid id PK
        int version
        jsonb spec "完整的策略設定"
        string fingerprint "設定的識別碼"
        string engine_version "撮合引擎的版本"
        uuid model_id FK
        float threshold
    }
    trading_accounts {
        uuid id PK
        string mode "只能是 paper"
        string status "running / stopping / stopped / failed"
        timestamptz started_at
        timestamptz as_of "已經處理到的時刻"
        float balance
        float equity
        string history_checksum "到 as_of 為止所有紀錄的雜湊"
    }
    trading_signals {
        bigint id PK
        string setup_id
        string action "buy / sell / wait / reject"
        string reason
        float score "模型當時的分數"
        jsonb checks
        jsonb setup "進場條件"
    }
    backtest_jobs {
        uuid id PK
        string status
        string stage "loading / detecting / simulating / saving"
        jsonb spec "完整的回測設定"
        string spec_fingerprint "設定的識別碼"
        jsonb source_data "用了哪些市場資料"
        string source_data_version "市場資料的版本雜湊"
    }
    backtest_results {
        uuid id PK
        uuid job_id FK
        string variant "rule 或 ai:模型"
        bool is_baseline
        uuid model_id FK "純規則為 NULL"
        float threshold
        int trade_count
        float net_profit "扣除成本後"
        string verdict "只看樣本外；純規則為 NULL"
        int in_sample_trades "落在模型看過的期間的交易數"
        jsonb metrics
        jsonb comparison "與純規則的比較"
        string checksum "逐筆交易與權益曲線的雜湊"
    }
    backtest_trades {
        bigint id PK
        uuid result_id FK
        string setup_id "與資料集的 Setup 是同一個識別碼"
        float net_pnl
        float r_net
        string exit_reason
        jsonb fills "每一筆成交"
        jsonb setup "成立當下的條件與依據"
        jsonb scores "模型的分數（純規則為空）"
    }
    model_registry {
        uuid id PK
        uuid training_job_id FK
        uuid dataset_version_id FK
        string name
        int version
        string task "classification / regression"
        string algorithm
        jsonb spec "完整的訓練設定"
        string dataset_checksum
        string artifact_checksum
        jsonb report "基準、校準、結論、警告"
        jsonb gates "登錄當下的啟用檢查"
        bool beats_baseline
        bool is_active "每種 task 最多一個"
    }
    prediction_records {
        bigint id PK
        uuid model_id FK
        bigint setup_ref FK
        string split "train / validation / test"
        float setup_score
        float probability_tp "校準後"
        float expected_r
        jsonb contributions
    }
    dataset_versions {
        uuid id PK
        uuid dataset_id FK
        int version
        string status
        jsonb recipe "完整的建置配方（含各模組版本）"
        string recipe_fingerprint
        string source_data_version "輸入資料的 SHA-256"
        string content_checksum "樣本內容的 SHA-256"
        jsonb statistics
        jsonb quality
    }
    detected_setups {
        bigint id PK
        uuid dataset_version_id FK
        string setup_id "由定義、商品與型態決定"
        string definition
        string status "valid / rejected / excluded"
        timestamptz detected_at "成立的時刻"
        numeric entry_price
        numeric stop_loss
        numeric take_profit
        numeric reference_price "成立當下的價格"
        jsonb conditions
        jsonb evidence "由哪些結構事件組成"
    }
    feature_records {
        bigint id PK
        bigint setup_ref FK
        timestamptz timestamp "= detected_at"
        string feature_version
        string source_data_version
        jsonb values
    }
    labels {
        bigint id PK
        bigint setup_ref FK
        string outcome
        float realized_r_net
        timestamptz label_end_time "結果變成已知的時刻"
        string resolution "判定依據"
        string split "train / validation / test / purged"
        float sample_weight
    }
    analysis_runs {
        uuid id PK
        int symbol_id FK
        string timeframe
        string status
        string rule_version
        string config_fingerprint "規則版本 + 全部參數的雜湊"
        jsonb config "完整的規則設定"
        timestamptz analysed_until "結果截至這個時刻"
        string input_checksum "所用 K 線的 SHA-256"
        jsonb summary
    }
    market_candles {
        int symbol_id PK
        string timeframe PK
        timestamptz open_time PK
        timestamptz close_time "從這一刻起才算已知"
        numeric open
        numeric high
        numeric low
        numeric close
        numeric volume "base asset 數量"
        bool is_closed "已收盤後不可覆寫"
        string source
    }
    data_sync_jobs {
        uuid id PK
        string data_type
        string timeframe
        string mode "backfill / incremental / snapshot / import"
        string status
        timestamptz progress_cursor
        int rows_inserted
        int rows_rejected
    }
    data_quality_reports {
        bigint id PK
        uuid sync_job_id FK
        string status "pass / warn / fail"
        int missing_count
        int invalid_count
        jsonb gaps
        jsonb issues
    }
    exchanges {
        int id PK
        string code UK
        string name
        bool is_active
        jsonb capabilities
    }
    trading_symbols {
        int id PK
        int exchange_id FK
        string symbol
        string market_type
        numeric contract_value "由交易所同步，未同步前為 NULL"
        numeric tick_size
        numeric lot_size
        numeric min_order_size
        timestamptz spec_synced_at
        jsonb raw_spec
    }
    system_events {
        bigint id PK
        timestamptz occurred_at
        string level
        string source
        string event_type
        text message
        jsonb payload
    }
    audit_logs {
        bigint id PK
        timestamptz occurred_at
        string actor
        string action
        string target_type
        string target_id
        jsonb detail
    }
```

完整欄位、索引與約束見 [DATABASE_DESIGN.md](DATABASE_DESIGN.md)。

### 5.2 各階段的資料表與後續階段的分組［Phase 8 的部分為設計，尚未實作］

每個階段會新增一支 migration；資料表在該階段實作時才建立，避免出現沒有程式碼使用的空表。
Market Data 的六張表（`market_candles`、`funding_rates`、`open_interest`、`order_book_snapshots`、`data_sync_jobs`、`data_quality_reports`）已在 Phase 2 建立。
SMC / ICT 的十一張表已在 Phase 3 建立：`analysis_runs`，以及 `swing_points`、`market_structures`、`displacements`、`fair_value_gaps`、`order_blocks`、`liquidity_zones`、`liquidity_events`、`premium_discount_zones`、`trading_sessions`、`opening_prices`。
比原本的規劃多了三張：`analysis_runs`（每筆結果所屬的分析）、`displacements`、`opening_prices`。
Setup 與資料集的五張表已在 Phase 4 建立：`feature_datasets`、`dataset_versions`、`detected_setups`、`feature_records`、`labels`。
模型訓練的五張表已在 Phase 5 建立：`training_jobs`、`model_registry`、`model_artifacts`、`model_evaluations`、`prediction_records`。比原本的規劃多了一張 `model_artifacts`（模型檔另外放，查詢清單時不會讀出來）。

回測的五張表已在 Phase 6 建立：`backtest_jobs`、`backtest_results`、`backtest_trades`、`backtest_equity_curves`、`backtest_metrics`。
回測的策略就是「Setup 定義 + 規則設定 + 執行假設」，完整存在 `backtest_jobs.spec`，所以 Phase 6 沒有建立 `trading_strategies` / `strategy_versions`。

模擬交易的八張表已在 Phase 7 建立：`trading_strategies`、`strategy_versions`、`trading_accounts`、`trading_signals`、`trading_orders`、`trading_positions`、`trading_transactions`，以及比原本的規劃多的一張 `trading_equity_points`（每個時刻的餘額與權益）。

V2 的六張表已由 migration 0008 建立：`knowledge_sources`、`knowledge_chunks`、`llm_review_sets`、`agent_runs`、`agent_steps`、`tool_calls`；交易記憶的兩張表由 0009 建立：`memory_episodes`、`memory_reflections`；LLM 評估的 `llm_evaluations` 由 0010 建立；0011 讓審查可以跟著一個模擬帳戶（旁觀）；監控的 `monitoring_checks`、`monitoring_alerts` 由 0012 建立；策略研究的 `research_experiments`、`research_holdout_runs` 由 0013 建立，LLM 研究草案的 `research_proposals` 由 0016 建立，模型的比較與替換 `model_challenges`、`model_activations` 由 0017 建立。

| 分組 | 資料表 | 階段 |
|---|---|---|
| Monitoring | 模型漂移沒有建立資料表，每週的結果是 `ml/experiments/model_drift/` 的檔案（`system_events`、`audit_logs`、`data_quality_reports` 已在前面階段建立） | 8 |

設計準則：

- SMC / ICT 結構的核心欄位（價格、時間、方向、狀態）一律正規化成欄位；只有「可變動的參數與附加資訊」才放 JSONB。
- 所有時間以 UTC `timestamptz` 儲存。
- 每一筆偵測結果都屬於某一次分析（`analysis_runs`）；分析記錄了 `rule_version`、參數雜湊與完整設定，所以不同定義的結果可以並存。［已實作］
- 每一個 Setup、特徵與標籤都屬於某一個資料集版本（`dataset_versions`）；版本記錄了完整的配方、各模組的版本與輸入資料的雜湊。［已實作］
- 每一個模型都屬於某一個訓練工作與資料集版本；模型記錄了完整的訓練設定、特徵清單、資料集的內容檢查碼、套件版本與模型檔的檢查碼。每一筆預測都連到模型與那一筆 Setup。［已實作］
- 每一筆回測交易都屬於某一個策略的結果與某一次回測；回測記錄了完整的設定、各模組的版本與所用市場資料的雜湊，交易記錄了它來自哪一個 Setup（成立當下的條件與依據）、模型的分數與每一筆成交。［已實作］
- 每一個模擬交易的訊號、進場單、部位與交易明細都屬於某一個模擬帳戶；帳戶連到不可變的策略版本（完整的設定、各模組的版本、模型與門檻）。訊號記錄了 Setup 成立當下的條件、特徵、模型分數與每一項檢查的結果。［已實作］

### 5.3 可追溯鏈［已實作］

```
market_candles
  → analysis_runs（輸入檢查碼、規則版本、完整設定）
      → swing_points / market_structures / fair_value_gaps / …
  → dataset_versions（配方、各模組版本、輸入資料的雜湊、內容的雜湊）
      → detected_setups（條件明細、evidence）
      → feature_records / labels
  → model_registry（訓練設定、特徵清單、資料集的檢查碼、套件版本、模型檔的檢查碼）
      → model_evaluations（各段的指標與基準）
      → prediction_records（連到 detected_setups）
  → backtest_jobs（完整設定、設定的識別碼、各模組版本、市場資料的雜湊）
      → backtest_results（每個策略：模型與門檻、績效、與基準的比較、結果的檢查碼）
          → backtest_trades（Setup 的識別碼、條件與依據、模型分數、每一筆成交、出場原因）
  → strategy_versions（完整的策略設定、設定的識別碼、各模組版本、模型與門檻）
      → trading_accounts（模擬帳戶：處理到哪一刻、歷史的雜湊）
          → trading_signals（Setup 的識別碼、條件與依據、特徵、模型分數、每一項檢查與風險限制的結果、決策）
              → trading_orders（模擬進場單與它的結局）
              → trading_positions（部位、每一次成交、損益拆分、出場原因）
              → trading_transactions（餘額的每一筆變動）
```

每一段都以外鍵或版本欄位連到前一段，任何一筆交易訊號都能一路回溯到原始 K 線。

`analysis_runs` 與 `dataset_versions` 是兩條**各自從 K 線出發**的路徑：資料集建置時直接以同一份規則引擎重新逐根執行，
不讀取 `analysis_runs` 的結果（分析是單一時間框架的快照，Setup 需要多個時間框架在同一個時鐘下的狀態）。
Setup 的 `evidence` 記錄它是由哪些結構事件組成的（事件的時間與價位），可以在同樣範圍的分析結果裡找到對應的那一筆，
但兩者之間沒有外鍵。

模型這一段：`model_registry` 以外鍵連到訓練工作與資料集版本，並複製一份當時的內容檢查碼（`dataset_checksum`）；
`prediction_records` 以外鍵連到模型與 Setup（`setup_ref`），再由 Setup 連到當時的特徵與標籤。
`prediction_records` 是訓練當下對資料集裡的 Setup 做的預測；模擬交易對新的 Setup 做的預測存在 `trading_signals.score`（連同當時的特徵）。

回測這一段：`backtest_jobs` 與 `dataset_versions` 一樣是**從 K 線出發**的路徑——回測以同一份規則引擎重新偵測 Setup，不讀取資料集裡的 `detected_setups`。兩邊的 Setup 用同一個識別碼（定義、定義版本、商品、時間框架、方向與型態的錨點的雜湊），所以 `backtest_trades.setup_id` 可以在同樣定義與範圍的資料集版本裡找到對應的那一筆，但兩者之間沒有外鍵。
`backtest_results.model_id` 以外鍵連到模型；模型算的分數存在該筆交易的 `scores` 欄位。
**沒有成交的 Setup 與它被拒絕的原因不逐筆保存**，只保存各個原因的筆數（`metrics.decisions`）。

模擬交易這一段：也是**從 K 線出發**的路徑——每次處理都以同一份規則引擎重新偵測 Setup。`trading_accounts` 以外鍵連到 `strategy_versions`，`strategy_versions.model_id` 以外鍵連到模型；訊號、進場單、部位、交易明細以 `(account_id, setup_id)` 互相對應（沒有彼此的外鍵），`setup_id` 與資料集、回測用的是同一個識別碼。與回測不同的是**沒有成交的 Setup 與它被拒絕的原因逐筆保存**（`trading_signals`）。
市場資料的版本雜湊只記錄最近一次重算的（`trading_accounts.source_data`）；「歷史沒有變」由 `history_checksum` 驗證。

分析這一段：偵測結果以外鍵連到分析（`run_id`）；分析記錄標的、時間框架、範圍與所用 K 線的檢查碼。
結果與個別 K 線之間沒有外鍵，而是以「標的 × 時間框架 × `candle_time`」對應到 `market_candles` 的主鍵——已收盤的 K 線不可覆寫，所以這個對應是穩定的。

---

## 6. 安全性［已實作的部分］

| 項目 | 作法 |
|---|---|
| 機密管理 | 全部來自環境變數 / `.env`（已被 `.gitignore` 排除）；程式碼與映像檔內沒有任何機密。密碼與含密碼的連線字串在設定物件中一律是 `SecretStr`，不會出現在 `repr`、`model_dump`、日誌或測試失敗輸出 |
| 必要機密檢查 | Compose 以 `${VAR:?}` 強制要求；後端啟動時再驗證一次 |
| 寫入類 API | 需要 `X-API-Key`；伺服器未設定金鑰時一律拒絕（fail closed）；比對使用固定時間比較 |
| 前端 | 瀏覽器只連 Next.js；金鑰由 server-side proxy 附加（僅限非 GET / HEAD），不使用 `NEXT_PUBLIC_`；proxy 的請求 / 回應標頭採允許清單、拒絕跨站寫入、不跟隨重新導向、限制路徑在 `/api/v1/` 之內 |
| Host 標頭 | 後端只接受 `ALLOWED_HOSTS` 列出的主機名稱（預設 `localhost`、`127.0.0.1`、`backend`），其餘回 400 `INVALID_HOST`（`core/host_guard.py`，最外層的 middleware）。擋的是 DNS rebinding：惡意網頁把自己的網域指到 `127.0.0.1` 之後，瀏覽器送來的 Host 會是那個網域。前端的 API proxy 有同樣的檢查（`FRONTEND_ALLOWED_HOSTS`，預設 `localhost`、`127.0.0.1`；`services/proxy/hostGuard.ts`），讀取與寫入都擋：proxy 會替寫入請求附上管理金鑰，而被改解析的網域在瀏覽器眼中是同源，同源檢查擋不住 |
| 網路暴露 | 所有對外連接埠只綁定 `127.0.0.1` |
| 交易所 | 只使用公開市場資料 API，不需要、也不儲存任何交易所金鑰 |
| 實盤下單 | 未實作：沒有任何下單、讀取帳戶或使用交易所私密憑證的程式碼；設定為啟用時 API、worker、排程都拒絕啟動（Compose 固定傳 `false`）。模擬交易的帳戶在資料庫層只能是 `paper`（CHECK 限制） |
| 稽核 | 建立同步工作（`market.sync.request`）、檔案匯入（`market.import_candles`，含檔案 SHA-256）、建立與重新執行分析（`analysis.run.request` / `analysis.run.retry`）、建立與重新建置資料集（`dataset.build.request` / `dataset.build.retry`）、建立與重新執行訓練（`training.job.request` / `training.job.retry`）、啟用與停用模型（`model.activate` / `model.deactivate`；被拒絕的啟用記為 `model.activate.refused`，含沒通過的檢查）、建立與重新執行回測（`backtest.job.request` / `backtest.job.retry`）、開始與停止模擬交易（`paper.session.start` / `paper.session.stop`）都會寫入 `audit_logs`，與業務操作在同一個交易內。限制：操作者一律記為 `admin`（只有一把金鑰）；`request_ip` 是直接連進後端的那一端，經過前端 proxy 的請求記到的是 proxy 的位址；被拒絕的請求（驗證失敗、超過上限）不留稽核紀錄 |
| 模型的啟用 | 只有管理員可以啟用；啟用時重新執行所有檢查，沒有略過的參數；訓練不會改變使用中的模型 |
| 模型檔 | joblib（pickle）載入時會執行程式碼：模型檔只由訓練 worker 產生、只存在資料庫，沒有上傳模型的 API；載入前核對 SHA-256 與套件版本。檢查碼防的是損壞與拿錯檔案，不是能改寫資料庫的人 |
| MLflow | 沒有登入機制，只綁定 `127.0.0.1`，並限制可接受的 Host 標頭。它只是副本，系統不會從它載入模型。追蹤網址在設定物件中是 `SecretStr`；錯誤訊息裡網址的帳號密碼會先遮掉才寫進日誌，存進資料庫的只有錯誤的類型 |
| Rate limit | 行程內滑動視窗（依來源 IP）；多行程部署時需改為 Redis 後端 |
| 耗資源的工作 | 回測：K 線總數（`BACKTEST_MAX_BARS`）、執行時間（`BACKTEST_TIME_LIMIT_SECONDS`）與同時進行的數量（`BACKTEST_MAX_ACTIVE_JOBS`，超過回 429）都有上限。模擬交易：同時進行的數量（`PAPER_MAX_RUNNING_SESSIONS`，超過回 429）、每個帳戶的期限（`PAPER_MAX_SESSION_DAYS`）、一次重算的 K 線數（與回測共用）、一輪處理的時間（`PAPER_TICK_TIME_LIMIT_SECONDS`）、連續失敗的次數（`PAPER_MAX_CONSECUTIVE_FAILURES`）都有上限。回測的數量上限是軟性的：兩個同時送出的請求可能都通過；模擬交易的開始請求會排隊檢查 |
| 請求大小 | 請求內容最多 1,000,000 bytes：有 `Content-Length` 時不讀內容就回 413，串流的內容讀到上限就停（`core/body_limit.py`）。這一層在驗證金鑰之前，沒有金鑰的請求也不能用很大的內容占用記憶體 |
| 輸入的界線 | 來自外部的設定（規則設定、Setup 定義、資料集配方）先檢查形狀再驗證內容：巢狀最多 16 層、字串最多 256 個字元、不可含 NUL 或不成對的代理字元。時間參數一律要帶時區，而且介於 2000 年與 2100 年之間。不合的輸入回 422，不會到資料庫才出錯 |
| worker 的資料庫連線 | Celery 的子行程啟動時丟掉從父行程繼承的連線池（`worker_process_init`），各自建立自己的連線 |
| 容器 | 以非 root 使用者執行 |

已知限制：Redis 未設定密碼、MLflow 沒有登入機制（兩者都僅在 Compose 內部網路與 `127.0.0.1` 可連）；前端沒有使用者登入，連得到前端連接埠就等同擁有管理權限。這些都表示本系統目前不適合直接暴露到公開網路。

---

## 7. 可觀測性［已實作的部分］

- `GET /health`：liveness，不檢查外部依賴。
- `GET /api/v1/health`：readiness，實際檢查資料庫、migration 版本、Redis、Celery worker；資料庫異常回 503。
- `GET /metrics`：Prometheus 格式（HTTP 請求數與延遲，以路由樣板為 label）。
- 日誌：development 為易讀格式，production 為單行 JSON。
- 資料同步：每個工作的狀態、進度游標、筆數與錯誤訊息都在 `data_sync_jobs`，可由 `/api/v1/market/sync-jobs` 查詢；資料品質由 `/api/v1/market/quality-reports` 查詢。
- 資料集建置：每個版本的狀態、嘗試次數、錯誤訊息、品質檢查結果都在 `dataset_versions`，可由 `/api/v1/datasets` 查詢。
- 模型訓練：每個工作的狀態、目前的階段、嘗試次數與錯誤訊息都在 `training_jobs`，可由 `/api/v1/training/jobs` 查詢；MLflow 記錄失敗的原因在 `model_registry.tracking_error`。
- 回測：每個工作的狀態、目前的階段、嘗試次數、錯誤訊息與警告都在 `backtest_jobs`，可由 `/api/v1/backtests` 查詢。
- 模擬交易：每個帳戶的狀態、處理到哪一刻（`as_of`）、在等哪一筆資料（`waiting_for`）、處理的次數、最近一次處理的時間、
  連續失敗的次數與錯誤訊息都在 `trading_accounts`，可由 `/api/v1/paper-trading/sessions` 查詢；每一輪排程的結果
  （各帳戶的結果與花費的時間）在 worker 的日誌裡。
- 監控與警示（V2 階段 16）：排程請 worker 檢查進行中的模擬交易、它們用到的行情、策略表現與旁觀，有問題時建立警示，可選擇送到 Slack 或 Discord。
- 型態準度（V2 階段 16）：每週比較型態最近兩年與當初的命中率，明顯變差時建立警示。只提醒，不改變規則或策略。
- **尚未實作**：沒有帳戶在用的行情的告警、Grafana 儀表板（Phase 8）。
