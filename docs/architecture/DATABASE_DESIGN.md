# Database Design

> 只描述**已經存在於 migration 中**的資料表。後續階段的資料表在實作時才會加入本文件。
> 規劃中的資料表分組見 [ARCHITECTURE.md §5.2](ARCHITECTURE.md)。

最後更新：2026-12-26（migration head：`0002`）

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
```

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
目前只有「手動觸發時抓一筆」；連續收集要等 Phase 7 的即時資料流程。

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

---

## 4. 資料保留政策

| 資料表 | 政策 |
|---|---|
| `exchanges`、`trading_symbols` | 永久保留；停用以 `is_active=false` 表示，不刪除（歷史資料仍需參照） |
| `audit_logs` | 永久保留 |
| `system_events` | 建議保留 180 天；清除機制會在 Phase 8（監控）一併實作，**目前尚未有自動清除** |

| `market_candles`、`funding_rates`、`open_interest` | 永久保留。這些是所有分析、資料集與回測可重現性的基礎，刪除會讓既有的資料集版本無法重建 |
| `order_book_snapshots` | 目前資料量很小（手動觸發）；Phase 7 開始連續收集時再訂定保留期限 |
| `data_sync_jobs`、`data_quality_reports` | 永久保留（資料來源的追溯紀錄）；**目前尚未有自動清除** |

分析結果、資料集等的保留政策，會在對應資料表建立時補上。
