# Database Design

> 只描述**已經存在於 migration 中**的資料表。後續階段的資料表在實作時才會加入本文件。
> 規劃中的資料表分組見 [ARCHITECTURE.md §5.2](ARCHITECTURE.md)。

最後更新：2026-12-26（migration head：`0007`）

---

## 1. 通用規則

| 規則 | 說明 |
|---|---|
| 時間 | 一律 `timestamptz`，以 UTC 儲存 |
| 價格 / 數量 | `NUMERIC(30,12)`（精確儲存）；ORM 讀出為 `float` 供數值運算 |
| 命名 | 主鍵 `pk_<table>`、外鍵 `fk_<table>_<col>_<ref_table>`、唯一 `uq_<table>_<…>`、索引 `ix_<table>_<…>`；多欄位約束一律給明確名稱 |
| JSONB | 只放「可變動的參數與附加資訊」；核心欄位必須正規化 |
| 市場資料的來源 | 每一筆都有 `source` 欄位（`okx`、`import:csv`、`import:parquet`），可以追溯是哪個管道寫入的 |
| Migration | 每個階段一支；`tests/integration` 會驗證 ORM model 與 migration 完全一致，以及 upgrade → downgrade → upgrade 可往返 |

---

## 2. ER Diagram（目前）

```mermaid
erDiagram
    exchanges ||--o{ trading_symbols : "exchange_id"
    trading_symbols ||--o{ market_candles : "symbol_id"
    trading_symbols ||--o{ funding_rates : "symbol_id"
    trading_symbols ||--o{ open_interest : "symbol_id"
    trading_symbols ||--o{ order_book_snapshots : "symbol_id"
    trading_symbols ||--o{ data_sync_jobs : "symbol_id"
    trading_symbols ||--o{ data_quality_reports : "symbol_id"
    data_sync_jobs ||--o{ data_quality_reports : "sync_job_id"
    trading_symbols ||--o{ analysis_runs : "symbol_id"
    analysis_runs ||--o{ swing_points : "run_id"
    analysis_runs ||--o{ market_structures : "run_id"
    analysis_runs ||--o{ displacements : "run_id"
    analysis_runs ||--o{ fair_value_gaps : "run_id"
    analysis_runs ||--o{ order_blocks : "run_id"
    analysis_runs ||--o{ liquidity_zones : "run_id"
    analysis_runs ||--o{ liquidity_events : "run_id"
    analysis_runs ||--o{ premium_discount_zones : "run_id"
    analysis_runs ||--o{ trading_sessions : "run_id"
    analysis_runs ||--o{ opening_prices : "run_id"
    feature_datasets ||--o{ dataset_versions : "dataset_id"
    dataset_versions ||--o{ detected_setups : "dataset_version_id"
    dataset_versions ||--o{ feature_records : "dataset_version_id"
    dataset_versions ||--o{ labels : "dataset_version_id"
    trading_symbols ||--o{ detected_setups : "symbol_id"
    trading_symbols ||--o{ feature_records : "symbol_id"
    detected_setups ||--o| feature_records : "setup_ref"
    detected_setups ||--o| labels : "setup_ref"
    dataset_versions ||--o{ training_jobs : "dataset_version_id"
    dataset_versions ||--o{ model_registry : "dataset_version_id"
    training_jobs ||--o| model_registry : "training_job_id"
    model_registry ||--|| model_artifacts : "model_id"
    model_registry ||--o{ model_evaluations : "model_id"
    model_registry ||--o{ prediction_records : "model_id"
    detected_setups ||--o{ prediction_records : "setup_ref"
    exchanges {
        int id PK
        varchar code UK
        varchar name
        bool is_active
        jsonb capabilities
        timestamptz created_at
        timestamptz updated_at
    }
    trading_symbols {
        int id PK
        int exchange_id FK
        varchar symbol
        varchar market_type
        varchar base_asset
        varchar quote_asset
        varchar settle_asset
        numeric contract_value
        varchar contract_value_currency
        numeric contract_multiplier
        numeric tick_size
        numeric lot_size
        numeric min_order_size
        numeric max_leverage
        timestamptz listed_at
        timestamptz spec_synced_at
        jsonb raw_spec
        bool is_active
    }
    system_events {
        bigint id PK
        timestamptz occurred_at
        varchar level
        varchar source
        varchar event_type
        text message
        jsonb payload
    }
    audit_logs {
        bigint id PK
        timestamptz occurred_at
        varchar actor
        varchar action
        varchar target_type
        varchar target_id
        varchar request_ip
        jsonb detail
    }
    market_candles {
        int symbol_id PK,FK
        varchar timeframe PK
        timestamptz open_time PK
        timestamptz close_time
        numeric open
        numeric high
        numeric low
        numeric close
        numeric volume
        numeric volume_contracts
        numeric quote_volume
        bigint trade_count
        bool is_closed
        varchar source
        timestamptz ingested_at
    }
    funding_rates {
        int symbol_id PK,FK
        timestamptz funding_time PK
        numeric funding_rate
        numeric realized_rate
        varchar source
        timestamptz ingested_at
    }
    open_interest {
        int symbol_id PK,FK
        timestamptz observed_at PK
        numeric open_interest
        numeric open_interest_base
        numeric open_interest_usd
        varchar source
        timestamptz ingested_at
    }
    order_book_snapshots {
        bigint id PK
        int symbol_id FK
        timestamptz captured_at
        int depth
        numeric best_bid
        numeric best_ask
        numeric spread
        jsonb bids
        jsonb asks
        varchar source
    }
    data_sync_jobs {
        uuid id PK
        int symbol_id FK
        varchar data_type
        varchar timeframe
        varchar mode
        timestamptz range_start
        timestamptz range_end
        varchar status
        timestamptz progress_cursor
        int rows_fetched
        int rows_inserted
        int rows_updated
        int rows_rejected
        int attempts
        text error_message
        varchar task_id
        varchar requested_by
        timestamptz created_at
        timestamptz started_at
        timestamptz finished_at
    }
    data_quality_reports {
        bigint id PK
        int symbol_id FK
        uuid sync_job_id FK
        varchar data_type
        varchar timeframe
        timestamptz range_start
        timestamptz range_end
        timestamptz checked_at
        varchar status
        int total_rows
        int expected_rows
        int missing_count
        int duplicate_count
        int invalid_count
        int unclosed_count
        jsonb gaps
        jsonb issues
    }
    analysis_runs {
        uuid id PK
        int symbol_id FK
        varchar timeframe
        timestamptz range_start
        timestamptz range_end
        varchar status
        varchar rule_version
        varchar config_fingerprint
        jsonb config
        int bars_processed
        timestamptz analysed_until
        int missing_bars
        varchar input_checksum
        jsonb result_counts
        jsonb summary
    }
    feature_datasets {
        uuid id PK
        varchar name UK
        text description
    }
    dataset_versions {
        uuid id PK
        uuid dataset_id FK
        int version
        varchar status
        jsonb recipe
        varchar recipe_fingerprint
        timestamptz range_start
        timestamptz range_end
        varchar source_data_version
        varchar content_checksum
        int setup_count
        int sample_count
        jsonb statistics
        jsonb quality
        varchar quality_status
    }
    detected_setups {
        bigint id PK
        uuid dataset_version_id FK
        varchar setup_id
        int symbol_id FK
        varchar definition
        varchar status
        timestamptz detected_at
        numeric entry_price
        numeric stop_loss
        numeric take_profit
        numeric reference_price
    }
    feature_records {
        bigint id PK
        bigint setup_ref FK
        timestamptz timestamp
        varchar feature_version
        jsonb values
    }
    labels {
        bigint id PK
        bigint setup_ref FK
        varchar outcome
        float realized_r_net
        timestamptz label_end_time
        varchar split
        float sample_weight
    }
    training_jobs {
        uuid id PK
        uuid dataset_version_id FK
        varchar status
        varchar stage
        varchar name
        varchar task
        varchar algorithm
        jsonb spec
        varchar spec_fingerprint
    }
    model_registry {
        uuid id PK
        uuid training_job_id FK
        uuid dataset_version_id FK
        varchar name
        int version
        varchar task
        varchar algorithm
        varchar dataset_checksum
        varchar artifact_checksum
        jsonb report
        jsonb gates
        bool beats_baseline
        bool is_active
        varchar mlflow_run_id
    }
    model_artifacts {
        uuid model_id PK
        bytea content
    }
    model_evaluations {
        bigint id PK
        uuid model_id FK
        varchar split
        int sample_count
        jsonb metrics
    }
    prediction_records {
        bigint id PK
        uuid model_id FK
        bigint setup_ref FK
        varchar split
        float setup_score
        float probability_tp
        float expected_r
        jsonb contributions
    }
    backtest_jobs ||--o{ backtest_results : "job_id"
    model_registry ||--o{ backtest_results : "model_id"
    backtest_results ||--o{ backtest_trades : "result_id"
    backtest_results ||--o{ backtest_equity_curves : "result_id"
    backtest_results ||--o{ backtest_metrics : "result_id"
    backtest_jobs {
        uuid id PK
        varchar status
        varchar stage
        varchar name
        jsonb spec
        varchar spec_fingerprint
        jsonb source_data
        varchar source_data_version
        jsonb warnings
    }
    backtest_results {
        uuid id PK
        uuid job_id FK
        varchar variant
        bool is_baseline
        uuid model_id FK
        float threshold
        int trade_count
        float net_profit
        float total_return_pct
        varchar verdict
        int in_sample_trades
        jsonb metrics
        jsonb comparison
        varchar checksum
    }
    backtest_trades {
        bigint id PK
        uuid result_id FK
        int sequence
        varchar setup_id
        float net_pnl
        float r_net
        varchar exit_reason
        jsonb fills
        jsonb setup
    }
    backtest_equity_curves {
        bigint id PK
        uuid result_id FK
        timestamptz time
        float equity
        float drawdown_pct
    }
    backtest_metrics {
        bigint id PK
        uuid result_id FK
        varchar dimension
        varchar key
        int trades
        float average_r
    }
    trading_strategies ||--o{ strategy_versions : "strategy_id"
    model_registry ||--o{ strategy_versions : "model_id"
    strategy_versions ||--o{ trading_accounts : "strategy_version_id"
    trading_accounts ||--o{ trading_signals : "account_id"
    trading_accounts ||--o{ trading_orders : "account_id"
    trading_accounts ||--o{ trading_positions : "account_id"
    trading_accounts ||--o{ trading_transactions : "account_id"
    trading_accounts ||--o{ trading_equity_points : "account_id"
    trading_strategies {
        uuid id PK
        varchar name UK
    }
    strategy_versions {
        uuid id PK
        uuid strategy_id FK
        int version
        jsonb spec
        varchar fingerprint
        varchar rule_version
        varchar setup_version
        varchar feature_version
        varchar engine_version
        uuid model_id FK
        float threshold
    }
    trading_accounts {
        uuid id PK
        varchar name
        varchar mode
        uuid strategy_version_id FK
        varchar status
        varchar stop_reason
        timestamptz started_at
        timestamptz expires_at
        timestamptz as_of
        float balance
        float equity
        jsonb snapshot
        jsonb performance
        varchar history_checksum
    }
    trading_signals {
        bigint id PK
        uuid account_id FK
        varchar setup_id
        varchar action
        varchar reason
        float score
        jsonb checks
        jsonb risk_checks
        jsonb setup
        jsonb features
    }
    trading_orders {
        bigint id PK
        uuid account_id FK
        varchar setup_id
        varchar order_type
        float price
        float contracts
        varchar status
    }
    trading_positions {
        bigint id PK
        uuid account_id FK
        varchar setup_id
        varchar status
        int sequence
        float entry_price
        float unrealized_pnl
        float net_pnl
        varchar exit_reason
        jsonb fills
    }
    trading_transactions {
        bigint id PK
        uuid account_id FK
        int sequence
        timestamptz time
        varchar kind
        float fee
        float amount
    }
    trading_equity_points {
        bigint id PK
        uuid account_id FK
        timestamptz time
        float balance
        float equity
    }
```

