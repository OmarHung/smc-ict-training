# Architecture

> 本文件同時包含「已實作的架構」與「後續階段的設計」。
> 每一節標題都會標示狀態：**［已實作］** 或 **［設計，尚未實作］**。設計內容在實作時可能調整，調整後會回頭更新本文件。

最後更新：2026-12-26（Phase 3）

---

## 1. 系統定位

SMC / ICT AI Trading **Research & Training** Platform：一套用來研究、驗證與持續改善 SMC / ICT 交易規則的平台。

它要回答的問題是「這個 Setup 在歷史上的統計表現如何、模型如何評估它、依據是什麼」，而不是產生一個黑箱訊號。

**不在範圍內**：實盤下單。系統目前沒有任何實盤下單程式碼，`LIVE_TRADING_ENABLED=true` 會讓後端拒絕啟動。

### 不可妥協的原則

| 原則 | 在架構上如何落實 |
|---|---|
| 不使用未來資料 | 規則引擎是逐根 K 線更新的狀態機，只接收**已收盤**的 K 線（第 4 節） |
| 判斷可追溯 | 每個偵測結果都記錄來源 K 線、確認時間、參數與規則版本（第 5 節） |
| 定義明確且可配置 | 每個 SMC / ICT 概念都有獨立的設定物件，設定會被雜湊成版本識別 |
| 規則、模型、風險、執行分離 | 四個獨立模組，彼此只透過明確的資料結構溝通（第 3 節） |
| 不假裝模型有效 | 資料量不足或未優於基準時如實呈現；啟用模型需通過預先定義的門檻 |
| 回測必須含成本 | 手續費、滑價、Funding 是執行模型的必要輸入，不是選項 |

---

## 2. 執行期架構［已實作］

```mermaid
flowchart LR
    Browser["瀏覽器"]
    subgraph compose["Docker Compose（對外只綁定 127.0.0.1）"]
        FE["frontend<br/>Next.js :3000"]
        BE["backend<br/>FastAPI :8000"]
        WK["worker<br/>Celery"]
        MG["migrate<br/>（一次性）"]
        PG[("postgres :5432")]
        RD[("redis :6379")]
        PM["prometheus<br/>（選用）"]
        GF["grafana<br/>（選用）"]
    end
    EX["交易所公開 API<br/>（唯讀市場資料）"]

    Browser -->|"/api/v1/* 與頁面"| FE
    FE -->|"server-side proxy<br/>寫入請求附加 X-API-Key"| BE
    BE -->|async| PG
    BE -->|"派送工作 / 快取"| RD
    RD --> WK
    WK -->|sync| PG
    WK -->|"下載市場資料<br/>（rate limit + 重試）"| EX
    MG -->|"alembic upgrade head<br/>+ 初始參考資料"| PG
    PM -->|"/metrics"| BE
    GF --> PM
```

| 服務 | 職責 | 備註 |
|---|---|---|
| `frontend` | 管理介面；同時是瀏覽器與後端之間的 proxy | 管理金鑰只存在 server-side 環境變數 |
| `backend` | 版本化 REST API；只做查詢與派送工作，不執行耗時運算 | async SQLAlchemy |
| `worker` | 所有耗時工作：資料同步、分析、資料集、訓練、回測 | sync SQLAlchemy |
| `migrate` | 套用 migration、建立初始參考資料後結束 | `backend` / `worker` 等它成功才啟動 |
| `postgres` | 唯一的事實來源（source of truth） | named volume |
| `redis` | Celery broker / result backend、快取 | |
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

### 3.1 資料流［Market Data、Rule Engine、Multi-Timeframe Context 已實作；其餘為設計］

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
    ML --> DE["Decision Engine<br/>(Phase 7)"]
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
| `ict`（模型 plugin） | 4 | Judas Swing、Silver Bullet、Power of Three 等進場模型，各自獨立的規則與測試 | `smc` 的結果與市場脈絡 | 同上 | 修改 `smc` 的核心判定 |
| `setup_detection` | 4 | 依設定檔判斷交易 Setup | 市場脈絡 | Setup（進場區、SL、TP、條件明細） | 用單一總分決定進場 |
| `feature_engineering` | 4 | 產生可重現、有版本的特徵 | 市場脈絡 | 特徵向量 | 使用該時間點之後的任何資訊 |
| `labeling` | 4 | Triple Barrier 標籤 | Setup + 之後的 K 線 | 標籤與產生依據 | 把標籤資訊回流到特徵；假設 TP 先成交 |
| `datasets` | 4 | 版本、切分、匯出、品質檢查 | 特徵 + 標籤 | 資料集版本 | 隨機打亂後切分 |
| `ml_training` / `model_evaluation` | 5 | 訓練、校準、評估、解釋 | 資料集版本 | 模型 + 評估報告 | 把未校準的輸出稱為勝率；未經評估就啟用模型 |
| `risk_management` | 6 | 部位計算、風險限制 | 帳戶狀態、Setup | 允許 / 拒絕 + 下單數量 | 被 ML 預測覆寫 |
| `backtesting` | 6 | 事件驅動回測、成交模擬、績效 | K 線、Setup、執行假設 | 逐筆交易、績效報告 | 用未來資料決定成交 |
| `paper_trading` | 7 | 即時模擬交易 | 即時資料 + 以上所有模組 | 模擬訂單、部位、PnL | 連接實盤下單 |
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

