# Database Design

> 只描述**已經存在於 migration 中**的資料表。後續階段的資料表在實作時才會加入本文件。
> 規劃中的資料表分組見 [ARCHITECTURE.md §5.2](ARCHITECTURE.md)。

最後更新：2026-12-25（migration head：`0001`）

---

## 1. 通用規則

| 規則 | 說明 |
|---|---|
| 時間 | 一律 `timestamptz`，以 UTC 儲存 |
| 價格 / 數量 | `NUMERIC(30,12)`（精確儲存）；ORM 讀出為 `float` 供數值運算 |
| 命名 | 主鍵 `pk_<table>`、外鍵 `fk_<table>_<col>_<ref_table>`、唯一 `uq_<table>_<…>`、索引 `ix_<table>_<…>`；多欄位約束一律給明確名稱 |
| JSONB | 只放「可變動的參數與附加資訊」；核心欄位必須正規化 |
| Migration | 每個階段一支；`tests/integration` 會驗證 ORM model 與 migration 完全一致，以及 upgrade → downgrade → upgrade 可往返 |

---

## 2. ER Diagram（目前）

```mermaid
erDiagram
    exchanges ||--o{ trading_symbols : "exchange_id"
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

---

## 4. 資料保留政策

| 資料表 | 政策 |
|---|---|
| `exchanges`、`trading_symbols` | 永久保留；停用以 `is_active=false` 表示，不刪除（歷史資料仍需參照） |
| `audit_logs` | 永久保留 |
| `system_events` | 建議保留 180 天；清除機制會在 Phase 8（監控）一併實作，**目前尚未有自動清除** |

市場資料、分析結果、資料集等的保留政策，會在對應資料表建立時補上。