分析結果的十張資料表欄位較多，圖中只畫出關聯；欄位見 3.12–3.15。資料集的五張表見 3.16–3.20，
模型訓練的五張表見 3.21–3.25，回測的五張表見 3.26–3.30，模擬交易的八張表見 3.31–3.38。

---

## 3. 資料表

### 3.1 `exchanges`

交易所。策略與規則邏輯不可寫死交易所；交易所專屬的行為都在 adapter 內。

| 欄位 | 型別 | 約束 | 說明 |
|---|---|---|---|
| `id` | int | PK | |
| `code` | varchar(32) | NOT NULL, UNIQUE | 例如 `okx` |
| `name` | varchar(64) | NOT NULL | 顯示名稱 |
| `is_active` | bool | NOT NULL, default true | |
| `capabilities` | jsonb | NOT NULL, default `{}` | adapter 實際支援的資料類型（Phase 2 由 adapter 宣告後寫入） |
| `created_at` / `updated_at` | timestamptz | NOT NULL | |

### 3.2 `trading_symbols`

交易標的與合約規格。

| 欄位 | 型別 | 約束 | 說明 |
|---|---|---|---|
| `id` | int | PK | |
| `exchange_id` | int | NOT NULL, FK → `exchanges.id`（RESTRICT） | |
| `symbol` | varchar(64) | NOT NULL | 交易所原生代碼，例如 `BTC-USDT-SWAP` |
| `market_type` | varchar(16) | NOT NULL, default `swap` | |
| `base_asset` / `quote_asset` / `settle_asset` | varchar(16) | NULL | 由交易所同步 |
| `contract_value` | numeric | NULL | 合約面值（OKX `ctVal`） |
| `contract_value_currency` | varchar(16) | NULL | 面值幣別（OKX `ctValCcy`） |
| `contract_multiplier` | numeric | NULL | OKX `ctMult` |
| `tick_size` | numeric | NULL | 最小價格跳動 |
| `lot_size` | numeric | NULL | 下單數量精度 |
| `min_order_size` | numeric | NULL | 最小下單量 |
| `max_leverage` | numeric | NULL | |
| `listed_at` | timestamptz | NULL | 上市時間 |
| `spec_synced_at` | timestamptz | NULL | 合約規格最後同步時間 |
| `raw_spec` | jsonb | NULL | 交易所回傳的原始規格（保留供查核） |
| `is_active` | bool | NOT NULL, default true | |

- **唯一約束** `uq_trading_symbols_exchange_symbol (exchange_id, symbol)`：同一交易所的標的不可重複；這個索引同時涵蓋以 `exchange_id` 查詢的需求，所以不另建單欄索引。
- **合約規格欄位在同步前一律為 NULL**。初始化流程只建立標的名稱，不會自行填入任何規格數值；部位計算在規格未同步時必須拒絕執行（Phase 6）。

### 3.3 `system_events`

系統層級事件（同步失敗、資料品質警示、模型狀態變更等）。

| 欄位 | 型別 | 約束 | 說明 |
|---|---|---|---|
| `id` | bigint | PK | |
| `occurred_at` | timestamptz | NOT NULL, default now() | |
| `level` | varchar(16) | NOT NULL | `info` / `warning` / `error` |
| `source` | varchar(64) | NOT NULL | 產生事件的模組 |
| `event_type` | varchar(64) | NOT NULL | |
| `message` | text | NOT NULL | |
| `payload` | jsonb | NULL | |

索引：`ix_system_events_occurred_at (occurred_at)`、`ix_system_events_source_event_type (source, event_type)`。

### 3.4 `audit_logs`

高風險操作的稽核紀錄。**只新增、不修改、不刪除**。

| 欄位 | 型別 | 約束 | 說明 |
|---|---|---|---|
| `id` | bigint | PK | |
| `occurred_at` | timestamptz | NOT NULL, default now() | |
| `actor` | varchar(64) | NOT NULL | 操作者 |
| `action` | varchar(64) | NOT NULL | 例如 `model.activate` |
| `target_type` / `target_id` | varchar(64) | NULL | 操作對象 |
| `request_ip` | varchar(64) | NULL | |
| `detail` | jsonb | NULL | |

索引：`ix_audit_logs_occurred_at (occurred_at)`、`ix_audit_logs_action (action)`。

目前會寫入稽核紀錄的操作：

| `action` | 觸發時機 | `detail` 內容 |
|---|---|---|
| `market.sync.request` | `POST /api/v1/market/sync` | 交易所、標的、時間框架、資料類型、模式、區間、建立的工作 ID |
| `market.import_candles` | 以命令列工具從檔案匯入 K 線 | 檔名、格式、**檔案 SHA-256**、時區與成交量單位設定、列數統計、品質狀態 |

### 3.5 `market_candles`

K 線。Phase 3 之後的所有分析、特徵、標籤、回測都以這張表為唯一的價格來源。

| 欄位 | 型別 | 約束 | 說明 |
|---|---|---|---|
| `symbol_id` | int | PK, FK → `trading_symbols.id`（RESTRICT） | |
| `timeframe` | varchar(8) | PK | `1m` / `5m` / `15m` / `1H` / `4H` / `1D` |
| `open_time` | timestamptz | PK | 開盤時間（UTC），必定對齊時間框架邊界 |
| `close_time` | timestamptz | NOT NULL | `open_time + 時間框架長度`；**這根 K 線從這一刻起才算已知** |
| `open` / `high` / `low` / `close` | numeric(30,12) | NOT NULL | |
| `volume` | numeric(30,12) | NOT NULL | **base asset 數量**（例如 BTC），跨交易所意義一致 |
| `volume_contracts` | numeric(30,12) | NULL | 合約張數（來源有提供時） |
| `quote_volume` | numeric(30,12) | NULL | 計價幣成交額 |
| `trade_count` | bigint | NULL | 成交筆數（OKX K 線不提供，為 NULL） |
| `is_closed` | bool | NOT NULL | 是否已收盤 |
| `source` | varchar(32) | NOT NULL | 寫入來源 |
| `ingested_at` | timestamptz | NOT NULL, default now() | |

- **主鍵 `(symbol_id, timeframe, open_time)`**：同時保證不重複，並作為時間範圍查詢的索引，不另建索引。
- **CHECK 約束**（資料庫層的最後一道防線，不合理的 K 線寫不進來）：
  `ck_market_candles_high_gte_low`、`ck_market_candles_ohlc_consistent`（high ≥ open/close 且 low ≤ open/close）、
  `ck_market_candles_positive_price`（low > 0）、`ck_market_candles_non_negative_volume`、`ck_market_candles_close_after_open`。
- **已收盤的資料列不可變**：寫入使用 `INSERT … ON CONFLICT DO UPDATE … WHERE market_candles.is_closed = false`。
  已存在且已收盤的 K 線不會被任何後續的同步或匯入覆寫；未收盤的 K 線會被更新，直到它變成已收盤。
- **未收盤的判定不只看來源**：即使來源標示為已收盤，只要 `close_time` 晚於寫入當下，一律存成 `is_closed=false`。
- 查詢預設只回傳 `is_closed=true` 的資料；規則引擎、特徵、標籤、回測一律只使用已收盤的 K 線。
- OKX 的日線必須使用 `1Dutc`（`1D` 是 UTC+8 對齊），adapter 已處理；本表的 `1D` 一律以 UTC 00:00 為界。

### 3.6 `funding_rates`

永續合約的資金費率（每次結算一筆）。

| 欄位 | 型別 | 約束 | 說明 |
|---|---|---|---|
| `symbol_id` | int | PK, FK（RESTRICT） | |
| `funding_time` | timestamptz | PK | 結算時間（UTC） |
| `funding_rate` | numeric(24,18) | NOT NULL | 費率的小數位數比價格多，所以使用不同的精度 |
| `realized_rate` | numeric(24,18) | NULL | 實際結算費率 |
| `source` / `ingested_at` | | NOT NULL | |

已存在的結算時間不會被覆寫（`ON CONFLICT DO NOTHING`）。OKX 只提供最近約 3 個月的歷史。

### 3.7 `open_interest`

未平倉量的時間點快照。

| 欄位 | 型別 | 約束 | 說明 |
|---|---|---|---|
| `symbol_id` | int | PK, FK（RESTRICT） | |
| `observed_at` | timestamptz | PK | 觀測時間 |
| `open_interest` | numeric(30,12) | NOT NULL | 合約張數 |
| `open_interest_base` | numeric(30,12) | NULL | base asset 數量 |
| `open_interest_usd` | numeric(30,12) | NULL | 美元價值 |
| `source` / `ingested_at` | | NOT NULL | |

### 3.8 `order_book_snapshots`

委託簿快照。最佳買賣價與價差正規化成欄位，各檔位明細放 JSONB（`[[price, size], …]`）。

| 欄位 | 型別 | 約束 | 說明 |
|---|---|---|---|
| `id` | bigint | PK | |
| `symbol_id` | int | NOT NULL, FK（RESTRICT） | |
| `captured_at` | timestamptz | NOT NULL | |
| `depth` | int | NOT NULL | 檔位數 |
| `best_bid` / `best_ask` / `spread` | numeric(30,12) | NULL | 單邊沒有掛單時為 NULL |
| `bids` / `asks` | jsonb | NOT NULL | bids 由高到低、asks 由低到高 |
| `source` | varchar(32) | NOT NULL | |

索引：`ix_order_book_snapshots_symbol_time (symbol_id, captured_at)`。
目前只有「手動觸發時抓一筆」；**連續收集沒有實作**（Phase 7 的模擬交易在已收盤的 K 線上撮合，不使用委託簿）。

### 3.9 `data_sync_jobs`

每一次資料同步或檔案匯入都是一筆工作紀錄，是資料來源可追溯性的起點。

| 欄位 | 型別 | 約束 | 說明 |
|---|---|---|---|
| `id` | uuid | PK | |
| `symbol_id` | int | NOT NULL, FK（RESTRICT） | |
| `data_type` | varchar(32) | NOT NULL | `candles` / `instrument` / `funding_rate` / `open_interest` / `order_book` |
| `timeframe` | varchar(8) | NULL | 只有 K 線有 |
| `mode` | varchar(16) | NOT NULL | `backfill`（回補）/ `incremental`（增量）/ `snapshot`（單次快照）/ `import`（檔案匯入） |
| `range_start` / `range_end` | timestamptz | NULL | 處理的區間 `[start, end)` |
| `status` | varchar(16) | NOT NULL, default `pending` | `pending` → `running` → `succeeded` / `failed` |
| `progress_cursor` | timestamptz | NULL | 進度游標，每完成一頁就更新並 commit |
| `rows_fetched` / `rows_inserted` / `rows_updated` / `rows_rejected` | int | NOT NULL, default 0 | 取得 / 新增 / 更新（未收盤→新值）/ 被拒絕的筆數 |
| `attempts` | int | NOT NULL, default 0 | 執行次數（含自動重試） |
| `error_message` | text | NULL | 失敗原因（最多 1000 字元）。這個欄位可以透過 API 讀到，所以只有市場資料模組自己定義的錯誤會保留訊息；其他例外只存類別名稱，細節寫在 worker 日誌 |
| `task_id` | varchar(64) | NULL | Celery task ID |
| `requested_by` | varchar(64) | NOT NULL | 發起者（`admin`、`cli`…） |
| `created_at` / `started_at` / `finished_at` | timestamptz | | |

索引：`ix_data_sync_jobs_status_created (status, created_at)`、`ix_data_sync_jobs_target (symbol_id, data_type, timeframe)`。

**進度游標的意義依模式而不同**：