### 3.5 四個責任的分離

```
Rule Engine   辨識市場結構、產生 Setup            → 確定性、可重現
ML Model      根據歷史資料評估 Setup              → 只提供機率與預期值，不能自行進場
Risk Engine   部位大小與風險限制                  → 擁有否決權，不受 ML 影響
Execution     下單與成交模擬                      → 回測與 Paper Trading 共用同一套假設
```

LLM 只能用於解釋分析結果與產生報告，不能取代以上任何一個確定性模組。

---

## 4. 防止 Look-ahead 的核心設計［4.1–4.3 已實作；4.4 為設計］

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
- 目前使用引擎的是分析流程（`services/analysis_run.py`）。之後的資料集產生、回測與 Paper Trading
  會使用同一份引擎程式碼，三者的結果才能互相驗證［設計］。
- 資料洩漏測試（`backend/tests/leakage/`）以通用形式撰寫：
  - **確認時間**：每筆結果都在產生它的那根 K 線內確認，而且結果裡沒有任何時間欄位晚於確認時間。
    以五個時間框架的合成 K 線（含有缺漏的序列）、三組不同的規則設定、以及 repo 內附的真實 OKX K 線（15m / 1H / 4H / 1D，預設設定）檢查。
  - **prefix invariance**：以 `bars[:n]` 執行得到的結果與狀態，必須等於以全部 K 線執行到第 `n` 根時的結果與狀態（合成 K 線，三個切點）。
  - **改變未來不影響過去**：修改第 `n` 根之後的 K 線，前 `n` 根的結果不變（合成 K 線，三個切點）。
  - **歷史狀態可重建**：由時間欄位重建的狀態，等於當時引擎實際的狀態（三組不同的規則設定）。
  - 經過資料庫與 API 之後再驗證一次（`tests/integration/test_analysis_api.py`）：API 的 `as_of` 查詢結果，等於只給到那個時刻為止的 K 線直接執行引擎的結果。

### 4.3 多時間框架對齊［引擎已實作；Setup 評估為 Phase 4］

把所有時間框架的 K 線依 `close_time` 排序成單一事件流（`merge_bars`）；同一時刻收盤時，較大的時間框架先處理。在時間 `T`：

1. 先把所有 `close_time == T` 的 K 線（不論時間框架）送進各自的引擎。
2. 再以當下的各引擎狀態評估 Setup［Phase 4］。

因此 15m 在 10:15 做判斷時，1H 引擎只處理到 10:00 收盤的那根，不可能看到 11:00 才收盤的 1H K 線。
`MultiTimeframeEngine` 另外維護一個共用的時鐘，收盤時間早於時鐘的 K 線一律拒絕。

目前 API 的 `GET /analysis/snapshot` **不是**用這個方式組成的：它把各時間框架「最新一次完成的分析」的摘要放在一起，
每個時間框架各有自己的 `as_of`，只用來檢視目前的狀態。需要某個過去時刻的多時間框架脈絡時
（Phase 4 的 Setup 偵測與資料集），必須使用 `MultiTimeframeEngine` 逐根執行。

### 4.4 標籤與特徵的隔離［設計，Phase 4］

標籤（Triple Barrier）必然需要未來 K 線，所以它是獨立模組：
特徵在 Setup 的 `confirmed_at` 當下就被快照下來，標籤在之後才計算並另外儲存，兩者不共用任何中間狀態。

---

## 5. 核心資料模型

### 5.1 已實作（Phase 1–3）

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

### 5.2 後續階段的資料表分組［設計，尚未實作］

每個階段會新增一支 migration；資料表在該階段實作時才建立，避免出現沒有程式碼使用的空表。
Market Data 的六張表（`market_candles`、`funding_rates`、`open_interest`、`order_book_snapshots`、`data_sync_jobs`、`data_quality_reports`）已在 Phase 2 建立。
SMC / ICT 的十一張表已在 Phase 3 建立：`analysis_runs`，以及 `swing_points`、`market_structures`、`displacements`、`fair_value_gaps`、`order_blocks`、`liquidity_zones`、`liquidity_events`、`premium_discount_zones`、`trading_sessions`、`opening_prices`。
比原本的規劃多了三張：`analysis_runs`（每筆結果所屬的分析）、`displacements`、`opening_prices`。