| 模式 | 翻頁方向 | 游標的意義 | 中斷後重跑 |
|---|---|---|---|
| `backfill` | 由新到舊 | 游標之後（較新）的資料都已完成 | 從游標往更早繼續；遇到上市日之前沒有資料時自然停止 |
| `incremental` | 由舊到新 | 游標之前（較早）的資料都已完成 | 沿用第一次決定的起點，從游標往後繼續，**進度永遠連續，不會留下空洞** |

增量同步的起點是「最後一根已收盤的 K 線」與「最早一根尚未確認為已收盤的 K 線」兩者中較早的那一個，
所以先前沒有被確認到的 K 線不會被永遠跳過。

**同一個工作不會同時被執行兩次**：執行期間持有一個以工作 ID 為鍵的 PostgreSQL advisory lock
（放在獨立的連線上）。佇列重複投遞時，後到的執行者拿不到鎖就直接略過；
worker 異常終止時連線中斷，鎖會自動釋放，工作仍可被重新執行。這個機制不需要額外的資料表或欄位。

### 3.10 `data_quality_reports`

每次 K 線同步或匯入結束時，針對處理的區間產生一份品質報告。
報告檢查的是**資料庫裡實際存下來的資料**，不是單次抓取的內容。

| 欄位 | 型別 | 約束 | 說明 |
|---|---|---|---|
| `id` | bigint | PK | |
| `symbol_id` | int | NOT NULL, FK（RESTRICT） | |
| `sync_job_id` | uuid | NULL, FK → `data_sync_jobs.id`（SET NULL） | 產生這份報告的工作 |
| `data_type` / `timeframe` | varchar | | |
| `range_start` / `range_end` | timestamptz | NOT NULL | 檢查的區間 `[start, end)` |
| `checked_at` | timestamptz | NOT NULL, default now() | |
| `status` | varchar(8) | NOT NULL | `pass` / `warn` / `fail` |
| `total_rows` / `expected_rows` | int | NOT NULL | 區間內實際 / 應有的 K 線數 |
| `missing_count` | int | NOT NULL | 缺漏的 K 線數 |
| `duplicate_count` | int | NOT NULL | 來源資料中重複的筆數（已去重，不會寫入兩次） |
| `invalid_count` | int | NOT NULL | 被拒絕的筆數（不合理的 OHLC、數值超出範圍、時間未對齊、檔案中無法解析的列）。工作中斷後恢復執行時，以工作紀錄累計的 `rows_rejected` 為準 |
| `unclosed_count` | int | NOT NULL | 區間內尚未收盤的 K 線數 |
| `gaps` | jsonb | NOT NULL | `[{"start","end","missing"}]`，最多保留 200 段 |
| `issues` | jsonb | NOT NULL | 明細（`open_time` 或檔案的 `row`、`code`、`message`），最多保留 50 筆：被拒絕的資料，以及收盤時間已過卻仍未確認的 K 線（`stale_unclosed`） |

索引：`ix_data_quality_reports_target (symbol_id, timeframe, checked_at)`。

狀態的判定：

| 狀態 | 條件 |
|---|---|
| `fail` | 來源資料中有被拒絕的 K 線 |
| `warn` | 區間內有缺漏、來源資料有重複，或有收盤時間已過卻仍未確認為已收盤的 K 線 |
| `pass` | 完整且乾淨 |

正在形成中的 K 線（收盤時間還沒到）只記錄數量，不影響狀態——最新的那一根本來就還沒收盤。
收盤時間已過卻仍是未收盤的 K 線不會進入任何分析，但代表資料還不完整，所以報告是 `warn`。

報告以串流方式讀取資料庫（一次一批，只取 `open_time` 與 `is_closed`），
記憶體用量與 K 線數量無關。

### 3.11 `analysis_runs`

一次 SMC / ICT 分析：對某個標的 × 時間框架的一段已收盤 K 線，用一份固定的規則設定執行規則引擎。
所有偵測結果都屬於某一次分析，所以任何一筆結果都能追溯到「用哪些資料、哪一套定義算出來的」。

| 欄位 | 型別 | 約束 | 說明 |
|---|---|---|---|
| `id` | uuid | PK | |
| `symbol_id` | int | NOT NULL, FK（RESTRICT） | |
| `timeframe` | varchar(8) | NOT NULL | |
| `range_start` / `range_end` | timestamptz | NULL | 請求的範圍：開盤時間落在 `[start, end)` 的 K 線；NULL 表示不限制 |
| `status` | varchar(16) | NOT NULL, default `pending` | `pending` → `running` → `succeeded` / `failed`。`failed` 可以經由重新執行回到 `pending`；`succeeded` 之後不再變動。worker 在途中被強制結束時會停在 `running`，下次 worker 啟動時改為 `failed` |
| `rule_version` | varchar(16) | NOT NULL | 規則引擎的版本 |
| `config_fingerprint` | varchar(64) | NOT NULL | 規則版本與全部參數的雜湊 |
| `config` | jsonb | NOT NULL | 完整的規則設定（含所有預設值）。執行時由這裡還原設定，並核對它的雜湊與 `config_fingerprint` 相同，不同就拒絕執行 |
| `bars_processed` | int | NOT NULL, default 0 | 實際分析的 K 線根數 |
| `first_bar_time` / `last_bar_time` | timestamptz | NULL | 第一根與最後一根 K 線的開盤時間 |
| `analysed_until` | timestamptz | NULL | 最後一根 K 線的收盤時間：結果「截至」這個時刻 |
| `missing_bars` | int | NOT NULL, default 0 | 第一根到最後一根之間缺漏的 K 線根數 |
| `input_checksum` | varchar(64) | NULL | 所用 K 線（時間與 OHLCV）的 SHA-256 |
| `result_counts` | jsonb | NULL | 各結果資料表寫入的筆數 |
| `summary` | jsonb | NULL | 分析結束時的狀態摘要（欄位定義見 SMC_RULES.md 第 10.1 節） |
| `attempts` | int | NOT NULL, default 0 | 執行次數（重新執行會增加） |
| `error_message` | text | NULL | 失敗原因。可以透過 API 讀到，所以只有分析模組自己定義的錯誤會保留訊息；其他例外只存類別名稱 |
| `task_id` | varchar(64) | NULL | Celery task ID |
| `requested_by` | varchar(64) | NOT NULL | 發起者 |
| `created_at` / `started_at` / `finished_at` | timestamptz | | |

索引：`ix_analysis_runs_target (symbol_id, timeframe, status, finished_at)`（找最新完成的一次）、
`ix_analysis_runs_status_created (status, created_at)`。

**寫入方式：**

- 執行時先把狀態改成 `running` 並 commit，然後在**單一交易**內寫入全部結果與完成狀態。
  中途失敗時結果全部 rollback，只留下 `failed` 與原因——不會有只寫了一半的分析。
- 完成（`succeeded`）的分析不會被重新執行，內容不再變動。失敗的分析被再次執行時會重新計算。
- 執行期間持有以分析 ID 為鍵的 advisory lock（與 `data_sync_jobs` 相同的機制），不會同時被執行兩次。
- K 線以每批 5,000 根串流讀取，結果以每批 2,000 筆寫入，記憶體用量不隨資料量線性成長
  （價格區域與流動性價位除外：它們的最終狀態要到分析結束才知道，執行期間留在記憶體裡）。

### 3.12 分析結果：共通欄位

十張結果資料表都有下列欄位：

| 欄位 | 型別 | 約束 | 說明 |
|---|---|---|---|
| `id` | bigint | PK | |
| `run_id` | uuid | NOT NULL, FK → `analysis_runs.id`（CASCADE） | 所屬的分析 |
| `confirmed_at` | timestamptz | NOT NULL | 這筆結果最早可以被知道的時刻（確認它的那根 K 線的收盤時間） |

每張表都有索引 `ix_<table>_run_confirmed (run_id, confirmed_at)`。
查詢「時刻 T 已知的結果」的條件一律是 `confirmed_at <= T`。

有 `candle_time` 的資料表（型態所在的 K 線的開盤時間）都有檢查約束 `confirmed_at > candle_time`
（`liquidity_zones`、`opening_prices` 除外）。

規格書要求每筆規則結果保留的資訊，對應如下：

| 規格書的項目 | 存放位置 |
|---|---|
| Detection Result | 該筆資料本身（`kind`、`direction`、`label`…） |
| Detection Timestamp、Confirmation Timestamp | `confirmed_at`。引擎只輸出已確認的結果，偵測與確認是同一個時刻；尚未確認的候選不寫入資料庫 |
| Source Candle | `candle_time`（搭配分析的標的與時間框架） |
| Reference Price | `price` / `level` / `top`、`bottom` / `high`、`low` |
| Invalidation Price | 價格區域的 `invalidation_price`。流動性價位的 `price` 本身就是被取走的界線；Swing、結構突破等事件是已發生的事實，沒有失效價位 |
| Timeframe | `analysis_runs.timeframe` |
| Detection Parameters | `analysis_runs.config`、`config_fingerprint`、`rule_version` |
| Validity Status | 價格區域與流動性價位的 `status` 與各個時間欄位；事件型的結果確認後不會改變 |

### 3.13 分析結果：事件

確認之後不會再改變的結果，引擎產生時就寫入。

**`swing_points`** — 已確認的 Swing High / Low

| 欄位 | 型別 | 說明 |
|---|---|---|
| `kind` | varchar(8) | `high` / `low` |
| `scope` | varchar(8) | `internal` / `external` |
| `price` | numeric | |
| `candle_time` | timestamptz | Swing 所在的 K 線 |
| `label` | varchar(4), NULL | `HH` / `LH` / `EQH` / `HL` / `LL` / `EQL`；第一個 Swing 為 NULL |

**`market_structures`** — 結構突破（BOS / CHoCH / MSS 各自一筆）

| 欄位 | 型別 | 說明 |
|---|---|---|
| `kind` | varchar(8) | `bos` / `choch` / `mss` |
| `scope` | varchar(8) | `internal` / `external` |
| `direction` | varchar(8) | `bullish` / `bearish` |
| `level` / `level_time` | numeric / timestamptz | 被突破的價位，以及形成它的 Swing 所在的 K 線 |
| `candle_time` | timestamptz | 完成突破的 K 線 |
| `trend_before` | varchar(8), NULL | 突破之前的趨勢 |
| `with_displacement` / `after_sweep` | bool | 是否伴隨 Displacement、之前是否取走反方向的流動性 |

**`displacements`**

| 欄位 | 型別 | 說明 |
|---|---|---|
| `direction` | varchar(8) | |
| `candle_time` | timestamptz | |
| `body_atr` / `body_ratio` | float | 實體相對於 ATR 的倍數、占整根範圍的比例 |
| `volume_ratio` / `relative_body` | float, NULL | 沒有足夠的歷史資料時為 NULL |
| `consecutive` | int | 連續同方向的 K 線根數（含這根） |

**`liquidity_events`** — 流動性被取走的事件

| 欄位 | 型別 | 說明 |
|---|---|---|
| `level_id` | int | 對應同一次分析的 `liquidity_zones.level_id` |
| `event_type` | varchar(8) | `raid` / `sweep` |
| `side` / `kind` / `price` / `label` | | 事件發生時價位的內容（複製一份，查詢事件時不必 join） |

**`premium_discount_zones`** — Dealing Range。每一筆從 `confirmed_at` 起生效，直到下一筆出現為止

| 欄位 | 型別 | 說明 |
|---|---|---|
| `low` / `low_time`、`high` / `high_time` | numeric / timestamptz | 區間的兩端與所在的 K 線；檢查約束 `high > low` |
| `direction` | varchar(8) | 低點在前為 `bullish` |
| `equilibrium` | numeric | 中點 |
| `ote_low` / `ote_high` | numeric | OTE 區域的下緣與上緣 |

**`trading_sessions`** — 已結束的時段與它的高低點。`confirmed_at` 是時段結束的時間

| 欄位 | 型別 | 說明 |
|---|---|---|
| `name` | varchar(64) | 時段名稱 |
| `category` | varchar(16) | `session` / `killzone` / `macro` |
| `start_time` / `end_time` | timestamptz | UTC；檢查約束 `end_time > start_time` |
| `high` / `low` | numeric | 檢查約束 `high >= low` |

**`opening_prices`** — 固定時刻的開盤價

| 欄位 | 型別 | 說明 |
|---|---|---|
| `name` | varchar(64) | `midnight_open`、`daily_open`… |
| `candle_time` | timestamptz | 那個時刻開盤的 K 線 |
| `price` | numeric | 該 K 線的開盤價 |

### 3.14 分析結果：價格區域

`fair_value_gaps`（FVG 與 Inverse FVG）與 `order_blocks`（Order Block 與 Breaker Block）欄位相同，
以 `kind` 區分。這類結果有生命週期，所以在分析結束時才寫入，存的是**最後的狀態**加上每次狀態變化的時間。

| 欄位 | 型別 | 說明 |
|---|---|---|
| `zone_id` | int | 引擎在這次分析內給的編號（四種區域共用）；`(run_id, zone_id)` 唯一 |
| `kind` | varchar(16) | `fvg` / `inverse_fvg`；`order_block` / `breaker` |
| `direction` | varchar(8) | |
| `top` / `bottom` | numeric | 檢查約束 `top > bottom` |
| `invalidation_price` | numeric | 越過就失效：多方區域是下緣，空方區域是上緣 |
| `candle_time` | timestamptz | FVG 中間那根 / Order Block 那根 K 線；反轉產生的區域沿用原區域的 |
| `status` | varchar(16) | **分析結束時**的狀態：`active` / `mitigated` / `invalidated` / `expired` |
| `fill_ratio` | float | 分析結束時的最大深入比例。**沒有對應的時間欄位** |
| `mitigated_at` / `filled_at` / `invalidated_at` / `expired_at` | timestamptz, NULL | 各個狀態變化的時間 |
| `origin_zone_id` | int, NULL | Inverse FVG / Breaker 的來源區域（同一次分析內的 `zone_id`） |
| `with_displacement` | bool, NULL | 見 SMC_RULES.md；反轉產生的區域為 NULL |

`order_blocks` 另有 `scope`、`break_kind`（`bos` / `choch`）、`with_fvg`。

**過去某個時刻 T 的狀態不讀 `status`，而是由時間欄位重建**：`confirmed_at > T` 時不存在；
否則依序檢查 `invalidated_at`、`expired_at`、`mitigated_at` 是否 ≤ T。
重建的邏輯只有一份（`app/modules/smc/types.py` 的 `zone_status_at`），引擎與 API 共用。
`fill_ratio` 無法重建，所以不可以用在任何「過去時刻」的計算裡。

### 3.15 分析結果：流動性價位

**`liquidity_zones`** — 同樣在分析結束時寫入最後的狀態。

| 欄位 | 型別 | 說明 |
|---|---|---|
| `level_id` | int | 引擎在這次分析內給的編號；`(run_id, level_id)` 唯一 |
| `side` | varchar(16) | `buy_side` / `sell_side` |
| `kind` | varchar(16) | `swing` / `equal` / `previous_day` / `previous_week` / `previous_month` / `session` |
| `price` | numeric | 越過這個價位才算取走流動性 |
| `upper` / `lower` | numeric | 價位的範圍（Equal Highs / Lows 有寬度）；檢查約束 `upper >= lower` |
| `candle_time` | timestamptz | Swing 價位：該 Swing 所在的 K 線。Equal 價位：其中最早的那個 Swing。日 / 週 / 月與時段的價位：那段期間的開始時間 |
| `label` | varchar(64) | `HH`、`EQH×2`、`PDH`、`asia_high`… |
| `touches` | int | 組成這個價位的 Swing 個數 |
| `scope` | varchar(8), NULL | Swing 形成的價位才有 |
| `status` | varchar(8) | **分析結束時**的狀態：`intact` / `raided` / `swept` |
| `raided_at` / `swept_at` | timestamptz, NULL | 過去某個時刻的狀態由這兩個欄位重建（`liquidity_status_at`） |

`confirmed_at` 是價位成立的時間：Swing 與 Equal 價位是 Swing 確認的時間，日 / 週 / 月與時段的價位是那段期間結束的時間。

### 3.16 `feature_datasets`

一個有名字的訓練資料集。內容在它的各個版本裡（`dataset_versions`）。

| 欄位 | 型別 | 約束 | 說明 |
|---|---|---|---|
| `id` | uuid | PK | |
| `name` | varchar(64) | NOT NULL, UNIQUE | 英數字開頭，可含底線、點、連字號 |
| `description` | text | NULL | |
| `created_by` | varchar(64) | NOT NULL | |
| `created_at` | timestamptz | NOT NULL, default `now()` | |

以同一個名稱再次建置時不會建立第二筆，而是在同一個資料集底下新增一個版本
（`INSERT … ON CONFLICT DO NOTHING` 之後鎖定該列，兩個請求同時進來也不會重複或撞版本號）。

### 3.17 `dataset_versions`

資料集的一次建置。**內容建好之後不再更動**；要換設定就建立新的版本。
每個版本記錄「怎麼建的」（配方、各模組的版本）、「用了哪些資料」（範圍、根數、雜湊）與「建出了什麼」（筆數、內容雜湊、統計、品質檢查）。

| 欄位 | 型別 | 約束 | 說明 |
|---|---|---|---|
| `id` | uuid | PK | |
| `dataset_id` | uuid | NOT NULL, FK（CASCADE） | |
| `version` | int | NOT NULL | 同一個資料集內從 1 遞增；`(dataset_id, version)` 唯一 |
| `status` | varchar(16) | NOT NULL, default `pending` | `pending` → `running` → `succeeded` / `failed`，與 `analysis_runs` 相同 |
| `recipe` | jsonb | NOT NULL | 完整的建置配方：商品、範圍、每一份 Setup 定義的完整內容、每個時間框架的規則設定、標籤 / 切分 / 市場狀態 / 篩選的參數、各模組的版本。建置時由這裡還原配方，並核對它的識別碼與 `recipe_fingerprint` 相同 |
| `recipe_fingerprint` | varchar(64) | NOT NULL | 配方的雜湊（16 個十六進位字元） |
| `rule_version` / `setup_version` / `feature_version` / `label_version` / `dataset_version` | varchar(16) | NOT NULL | 建立版本當時各模組的版本。配方的識別碼包含這些版本，執行時以目前程式的版本重新計算；程式的版本已經不同時識別碼不符，拒絕建置 |
| `exchange` | varchar(32) | NOT NULL | |
| `symbols` | jsonb | NOT NULL | 商品代號的清單 |
| `range_start` / `range_end` | timestamptz | NOT NULL | 只收成立時間落在 `[start, end)` 的 Setup；檢查約束 `range_end > range_start` |
| `source_data` | jsonb | NULL | 建置完成後填入：實際讀取的範圍、每個商品每個時間框架的根數 / 起訖 / 缺漏 / 雜湊、資金費率的筆數與起訖、規則引擎處理的根數 |
| `source_data_version` | varchar(64) | NULL | 所有輸入資料（K 線與資金費率）的 SHA-256。資料有任何不同，這個值就不同 |
| `content_checksum` | varchar(64) | NULL | 所有樣本內容的 SHA-256（Setup、時段、市場狀態、特徵、標籤、切分去向、權重） |
| `setup_count` / `sample_count` | int | NOT NULL, default 0 | 全部的 Setup 數 / 其中有效（有特徵與標籤）的筆數 |
| `statistics` | jsonb | NULL | 統計（見 API_REFERENCE.md） |
| `quality` | jsonb | NULL | 品質檢查的每一項（名稱、結果、說明） |
| `quality_status` | varchar(8) | NULL | `pass` / `warn` / `fail`：最嚴重的那一項 |
| `attempts` | int | NOT NULL, default 0 | 執行次數 |
| `error_message` | text | NULL | 失敗原因；規則與 `analysis_runs` 相同（非預期的例外只留類別名稱） |
| `task_id` | varchar(64) | NULL | Celery task ID |
| `requested_by` | varchar(64) | NOT NULL | |
| `created_at` / `started_at` / `finished_at` | timestamptz | | |

索引：`ix_dataset_versions_status_created (status, created_at)`。

**寫入方式**與 `analysis_runs` 相同（共用 `services/job_runner.py`）：先把狀態改成 `running` 並 commit，
然後在**單一交易**內寫入全部的 Setup、特徵、標籤與完成狀態；中途失敗時全部 rollback，只留下 `failed` 與原因。
執行期間持有以版本 ID 為鍵的 advisory lock。失敗的版本可以重新建置（重新計算，不沿用上一次的任何結果）。

### 3.18 `detected_setups`

資料集版本裡的一個 Setup。**包含條件不符的**（`rejected`、`excluded`），方便檢查「型態出現了，為什麼不算」。

除了 `invalidated_at` / `invalidation_reason`，所有欄位都是 `detected_at` 當下已經知道的事。

| 欄位 | 型別 | 約束 | 說明 |
|---|---|---|---|
| `id` | bigint | PK | |
| `dataset_version_id` | uuid | NOT NULL, FK（CASCADE） | |
| `setup_id` | varchar(32) | NOT NULL | 由定義、商品與型態的錨點決定的識別碼，同樣的輸入永遠相同；`(dataset_version_id, setup_id)` 唯一 |
| `symbol_id` | int | NOT NULL, FK（RESTRICT） | |
| `timeframe` | varchar(8) | NOT NULL | Setup 成立所在的時間框架 |
| `definition` / `definition_version` | varchar(64) / varchar(32) | NOT NULL | 找出它的定義，與定義內容的識別碼 |
| `model` | varchar(64) | NOT NULL | 進場模型 |
| `direction` | varchar(8) | NOT NULL | `long` / `short` |
| `status` | varchar(16) | NOT NULL | `valid` / `rejected` / `excluded` |
| `detected_at` | timestamptz | NOT NULL | 成立的時刻：完成型態那根 K 線的收盤時間 |
| `expires_at` | timestamptz | NOT NULL | 到這個時刻還沒成交就取消；檢查約束 `expires_at > detected_at` |
| `invalidated_at` / `invalidation_reason` | timestamptz / varchar(64) | NULL | ⚠ 成立**之後**才發生：成交之前提前失效的時刻與原因 |
| `entry_low` / `entry_high` | numeric | NOT NULL | 進場區域；檢查約束 `entry_high >= entry_low` |
| `entry_price` / `stop_loss` / `take_profit` | numeric | NOT NULL | 交易計畫 |
| `reference_price` | numeric | NOT NULL | 成立當下的價格（完成型態那根 K 線的收盤價） |
| `risk_reward` | float | NOT NULL | |
| `htf_bias` | varchar(16) | NULL | 成立當下大週期的方向 |
| `sessions` | jsonb | NOT NULL | 成立當下正在進行的時段 |
| `trend_regime` / `volatility_regime` | varchar(24) | NULL | 成立當下的市場狀態；歷史資料不夠時為 NULL |
| `efficiency_ratio` / `volatility_ratio` | float | NULL | 市場狀態分類所依據的數值 |
| `conditions` | jsonb | NOT NULL | 每個條件當下成立與否 |
| `failed_required` / `hit_exclusions` / `optional_met` | jsonb | NOT NULL | 沒通過的必要條件、碰到的排除條件、成立的加分條件 |
| `evidence` | jsonb | NOT NULL | 構成這個 Setup 的結構事件（時間、價位）與交易計畫的依據 |

索引：`ix_detected_setups_version_detected (dataset_version_id, detected_at)`、
`ix_detected_setups_version_symbol (dataset_version_id, symbol_id, timeframe, detected_at)`（圖表查詢）。

### 3.19 `feature_records`