| 分組 | 資料表 | 階段 |
|---|---|---|
| Setup | `detected_setups` | 4 |
| Machine Learning | `feature_datasets`、`feature_records`、`labels`、`dataset_versions`、`training_jobs`、`model_registry`、`model_evaluations`、`prediction_records` | 4–5 |
| Backtesting | `backtest_jobs`、`backtest_results`、`backtest_trades`、`backtest_equity_curves`、`backtest_metrics` | 6 |
| Trading | `trading_strategies`、`strategy_versions`、`trading_signals`、`trading_orders`、`trading_positions`、`trading_transactions`、`trading_accounts` | 6–7 |
| Monitoring | `model_monitoring`（`system_events`、`audit_logs`、`data_quality_reports` 已在前面階段建立） | 8 |

設計準則：

- SMC / ICT 結構的核心欄位（價格、時間、方向、狀態）一律正規化成欄位；只有「可變動的參數與附加資訊」才放 JSONB。
- 所有時間以 UTC `timestamptz` 儲存。
- 每一筆偵測結果都屬於某一次分析（`analysis_runs`）；分析記錄了 `rule_version`、參數雜湊與完整設定，所以不同定義的結果可以並存。［已實作］

### 5.3 可追溯鏈［前兩段已實作；其餘為設計］

```
market_candles → analysis_runs（輸入檢查碼、規則版本、完整設定）
  → swing_points / market_structures / fair_value_gaps / …        ← 目前實作到這裡
  → detected_setups
  → feature_records → model_registry（版本） → prediction_records
  → trading_signals（風險決策） → trading_orders → trading_positions（最終結果）
```

每一段都以外鍵或版本欄位連到前一段，任何一筆交易訊號都能一路回溯到原始 K 線。

目前已實作的兩段：偵測結果以外鍵連到分析（`run_id`）；分析記錄標的、時間框架、範圍與所用 K 線的檢查碼。
結果與個別 K 線之間沒有外鍵，而是以「標的 × 時間框架 × `candle_time`」對應到 `market_candles` 的主鍵——已收盤的 K 線不可覆寫，所以這個對應是穩定的。

---

## 6. 安全性［已實作的部分］

| 項目 | 作法 |
|---|---|
| 機密管理 | 全部來自環境變數 / `.env`（已被 `.gitignore` 排除）；程式碼與映像檔內沒有任何機密。密碼與含密碼的連線字串在設定物件中一律是 `SecretStr`，不會出現在 `repr`、`model_dump`、日誌或測試失敗輸出 |
| 必要機密檢查 | Compose 以 `${VAR:?}` 強制要求；後端啟動時再驗證一次 |
| 寫入類 API | 需要 `X-API-Key`；伺服器未設定金鑰時一律拒絕（fail closed）；比對使用固定時間比較 |
| 前端 | 瀏覽器只連 Next.js；金鑰由 server-side proxy 附加（僅限非 GET / HEAD），不使用 `NEXT_PUBLIC_`；proxy 的請求 / 回應標頭採允許清單、拒絕跨站寫入、不跟隨重新導向、限制路徑在 `/api/v1/` 之內 |
| 網路暴露 | 所有對外連接埠只綁定 `127.0.0.1` |
| 交易所 | 只使用公開市場資料 API，不需要、也不儲存任何交易所金鑰 |
| 實盤下單 | 未實作；設定為啟用時拒絕啟動 |
| 稽核 | 建立同步工作（`market.sync.request`）與檔案匯入（`market.import_candles`，含檔案 SHA-256）都會寫入 `audit_logs`，與業務操作在同一個交易內；啟用模型、啟停 Paper Trading 等操作在對應階段加入 |
| Rate limit | 行程內滑動視窗（依來源 IP）；多行程部署時需改為 Redis 後端 |
| 容器 | 以非 root 使用者執行 |

已知限制：Redis 未設定密碼（僅在 Compose 內部網路與 `127.0.0.1` 可連）；前端沒有使用者登入，連得到前端連接埠就等同擁有管理權限。兩者都表示本系統目前不適合直接暴露到公開網路。

---

## 7. 可觀測性［已實作的部分］

- `GET /health`：liveness，不檢查外部依賴。
- `GET /api/v1/health`：readiness，實際檢查資料庫、migration 版本、Redis、Celery worker；資料庫異常回 503。
- `GET /metrics`：Prometheus 格式（HTTP 請求數與延遲，以路由樣板為 label）。
- 日誌：development 為易讀格式，production 為單行 JSON。
- 資料同步：每個工作的狀態、進度游標、筆數與錯誤訊息都在 `data_sync_jobs`，可由 `/api/v1/market/sync-jobs` 查詢；資料品質由 `/api/v1/market/quality-reports` 查詢。
- **尚未實作**：同步失敗或品質異常的主動告警、Grafana 儀表板（Phase 8）。