有效的 Setup 在成立當下的特徵（Feature Store 的紀錄）。一個 Setup 最多一筆（`setup_ref` 唯一）。

| 欄位 | 型別 | 約束 | 說明 |
|---|---|---|---|
| `id` | bigint | PK | |
| `dataset_version_id` | uuid | NOT NULL, FK（CASCADE） | |
| `setup_ref` | bigint | NOT NULL, FK → `detected_setups.id`（CASCADE）, UNIQUE | |
| `symbol_id` | int | NOT NULL, FK（RESTRICT） | |
| `timeframe` | varchar(8) | NOT NULL | |
| `timestamp` | timestamptz | NOT NULL | 特徵的時刻（= Setup 的 `detected_at`） |
| `feature_version` | varchar(16) | NOT NULL | 特徵的程式版本 |
| `source_data_version` | varchar(64) | NOT NULL | 輸入資料的雜湊（與所屬版本的相同） |
| `values` | jsonb | NOT NULL | 特徵名稱 → 數值；當下不知道的是 `null`。清單見 FEATURE_ENGINEERING.md |

索引：`ix_feature_records_version_time (dataset_version_id, timestamp)`。

特徵存成 JSONB 而不是一個特徵一個欄位：特徵的集合隨 Setup 定義而不同（每個定義有自己的條件特徵），
也會隨 `feature_version` 改變。匯出時才展開成欄位。

### 3.20 `labels`

有效的 Setup 的結果（Triple Barrier）、切分去向與樣本權重。一個 Setup 最多一筆（`setup_ref` 唯一）。
**這是唯一使用 `detected_at` 之後資料的資料表。**

| 欄位 | 型別 | 約束 | 說明 |
|---|---|---|---|
| `id` | bigint | PK | |
| `dataset_version_id` | uuid | NOT NULL, FK（CASCADE） | |
| `setup_ref` | bigint | NOT NULL, FK → `detected_setups.id`（CASCADE）, UNIQUE | |
| `label_version` | varchar(16) | NOT NULL | 標籤規則的版本 |
| `outcome` | varchar(16) | NOT NULL | `tp_first` / `sl_first` / `time_expired` / `cancelled` / `invalid_setup` / `incomplete` |
| `is_win` | bool | NULL | `tp_first` → true；`sl_first`、`time_expired` → false；其餘 NULL |
| `entry_time` / `exit_time` | timestamptz | NULL | |
| `exit_price` | numeric | NULL | |
| `realized_r` / `realized_r_net` | float | NULL | 以初始風險為單位的損益：未扣成本 / 已扣成本 |
| `mfe_r` / `mae_r` | float | NULL | 最大有利 / 不利幅度 |
| `bars_to_entry` / `bars_held` | int | NULL | |
| `seconds_to_exit` | float | NULL | |
| `label_end_time` | timestamptz | NULL | 結果變成已知的時刻；切分用它避免洩漏 |
| `resolution` | varchar(32) | NOT NULL | 結果是依據什麼判定的 |
| `notes` | jsonb | NOT NULL | 保守假設、跳空、資料缺漏等說明 |
| `split` | varchar(16) | NULL | `train` / `validation` / `test` / `purged`；NULL 表示沒有參加切分 |
| `purge_reason` | text | NULL | 被剔除的原因 |
| `sample_weight` | float | NULL | 平均唯一性（0 到 1）；只有成交過的樣本才有 |

索引：`ix_labels_version_split (dataset_version_id, split)`、`ix_labels_version_outcome (dataset_version_id, outcome)`。

各欄位的定義見 LABEL_GENERATION.md。

### 3.21 `training_jobs`

一次訓練的請求與執行狀態。用哪個資料集版本、哪一份設定都在建立時定下來，之後不再更動。

| 欄位 | 型別 | 約束 | 說明 |
|---|---|---|---|
| `id` | uuid | PK | |
| `status` | varchar(16) | NOT NULL, default `pending` | `pending` → `running` → `succeeded` / `failed`，與 `dataset_versions` 相同 |
| `dataset_version_id` | uuid | NOT NULL, FK（RESTRICT） | 用來訓練的資料集版本。有訓練工作參照的版本不能刪除 |
| `name` | varchar(64) | NOT NULL | 模型的名稱；同名的模型依登錄的先後編號 |
| `task` / `algorithm` | varchar(16) / varchar(32) | NOT NULL | `classification` / `regression`；演算法名稱 |
| `spec` | jsonb | NOT NULL | 完整的訓練設定（含補上的預設值）。執行時由這裡還原設定，並核對它的識別碼與 `spec_fingerprint` 相同 |
| `spec_fingerprint` | varchar(64) | NOT NULL | 設定的雜湊（16 個十六進位字元） |
| `training_version` | varchar(16) | NOT NULL | 建立當時訓練流程的版本 |
| `stage` | varchar(16) | NULL | 執行到哪一步：`loading` / `training` / `explaining` / `saving`。失敗時是失敗當下的那一步 |
| `attempts` | int | NOT NULL, default 0 | 執行次數 |
| `error_message` | text | NULL | 失敗原因；規則與 `analysis_runs` 相同（非預期的例外只留類別名稱） |
| `task_id` | varchar(64) | NULL | Celery task ID |
| `requested_by` | varchar(64) | NOT NULL | |
| `created_at` / `started_at` / `finished_at` | timestamptz | | |

索引：`ix_training_jobs_status_created (status, created_at)`、`ix_training_jobs_dataset_version (dataset_version_id)`。

**寫入方式**與 `dataset_versions` 相同（共用 `services/job_runner.py`）：每進入一個階段就 commit 階段名稱
（那個時刻還沒有寫入任何結果）；模型、模型檔、各段指標、預測與「工作成功」在**同一個交易**內寫入。
中途失敗時全部 rollback，只留下 `failed`、失敗當下的階段與原因。

### 3.22 `model_registry`

訓練成功後登錄的模型。**除了「是否使用中」與 MLflow 的紀錄之外，內容登錄之後不再更動。**

| 欄位 | 型別 | 約束 | 說明 |
|---|---|---|---|
| `id` | uuid | PK | |
| `training_job_id` | uuid | NOT NULL, FK（RESTRICT）, UNIQUE | 產生它的訓練工作；一個工作最多一個模型 |
| `dataset_version_id` | uuid | NOT NULL, FK（RESTRICT） | 訓練用的資料集版本。有模型參照的版本不能刪除 |
| `name` / `version` | varchar(64) / int | NOT NULL | `(name, version)` 唯一；`version` 從 1 遞增（檢查約束 `version >= 1`），登錄時在交易內以 advisory lock 取號 |
| `task` / `algorithm` | varchar | NOT NULL | |
| `spec` / `spec_fingerprint` / `training_version` | jsonb / varchar | NOT NULL | 怎麼訓練的 |
| `feature_version` | varchar(16) | NOT NULL | 特徵規則的版本 |
| `dataset_versions` | jsonb | NOT NULL | 訓練當下資料集版本的各模組版本（`rule`、`setup`、`feature`、`label`、`dataset`） |
| `dataset_checksum` | varchar(64) | NOT NULL | 訓練當下資料集版本的內容檢查碼（複製一份，之後可以核對資料集有沒有被動過） |
| `feature_names` | jsonb | NOT NULL | 模型輸入的欄位，順序就是特徵矩陣的欄位順序 |
| `library_versions` | jsonb | NOT NULL | 訓練時的 Python 與套件版本 |
| `artifact_checksum` / `artifact_size` | varchar(64) / int | NOT NULL | 模型檔的 SHA-256 與位元組數（檢查約束 `artifact_size >= 0`） |
| `report` | jsonb | NOT NULL | 評估報告裡不分切分的部分：樣本數、基準、校準、排序結果、警告、註記、結論。各段的指標在 `model_evaluations` |
| `explanation` | jsonb | NOT NULL | 模型在測試集上依據哪些特徵（SHAP）；解釋失敗時是 `{"available": false, "reason": ...}` |
| `gates` | jsonb | NOT NULL | **登錄當下**啟用檢查的結果；啟用時會重新檢查，不使用這一份 |
| `beats_baseline` / `summary` | bool / text | NOT NULL | 測試集上是否明確比基準好，以及結論的文字 |
| `is_active` | bool | NOT NULL, default false | 是否使用中。只能由管理員透過 API 改變 |
| `activated_at` / `activated_by` / `deactivated_at` | timestamptz / varchar(64) | NULL | |
| `mlflow_run_id` | varchar(64) | NULL | MLflow 上的 run；沒有設定 MLflow 或記錄失敗時是 NULL |
| `tracking_error` | text | NULL | 記錄到 MLflow 失敗的原因（只有錯誤的類型；詳細內容在 worker 日誌） |
| `created_by` / `created_at` | | NOT NULL | |

索引：`ix_model_registry_task_created (task, created_at)`、`ix_model_registry_dataset_version (dataset_version_id)`、
部分唯一索引 `uq_model_registry_active_task (task) WHERE is_active`——**每一種 task 同時最多一個使用中的模型**，
由資料庫保證，不只靠應用程式檢查。

### 3.23 `model_artifacts`

模型檔本身（joblib）。另外放一張表，查詢模型清單時不會把檔案讀出來。

| 欄位 | 型別 | 約束 | 說明 |
|---|---|---|---|
| `model_id` | uuid | PK, FK → `model_registry.id`（CASCADE） | |
| `content` | bytea | NOT NULL | 模型檔的內容，上限 64 MB（應用程式檢查） |

只由訓練 worker 寫入。載入前要核對 `model_registry.artifact_checksum` 與 `library_versions`
（信任邊界見 ML_TRAINING.md 第 11 節）。

### 3.24 `model_evaluations`

模型在一段資料上的指標，同時包含基準在同一段上的指標與兩者的比較。每個模型三筆（`train`、`validation`、`test`）。

| 欄位 | 型別 | 約束 | 說明 |
|---|---|---|---|
| `id` | bigint | PK | |
| `model_id` | uuid | NOT NULL, FK（CASCADE） | `(model_id, split)` 唯一 |
| `split` | varchar(16) | NOT NULL | `train` / `validation` / `test` |
| `sample_count` | int | NOT NULL | 這一段有成交的樣本數（檢查約束 `>= 0`） |
| `metrics` | jsonb | NOT NULL | 分類：`uncalibrated`、`calibrated`、`baseline`、`comparison`；迴歸：每個目標的 `model`、`baseline`、`comparison` |

### 3.25 `prediction_records`

模型對資料集裡每一筆**有成交**的 Setup 的預測，連回 `detected_setups`（再由它連到當時的特徵與標籤）。

| 欄位 | 型別 | 約束 | 說明 |
|---|---|---|---|
| `id` | bigint | PK | |
| `model_id` | uuid | NOT NULL, FK（CASCADE） | `(model_id, setup_ref)` 唯一 |
| `setup_ref` | bigint | NOT NULL, FK → `detected_setups.id`（CASCADE） | |
| `split` | varchar(16) | NOT NULL | 這筆樣本在訓練時的角色。**訓練集的預測是模型看過答案之後的輸出**；只有 `test` 可以當作模型沒看過的資料上的表現 |
| `setup_score` | float | NOT NULL | 排序用的分數：分類是校準後的停利機率，Expected R 是預測的淨 R |
| `probability_tp` / `probability_sl` / `probability_timeout` | float | NULL | 校準後的機率（分類才有） |
| `risk_score` / `confidence` | float | NULL | 停損的機率、1 − 正規化的熵（分類才有） |
| `expected_r` / `expected_mfe_r` / `expected_mae_r` / `expected_bars_held` | float | NULL | 預測的淨 R、MFE、MAE、持有 K 線數（Expected R 才有） |
| `contributions` | jsonb | NULL | 這筆預測貢獻最大的 5 個特徵（只有測試集裡被解釋到的樣本才有） |

索引：`ix_prediction_records_model_split_score (model_id, split, setup_score)`。

預測只用 Setup 成立當下的特徵；實際的結果在 `labels`，查詢時才併在一起對照，不存在這張表裡。

### 3.26 `backtest_jobs`

一次回測：一份設定加上資料庫裡已收盤的 K 線。概念見 [BACKTESTING.md](../backtesting/BACKTESTING.md)。

回測的五張表裡，**價格、數量與金額一律用 `double precision`（float）而不是 `NUMERIC`**：
回測的結果是浮點運算的產物，要能位元完全相同地讀回來，`checksum` 才驗證得了可重現性。
這是第 1 節「價格 / 數量用 NUMERIC」的例外；市場資料本身仍然是 NUMERIC。

| 欄位 | 型別 | 約束 | 說明 |
|---|---|---|---|
| `id` | uuid | PK | |
| `status` | varchar(16) | NOT NULL，預設 `pending` | `pending` / `running` / `succeeded` / `failed` |
| `name` | varchar(64) | NOT NULL | 方便辨識的名稱，可以重複 |
| `spec` | jsonb | NOT NULL | 完整的回測設定（含補上的預設值與當時各模組的版本） |
| `spec_fingerprint` | varchar(64) | NOT NULL | 設定的雜湊 |
| `backtest_version` | varchar(16) | NOT NULL | 回測引擎的版本 |
| `exchange` | varchar(32) | NOT NULL | |
| `symbols` | jsonb | NOT NULL | 商品清單 |
| `range_start` / `range_end` | timestamptz | NOT NULL | 回測的範圍 |
| `stage` | varchar(16) | NULL | `loading` / `detecting` / `simulating` / `saving` |
| `source_data` | jsonb | NULL | 實際使用的市場資料摘要（成功之後才有） |
| `source_data_version` | varchar(64) | NULL | 市場資料的雜湊 |
| `warnings` | jsonb | NULL | 對市場資料的提醒 |
| `attempts` | int | NOT NULL，預設 0 | 執行過幾次 |
| `error_message` | text | NULL | 失敗的原因（可以直接給使用者看的文字） |
| `task_id` | varchar(64) | NULL | 佇列裡的工作編號 |
| `requested_by` | varchar(64) | NOT NULL | |
| `created_at` / `started_at` / `finished_at` | timestamptz | | |

索引：`ix_backtest_jobs_status_created (status, created_at)`。

### 3.27 `backtest_results`

一個策略在一次回測裡的結果：純規則的基準（`variant = rule`），或加上一個模型的門檻
（`variant = ai:<model_id>`）或一份 LLM 審查（`variant = llm:<review_set_id>`）。結果與工作的「成功」在同一個交易裡寫入，失敗的回測沒有任何結果。

| 欄位 | 型別 | 約束 | 說明 |
|---|---|---|---|
| `id` | uuid | PK | |
| `job_id` | uuid | NOT NULL, FK → `backtest_jobs.id`（CASCADE） | `(job_id, variant)` 與 `(job_id, position)` 各自唯一 |
| `variant` | varchar(64) | NOT NULL | |
| `label` | varchar(128) | NOT NULL | 顯示用的名稱 |
| `position` | int | NOT NULL | 顯示的順序；基準是 0 |
| `is_baseline` | bool | NOT NULL | |
| `model_id` | uuid | NULL, FK → `model_registry.id`（**RESTRICT**） | 回測用過的模型不可以刪除：結果的來源必須查得到 |
| `threshold` | float | NULL | 模型分數的下限 |
| `review_set_id` | uuid | NULL, FK → `llm_review_sets.id`（**RESTRICT**） | 0008 新增；回測重播過的審查不可以刪除 |
| `trade_count` | int | NOT NULL, ≥ 0 | |
| `net_profit` / `total_return_pct` / `max_drawdown_pct` | float | NOT NULL | 都已扣除成本 |
| `win_rate` / `profit_factor` / `average_r` / `sharpe` | float | NULL | 算不出來時是 NULL |
| `verdict` | varchar(32) | NULL | 與基準相比的結論（只根據樣本外）；基準是 NULL |
| `out_of_sample_from` | timestamptz | NULL | 模型看過的期間的結尾：這個時刻之後成立的 Setup，模型在訓練時沒有看過。開頭（`in_sample_from`）記在 `comparison` 裡 |
| `in_sample_trades` | int | NULL | 這個策略的交易裡，Setup 成立在模型看過的期間的筆數 |
| `metrics` | jsonb | NOT NULL | 完整的績效報告 |
| `comparison` | jsonb | NULL | 與基準的比較；基準是 NULL |
| `checksum` | varchar(64) | NOT NULL | 每一筆成交與每一個權益點的雜湊 |
| `created_at` | timestamptz | NOT NULL | |

CHECK：`is_baseline = (model_id IS NULL AND review_set_id IS NULL)`、模型與審查最多一個、`is_baseline = (verdict IS NULL)`、
`in_sample_trades BETWEEN 0 AND trade_count`、`trade_count >= 0`。

### 3.28 `backtest_trades`

逐筆交易，依出場的先後編號。每一筆都連得回它的 Setup（`setup_id`）、進場當下規則引擎的輸出
（`setup`）、模型的分數（`scores`）與每一次成交（`fills`）。

| 欄位 | 型別 | 約束 | 說明 |
|---|---|---|---|
| `id` | bigint | PK | |
| `result_id` | uuid | NOT NULL, FK → `backtest_results.id`（CASCADE） | `(result_id, sequence)` 唯一 |
| `sequence` | int | NOT NULL | 從 1 開始 |
| `setup_id` | varchar(32) | NOT NULL | Setup 的識別碼（由定義、商品、時間框架、方向與型態的錨點算出來的雜湊）：同一個 Setup 在資料集與回測裡是同一個值 |
| `symbol` | varchar(64) | NOT NULL | |
| `definition` / `model` | varchar(64) | NOT NULL | Setup 定義的名稱、進場模型 |
| `timeframe` / `direction` | varchar(8) | NOT NULL | |
| `detected_at` / `entry_time` / `exit_time` | timestamptz | NOT NULL | Setup 成立、進場成交、最後一次出場 |
| `entry_price` / `exit_price` | float | NOT NULL | 實際的成交價（出場是依張數加權的平均） |
| `contracts` / `notional` | float | NOT NULL | 張數（> 0）、以進場價計算的名目價值 |
| `stop_loss` / `take_profit` | float | NOT NULL | 進場時的停損與停利 |
| `initial_risk` | float | NOT NULL, > 0 | 1R 的金額 |
| `gross_pnl` / `fees` / `slippage_cost` / `funding` / `net_pnl` | float | NOT NULL | `net_pnl = gross_pnl − fees − slippage_cost − funding` |
| `r_gross` / `r_net` | float | NOT NULL | |
| `exit_reason` | varchar(24) | NOT NULL | |
| `sessions` | jsonb | NOT NULL | Setup 成立時所在的交易時段 |
| `trend` / `volatility` | varchar(24) | NULL | Setup 成立時的市場狀態 |
| `scores` | jsonb | NOT NULL | 模型名稱 → 分數 |
| `setup` | jsonb | NOT NULL | Setup 成立當下規則引擎的輸出。不含之後才知道的失效資訊 |
| `fills` | jsonb | NOT NULL | 每一次成交 |
| `notes` | jsonb | NOT NULL | 撮合時的註記 |

索引：`ix_backtest_trades_result_entry (result_id, entry_time)`。
CHECK：`contracts > 0`、`initial_risk > 0`、`exit_time >= entry_time`、`entry_time > detected_at`
（一張單不可能在 Setup 成立之前或當下成交）。

### 3.29 `backtest_equity_curves`

權益曲線，壓縮到最多約 2,000 個點。每一筆代表一段時間。

| 欄位 | 型別 | 約束 | 說明 |
|---|---|---|---|
| `id` | bigint | PK | |
| `result_id` | uuid | NOT NULL, FK（CASCADE） | `(result_id, time)` 唯一 |
| `time` | timestamptz | NOT NULL | 這一段結束的時間 |
| `balance` | float | NOT NULL | 已實現的餘額 |
| `equity` | float | NOT NULL | 餘額加未實現損益：這一段最後的值 |
| `equity_low` | float | NOT NULL | 這一段之內最低的權益 |
| `drawdown_pct` | float | NOT NULL | 這一段之內最深的回撤 |

### 3.30 `backtest_metrics`

分組績效：整體（`overall` / `all`），以及依方向、商品、Setup 定義、時段、趨勢、波動、月份、
出場原因分組。

| 欄位 | 型別 | 約束 | 說明 |
|---|---|---|---|
| `id` | bigint | PK | |
| `result_id` | uuid | NOT NULL, FK（CASCADE） | `(result_id, dimension, key)` 唯一 |
| `dimension` | varchar(24) | NOT NULL | |
| `key` | varchar(64) | NOT NULL | |
| `trades` / `wins` / `losses` | int | NOT NULL | `trades >= 0` |
| `win_rate` / `win_rate_low` / `win_rate_high` | float | NULL | 勝率與 95% Wilson 區間 |
| `net_profit` / `gross_profit_before_costs` / `fees` / `slippage` / `funding` / `total_r` | float | NOT NULL | |
| `profit_factor` / `expectancy` / `average_r` / `average_r_before_costs` / `average_win_r` / `average_loss_r` / `average_holding_seconds` | float | NULL | 算不出來時是 NULL |
| `is_small_sample` | bool | NOT NULL | 不到 30 筆 |

### 3.31 `trading_strategies`

模擬交易的策略，以名稱識別（就是模擬交易的名稱）。實際的內容在它的版本裡。
概念見 [PAPER_TRADING.md](../backtesting/PAPER_TRADING.md)。

模擬交易的八張表與回測一樣，**價格、數量與金額用 `double precision`**：它們是同一個引擎的浮點運算結果，
要能位元完全相同地讀回來，`history_checksum` 才驗證得了「歷史沒有變」。

| 欄位 | 型別 | 約束 | 說明 |
|---|---|---|---|
| `id` | uuid | PK | |
| `name` | varchar(64) | NOT NULL，唯一（`uq_trading_strategies_name`） | |
| `created_by` | varchar(64) | NOT NULL | |
| `created_at` | timestamptz | NOT NULL | |

### 3.32 `strategy_versions`

策略的一個版本：完整的設定。**建立之後不再更動**；同一個策略的設定不同就是新的版本，
設定完全相同（`fingerprint` 相同）就沿用既有的版本。

| 欄位 | 型別 | 約束 | 說明 |
|---|---|---|---|
| `id` | uuid | PK | |
| `strategy_id` | uuid | NOT NULL, FK → `trading_strategies.id`（RESTRICT） | `(strategy_id, version)` 與 `(strategy_id, fingerprint)` 各自唯一 |
| `version` | int | NOT NULL, ≥ 1 | 從 1 開始 |
| `spec` | jsonb | NOT NULL | 完整的策略設定（回測設定去掉時間範圍，含補上的預設值與當時各模組的版本）：商品、Setup 定義、規則設定、撮合與成本、部位管理、帳戶、風險限制、決策規則、模型與門檻 |
| `fingerprint` | varchar(64) | NOT NULL | 設定的雜湊 |
| `rule_version` / `setup_version` / `feature_version` / `engine_version` | varchar(16) | NOT NULL | 當時規則引擎、Setup 引擎、特徵、撮合引擎（與回測同一個）的版本 |
| `model_id` | uuid | NULL, FK → `model_registry.id`（**RESTRICT**） | 模擬交易用過的模型不可以刪除 |
| `threshold` | float | NULL | 模型分數的下限 |
| `created_by` | varchar(64) | NOT NULL | |
| `created_at` | timestamptz | NOT NULL | |

CHECK：`version >= 1`、`(model_id IS NULL) = (threshold IS NULL)`（有模型就一定有門檻）。

### 3.33 `trading_accounts`

一個模擬帳戶，就是一次模擬交易。

| 欄位 | 型別 | 約束 | 說明 |
|---|---|---|---|
| `id` | uuid | PK | API 裡的 `session_id` |
| `name` | varchar(64) | NOT NULL | 同名的帳戶同時只能有一個在進行中（由應用層檢查） |
| `mode` | varchar(8) | NOT NULL，預設 `paper` | **CHECK `mode = 'paper'`**：這個系統沒有實盤，資料庫不接受其他值 |
| `strategy_version_id` | uuid | NOT NULL, FK → `strategy_versions.id`（RESTRICT） | |
| `status` | varchar(16) | NOT NULL，預設 `running` | `running` / `stopping` / `stopped` / `failed` |
| `stop_reason` | varchar(16) | NULL | `requested` / `expired` / `depleted` |
| `exchange` | varchar(32) | NOT NULL | |
| `symbols` | jsonb | NOT NULL | 商品清單 |
| `execution_timeframe` | varchar(8) | NOT NULL | 撮合用的時間框架 |
| `initial_equity` | float | NOT NULL, > 0 | 起始資金 |
| `started_at` | timestamptz | NOT NULL | 從這一刻開始交易（啟動之後第一根撮合 K 線的開盤時間） |
| `expires_at` | timestamptz | NOT NULL, > `started_at` | 處理到這一刻就自動停止 |
| `as_of` | timestamptz | NULL | 已經處理到的時刻；還沒處理過任何一根時是 NULL |
| `waiting_for` | text | NULL | 已經該有、但還沒進資料庫的市場資料 |
| `balance` / `equity` | float | NOT NULL | `as_of` 那一刻的餘額與權益（已含成本） |
| `snapshot` | jsonb | NULL | 完整的帳戶快照：損益、當日損益、保證金、曝險、風險狀態 |
| `performance` | jsonb | NULL | 已經出場的交易的績效（與回測報告相同的算法） |
| `history_checksum` | varchar(64) | NULL | 到 `as_of` 為止所有紀錄的雜湊。下一次重算必須得到同一個值，否則帳戶變成 `failed` |
| `source_data` | jsonb | NULL | 最近一次重算實際讀了哪些市場資料 |
| `warnings` | jsonb | NULL | 對市場資料與模型的提醒 |
| `ticks` | int | NOT NULL，預設 0 | 處理過幾次 |
| `last_tick_at` / `last_advanced_at` | timestamptz | NULL | 最近一次處理、最近一次 `as_of` 往前推進的時間 |
| `consecutive_failures` | int | NOT NULL，預設 0 | 連續幾次處理失敗（重算或寫入出錯；行情來源暫時連不上不算）。成功一次就歸零；到上限時帳戶變成 `failed` |
| `error_message` | text | NULL | 最近一次的問題，或 `failed` 的原因（可以直接給使用者看的文字） |
| `requested_by` | varchar(64) | NOT NULL | |
| `stop_requested_by` / `stop_requested_at` | varchar(64) / timestamptz | NULL | 誰、何時要求停止 |
| `created_at` / `stopped_at` | timestamptz | | |

索引：`ix_trading_accounts_status_created (status, created_at)`。
CHECK：`mode = 'paper'`、`initial_equity > 0`、`expires_at > started_at`。

### 3.34 `trading_signals`

規則引擎提出的每一個 Setup，以及決策引擎對它的決定。**進場的、被拒絕的、因為帳戶狀態而沒有進場的都在裡面。**
寫下之後不再更動。

| 欄位 | 型別 | 約束 | 說明 |
|---|---|---|---|
| `id` | bigint | PK | |
| `account_id` | uuid | NOT NULL, FK → `trading_accounts.id`（CASCADE） | `(account_id, setup_id)` 唯一 |
| `setup_id` | varchar(32) | NOT NULL | Setup 的識別碼：同一個 Setup 在資料集、回測與模擬交易裡是同一個值 |
| `symbol` | varchar(64) | NOT NULL | |
| `definition` / `definition_version` / `model` | varchar | NOT NULL | Setup 定義的名稱與版本、進場模型 |
| `timeframe` / `direction` | varchar(8) | NOT NULL | |
| `setup_status` | varchar(16) | NOT NULL | 規則引擎的判定：`valid` / `rejected` / `excluded` |
| `detected_at` / `expires_at` | timestamptz | NOT NULL | Setup 成立、過期的時間 |
| `action` | varchar(8) | NOT NULL | `buy` / `sell` / `wait`（帳戶目前的狀態不允許）/ `reject`（這筆交易本身沒有通過檢查） |
| `reason` | varchar(64) | NULL | 沒有通過的那一項檢查；下單時是 NULL |
| `checks` | jsonb | NOT NULL | 依序做過的檢查（名稱、有沒有通過、說明） |
| `risk_checks` | jsonb | NOT NULL | 風險引擎的每一項限制（走到那一步才有） |
| `entry_price` / `stop_loss` / `take_profit` | float | NOT NULL | 決策當下的價位 |
| `contracts` / `notional` / `margin` / `risk_amount` / `risk_budget` | float | NULL | 算得出部位大小時才有 |
| `score` / `threshold` / `scored_by` | float / float / varchar(128) | NULL | 模型的分數、當時的門檻、模型的名稱與版本；策略沒有模型時都是 NULL。分數在 Setup 第一次出現時算一次，之後沿用 |
| `sessions` | jsonb | NOT NULL | 成立時所在的交易時段 |
| `trend` / `volatility` | varchar(24) | NULL | 成立時的市場狀態 |
| `setup` | jsonb | NOT NULL | 規則引擎的輸出（條件、依據的結構）：進場條件 |
| `features` | jsonb | NULL | 成立當下的特徵（模型看到的輸入）；規則引擎判定不成立的 Setup 沒有 |

索引：`ix_trading_signals_account_detected (account_id, detected_at)`。

### 3.35 `trading_orders`

一張模擬的進場單（連同成交之後要掛的停損與停利）。每一個核准的決策一張。

| 欄位 | 型別 | 約束 | 說明 |
|---|---|---|---|
| `id` | bigint | PK | |
| `account_id` | uuid | NOT NULL, FK（CASCADE） | `(account_id, setup_id)` 唯一 |
| `setup_id` | varchar(32) | NOT NULL | |
| `symbol` / `direction` | varchar | NOT NULL | |
| `order_type` | varchar(8) | NOT NULL | `limit` / `market` / `stop` |
| `price` | float | NOT NULL | 限價單的掛單價、觸價單的觸發價；市價單是下單當下的價格 |
| `stop_loss` / `take_profit` | float | NOT NULL | |
| `contracts` | float | NOT NULL, > 0 | |
| `risk_amount` | float | NOT NULL | |
| `submitted_at` / `deadline` | timestamptz | NOT NULL | 下單的時間；只有在 `deadline` 之前（含）收盤的 K 線可以成交 |
| `status` | varchar(24) | NOT NULL | `pending`，或它的結局：`filled` / `partially_filled` / `expired` / `invalidated` / `risk_limit` / `target_before_entry` / `stop_before_entry` / `price_moved` / `insufficient_margin` / `session_end`（模擬交易停止時取消） |
| `closed_at` | timestamptz | NULL | 有結局的時間 |

索引：`ix_trading_orders_account_submitted (account_id, submitted_at)`。
CHECK：`contracts > 0`、`(status = 'pending') = (closed_at IS NULL)`。

### 3.36 `trading_positions`

成交之後的部位。還持有的（`open`）有市價與未實現損益；已經出場的（`closed`）有完整的損益拆分，
欄位的意義與 `backtest_trades` 相同。

| 欄位 | 型別 | 約束 | 說明 |
|---|---|---|---|
| `id` | bigint | PK | |
| `account_id` | uuid | NOT NULL, FK（CASCADE） | `(account_id, setup_id)` 唯一 |
| `setup_id` | varchar(32) | NOT NULL | |
| `symbol` / `definition` / `model` / `timeframe` / `direction` | varchar | NOT NULL | |
| `status` | varchar(8) | NOT NULL | `open` / `closed` |
| `sequence` | int | NULL | 依出場的先後編號，從 1 開始；還持有時是 NULL |
| `detected_at` / `entry_time` | timestamptz | NOT NULL | |
| `entry_price` | float | NOT NULL | 實際的進場成交價 |
| `initial_contracts` / `contracts` | float | NOT NULL | 進場的張數（> 0）、還沒出場的張數（已經出場的是 0） |
| `notional` | float | NOT NULL | 以進場成交價、進場的張數計算的名目價值 |
| `initial_stop_loss` / `stop_loss` / `take_profit` | float | NOT NULL | 最初的停損、目前的停損（保本或移動停損可能移動過）、停利 |
| `initial_risk` | float | NOT NULL | 1R 的金額 |
| `mark_price` / `unrealized_pnl` | float | NULL | 還持有時：最後一根撮合 K 線的收盤價與用它算的未實現損益（不含之後出場的成本） |
| `holding_deadline` | timestamptz | NULL | 持有到這個時刻還沒出場，就以當時的收盤價出場 |
| `fees` / `funding` | float | NOT NULL | 到目前為止的手續費與資金費率淨支出（還持有時也有） |
| `exit_time` / `exit_price` | timestamptz / float | NULL | 最後一次出場的時間、依張數加權的出場均價 |
| `gross_pnl` / `slippage_cost` / `net_pnl` / `r_gross` / `r_net` | float | NULL | 出場之後才有；`net_pnl = gross_pnl − fees − slippage_cost − funding` |
| `exit_reason` | varchar(24) | NULL | 最後一次出場的原因；`session_end` 是模擬交易停止時的強制平倉，不是策略自己的出場 |
| `sessions` / `scores` / `fills` / `notes` | jsonb | NOT NULL | 交易時段、模型名稱 → 進場決策當下的分數、每一次成交、撮合時的註記 |
| `trend` / `volatility` | varchar(24) | NULL | |

索引：`ix_trading_positions_account_status (account_id, status, entry_time)`。
CHECK：`status IN ('open', 'closed')`、`(status = 'closed') = (exit_time IS NOT NULL)`、
`(status = 'closed') = (sequence IS NOT NULL)`、`initial_contracts > 0`。

### 3.37 `trading_transactions`

每一筆讓餘額改變的事：一次成交，或一次資金費率結算。**`amount` 全部加起來就是「餘額 − 起始資金」。**

| 欄位 | 型別 | 約束 | 說明 |
|---|---|---|---|
| `id` | bigint | PK | |
| `account_id` | uuid | NOT NULL, FK（CASCADE） | `(account_id, sequence)` 唯一 |
| `sequence` | int | NOT NULL, ≥ 1 | 依時間先後編號 |
| `time` | timestamptz | NOT NULL | 那一根撮合 K 線的收盤時間（K 線之內的確切時刻不知道），或資金費率的結算時間 |
| `kind` | varchar(24) | NOT NULL | `entry`、出場的原因（`stop_loss` / `take_profit` / … / `session_end`），或 `funding` |
| `setup_id` / `symbol` | varchar | NOT NULL | 屬於哪一個部位 |
| `contracts` / `price` / `reference_price` / `is_taker` | float / float / float / bool | NULL | 成交才有：張數、實際成交價（已含滑價與點差）、沒有滑價與點差時的價格、是不是吃單 |
| `fee` | float | NOT NULL | |
| `rate` | float | NULL | 資金費率才有 |
| `amount` | float | NOT NULL | 餘額的變化：進場是 −手續費；出場是平掉的張數的價差 − 手續費；資金費率是 −支付的金額 |
| `note` | text | NULL | |

索引：`ix_trading_transactions_account_time (account_id, time)`。

### 3.38 `trading_equity_points`

每一個有撮合 K 線收盤的時刻的餘額與權益（不壓縮；API 回傳時才壓縮到最多約 2,000 個點）。

| 欄位 | 型別 | 約束 | 說明 |
|---|---|---|---|
| `id` | bigint | PK | |
| `account_id` | uuid | NOT NULL, FK（CASCADE） | `(account_id, time)` 唯一 |
| `time` | timestamptz | NOT NULL | |
| `balance` | float | NOT NULL | 已實現的餘額 |
| `equity` | float | NOT NULL | 餘額加未實現損益 |

---

### 3.39 V2：知識庫與 LLM 審查（migration 0008）

欄位的完整說明在 `app/models/knowledge.py` 與 `app/models/review.py`。

| 資料表 | 內容 | 重要約束 |
|---|---|---|
| `knowledge_sources` | 知識來源：版本、作者、授權、允許的用途、時間政策、清理時的發現、審核狀態 | `(slug, version)` 唯一；不是 `pending` 就一定有審核人 |
| `knowledge_chunks` | 切好的段落與原文行號 | `chunk_key`（`<slug>@<version>#<n>`）唯一；隨來源刪除 |
| `llm_review_sets` | 一份審查工作：回測設定與識別碼、供應商 / 模型 / effort、是否離線、知識截止日、上限、固定的版本、用量、估計費用 | |
| `agent_runs` | 一個 Setup 的審查：市場快照、經過的狀態、結論與原因 | `(review_set_id, setup_id)` 唯一；`outcome` 限四種 |
| `agent_steps` | 每個 Agent 的報告、錯誤、可見的對話（**不含模型的私有推理**）、用量 | `(run_id, position)` 唯一 |
| `tool_calls` | 每一次工具呼叫，包含被拒絕的 | `(run_id, sequence)` 唯一 |

降級到 0007 時，只要有任何回測結果引用審查就會停下來，不會默默刪除。

### 3.40 V2：交易記憶與反思（migration 0009）

欄位的完整說明在 `app/models/memory.py`。

| 資料表 | 內容 | 重要約束 |
|---|---|---|
| `memory_episodes` | 一個決策案例：當時的決定（`original`）、結果（`result`、`outcome`、`net_r`）、結果成為已知的時刻（`available_at`）、版本 | 來源是 `agent_run_id` 或 `account_id` 其中一個（FK **RESTRICT**），同一個來源只記一次；`available_at >= decision_at` |
| `memory_reflections` | 對一個案例的反思（背景工作）：供應商 / 模型、報告、可見的對話、工具呼叫、用量、人工審核 | 成功完成的才有 `review_status`；不是草稿就一定有審核人；案例不可以刪除（RESTRICT） |

被記住的審查與模擬帳戶因此不能再直接刪除。降級到 0008 時，有反思或審查案例就會停下來（模擬交易的案例可以重新產生）。

### 3.41 V2：LLM 評估（migration 0010）

| 資料表 | 內容 | 重要約束 |
|---|---|---|
| `llm_evaluations` | 一次行為題庫的評估（背景工作）：供應商 / 模型、流程、題庫與 prompt 的版本、每一題的成績與對話（`results`）、總結（`summary`）、用量 | `pipeline` 是已知的兩種；`repeats >= 1`。題庫、prompt 或工具變過就不能接著做 |

`llm_review_sets` 另外加上 `disabled_sources`（JSONB，預設 `[]`）：審查關掉的資料來源（`knowledge`、`memory`）。
降級到 0009 時，有評估或關掉來源的審查就會停下來：少了這個欄位，它們看起來會和完整的審查一樣。

### 3.42 V2：LLM 旁觀模擬交易（migration 0011）

旁觀沿用審查的資料表（`llm_review_sets`、`agent_runs`、`agent_steps`、`tool_calls`），只多一個欄位：
`llm_review_sets.account_id`（NULL，FK `trading_accounts` **RESTRICT**）；歷史範圍的審查是 NULL。

- `status` 是 `observing` / `stopped` / `failed`，不會是 `succeeded`，所以回測不能引用旁觀。
- partial unique index `uq_llm_review_sets_observing_account`：一個帳戶同時只有一份 `observing`。
- `started_at` 是旁觀開始的時刻：只判斷之後才成立的 Setup。沒有趕上的是 `agent_runs.reason = observation_missed`。
- 降級到 0010 時，有任何旁觀就會停下來。

### 3.43 V2：監控（migration 0012）

| 資料表 | 內容 | 重要約束 |
|---|---|---|
| `monitoring_checks` | 每一項檢查最近一次的結果與時刻（每項一列）；時刻太舊代表監控本身停了 | 主鍵是檢查的名稱 |
| `monitoring_alerts` | 一個問題從出現到恢復：`code`、對象、說明、嚴重程度、第一次與最後一次看到、恢復、誰看過、通知的時刻 | partial unique index `uq_monitoring_alerts_active`：同一個 `code` 與對象同時只有一筆還沒恢復的 |

對象以文字記錄（`subject_type`、`subject_id`），沒有外鍵：監控不可以擋住其他資料的刪除。
降級到 0011 會直接刪除這兩張表：進行中的警示下一次檢查會重新產生，已恢復的紀錄不會。

### 3.44 V2：策略研究（migration 0013）

| 資料表 | 內容 | 重要約束 |
|---|---|---|
| `research_experiments` | 事先登記的假設、條件、標準與版本（`plan`），以及結果與背景工作的狀態 | `digest` 唯一：相同的內容不能登記兩次 |
| `research_holdout_runs` | 封存資料的開封：當時凍結的候選條件與結論 | `data_key` 唯一：**一份封存資料只能打開一次** |

沒有外鍵；行情存在本機檔案，不在資料庫。降級到 0012 時，有任何研究紀錄就會停下來：
「試過幾次、打開過沒有」刪掉之後就無從得知。

### 3.45 V2：型態準度（migration 0014）

| 資料表 | 內容 | 重要約束 |
|---|---|---|
| `pattern_health_results` | 每週一種型態一列：最近兩年比隨機時刻好多少、區間、和當初的差是幾個標準誤、結論 | （`as_of`、`pattern`、`timeframe`、`policy_version`）唯一；寫入之後不改變 |

沒有外鍵。標準或基準改變時 `policy_version` 不同，舊的結果留著但不再顯示。

### 3.46 V2：LLM 研究草案（migration 0016）

| 資料表 | 內容 | 重要約束 |
|---|---|---|
| `research_proposals` | LLM 寫的草案、程式檢查的結果、審核的人與說明、登記時固定的標準（`registration`）、模型與 token 用量 | `review_status` 只能是 `draft`、`blocked`、`registered`、`rejected` |

沒有外鍵，也不會建立 `research_experiments`。降級到 0015 時，有任何草案就會停下來。

### 3.47 V2：模型的比較與替換（migration 0017）

| 資料表 | 內容 | 重要約束 |
|---|---|---|
| `model_challenges` | 新舊模型的一次比較：原本的模型、新模型、（重新訓練時）資料集版本與訓練工作、固定的標準、報告與結論 | （`champion_id`、`challenger_id`）唯一：同樣兩個模型只比一次 |
| `model_activations` | 每一次啟用、回復、停用：換上與換下的模型、依據哪一次比較、操作者；只新增不修改 | 回復一定有被換下的模型 |

外鍵都是 RESTRICT。降級到 0016 時，有任何紀錄就會停下來。

---

## 4. 資料保留政策

| 資料表 | 政策 |
|---|---|
| `exchanges`、`trading_symbols` | 永久保留；停用以 `is_active=false` 表示，不刪除（歷史資料仍需參照） |
| `audit_logs` | 永久保留 |
| `system_events` | 建議保留 180 天；清除機制會在 Phase 8（監控）一併實作，**目前尚未有自動清除** |
| `market_candles`、`funding_rates`、`open_interest` | 永久保留。這些是所有分析、資料集與回測可重現性的基礎，刪除會讓既有的資料集版本無法重建 |
| `order_book_snapshots` | 目前資料量很小（只有手動觸發；連續收集沒有實作），沒有訂定保留期限 |
| `data_sync_jobs`、`data_quality_reports` | 永久保留（資料來源的追溯紀錄）；**目前尚未有自動清除** |
| `analysis_runs` 與十張結果資料表 | 目前全部保留，**沒有刪除的 API，也沒有自動清除**。結果可以由 K 線與設定重新算出來，所以它們不是不可取代的資料。資料集不參照分析（建置時以同一份規則引擎重新計算）。刪除一筆 `analysis_runs` 會連帶刪除它的全部結果（CASCADE） |
| `feature_datasets`、`dataset_versions` 與 `detected_setups`、`feature_records`、`labels` | 目前全部保留，**沒有刪除的 API，也沒有自動清除**。內容可以由 K 線與配方重新算出來（`content_checksum` 可以驗證）。**有訓練工作或模型參照的版本不能刪除**（外鍵是 RESTRICT）；沒有被參照時，刪除一筆 `feature_datasets` 會連帶刪除它的所有版本與內容（CASCADE） |
| `backtest_jobs`、`backtest_results`、`backtest_trades`、`backtest_equity_curves`、`backtest_metrics` | 目前全部保留，**沒有刪除的 API，也沒有自動清除**。結果可以由同一份設定與同一批市場資料重新算出來（`checksum` 可以驗證）。刪除一筆 `backtest_jobs` 會連帶刪除它的全部結果（CASCADE）。**被回測用過的模型不能刪除**（`backtest_results.model_id` 是 RESTRICT） |
| `trading_strategies`、`strategy_versions`、`trading_accounts` 與 `trading_signals`、`trading_orders`、`trading_positions`、`trading_transactions`、`trading_equity_points` | 目前全部保留，**沒有刪除的 API，也沒有自動清除**。這些是模擬交易的追溯紀錄：每一筆決策與成交當時用的策略版本、模型與執行假設。進行中的帳戶可以由策略版本與市場資料重新算出來（`history_checksum` 可以驗證），但**模型的分數只存在這裡**（第一次出現時算一次，之後沿用）。刪除一筆 `trading_accounts` 會連帶刪除它的訊號、進場單、部位、交易明細與權益（CASCADE）；有帳戶參照的策略版本、有策略版本參照的模型不能刪除（RESTRICT） |
| `training_jobs`、`model_registry`、`model_artifacts`、`model_evaluations`、`prediction_records` | 目前全部保留，**沒有刪除的 API，也沒有自動清除**。模型可以由同樣的設定與資料集版本重新訓練出來（訓練是確定性的，`artifact_checksum` 可以驗證），但那需要當時的套件版本。刪除一筆 `model_registry` 會連帶刪除它的模型檔、指標與預測（CASCADE） |

分析結果的資料量（實測，預設設定，BTC-USDT-SWAP）：

| 時間框架 | K 線根數 | 結果筆數 |
|---|---|---|
| 5m | 103,305 | 254,306 |
| 15m | 34,435 | 90,731 |
| 1H | 26,152 | 85,126 |
| 4H | 6,538 | 27,153 |
| 1D | 1,089 | 9,808 |

每建立一次分析就多一份完整的結果，重複建立會讓資料量持續增加。保留期限與清除機制會在 Phase 8 一併訂定。

資料集的資料量（實測，BTC + ETH、八個月、六個內建定義）：每個版本 `detected_setups` 4,584 筆、`feature_records` 與 `labels` 各 1,727 筆。每建立一個版本就多一份完整的內容。

模型訓練的資料量（實測，`btc-eth-2026` v2）：每個模型 `prediction_records` 1,031 筆（三段有成交的樣本）、`model_evaluations` 3 筆；模型檔從 7 KB（Logistic Regression）到 958 KB（Random Forest 的 Expected R 模型，四個目標各 300 棵樹）。

模擬交易的資料量：`trading_equity_points` 每個帳戶每一根撮合 K 線一筆（5 分鐘撮合時每天 288 筆，30 天約 8,600 筆）；
`trading_signals` 每個偵測到的 Setup 一筆（含 `setup` 與 `features` 兩個 JSON 欄位）。帳戶有期限（預設 30 天、最多 90 天），
所以單一帳戶的資料量有上限；已結束的帳戶會一直留著。
