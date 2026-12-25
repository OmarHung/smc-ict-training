# Feature Engineering

> 本文件說明 **Phase 4 已實作**的特徵。程式位置：`backend/app/modules/features/`。
> 版本：`FEATURE_VERSION = "1.0.0"`（特徵的計算方式有任何會改變數值的修改時必須遞增）。

最後更新：2026-12-26（Phase 4）

---

## 1. 原則

**一筆樣本的特徵，就是 Setup 成立那一刻（`detected_at`）市場的樣子。**

- **只用當下已知的資料。** 特徵只讀三種來源：規則引擎目前的狀態、逐根累積的「已確認」事件、
  引擎保留的最近幾根已收盤 K 線。三者都不包含 `detected_at` 之後的任何資料。
  特徵必須在處理完「成立它的那根 K 線」之後、下一根之前擷取；事後補算會被拒絕（程式會丟出錯誤）。
- **不補值。** 資料不足或不適用時是空值（`null`），不用 0、平均值或較少的資料湊數。要怎麼處理空值由訓練階段決定。
- **方向正規化。** 有方向性的特徵一律換算成「對這筆交易有利為正」，做多與做空因此可以放在同一個資料集。
  原始方向保留在 `is_long`。沒有方向性的特徵（K 線形狀、成交量、時間）維持原值。
- **以 ATR 為單位。** 距離類的特徵都除以當下的 ATR，不同商品、不同價格水準才能比較。
- **可重現。** 所有特徵都由資料庫裡的歷史 K 線（與資金費率）算出；同樣的資料與設定永遠得到同樣的數值。

數值都是浮點數；布林值是 1.0 / 0.0。

## 2. 特徵清單

以六個內建定義建置時共有 91 個特徵（其中 14 個條件特徵只屬於部分定義，見 2.9）。

### 2.1 Setup 本身

| 特徵 | 說明 |
|---|---|
| `is_long` | 做多 1、做空 0 |
| `risk_atr` / `risk_pct` | 停損距離：ATR 的倍數、進場價的百分比 |
| `risk_reward` | 報酬風險比 |
| `entry_distance_atr` | 進場價離當下的收盤價多遠（往不利的方向為正：限價單通常掛在回撤的位置） |
| `entry_zone_size_atr` | 進場區域的高度 |
| `optional_met_count` | 成立的加分條件數量 |
| `cond_<條件>` | 每個評估過的條件當下成立與否（見 2.9） |

### 2.2 價格行為

| 特徵 | 說明 |
|---|---|
| `ret_1` / `ret_5` / `ret_20` | 最近 1 / 5 / 20 根的報酬率（方向正規化） |
| `log_ret_1` | 最近 1 根的對數報酬率（方向正規化） |
| `momentum_10` | 最近 10 根的報酬率（方向正規化） |
| `atr_pct` | ATR 占收盤價的比例 |
| `rsi_14` | 14 期 RSI（簡單平均）。做空時上下顛倒，數值高一律代表價格已經往有利的方向走了一段 |
| `volatility_20` | 最近 20 個對數報酬率的標準差 |
| `range_atr` | 最後一根 K 線的範圍是 ATR 的幾倍 |
| `bar_direction` | 最後一根 K 線的方向：與交易同向 +1、反向 -1、平盤 0 |
| `body_ratio` / `upper_wick_ratio` / `lower_wick_ratio` | 實體與上下影線占整根範圍的比例 |
| `volume_ratio_20` | 最後一根的成交量是之前 20 根平均的幾倍 |
| `volume_change` | 最後一根的成交量相對於前一根的變化率 |

### 2.3 市場結構

| 特徵 | 說明 |
|---|---|
| `trend_external` / `trend_internal` | 外部 / 內部結構的趨勢：與交易同向 +1、反向 -1、未知 0 |
| `last_bos` / `last_choch` / `last_mss` | 最近一次該類突破的方向（同向 +1、反向 -1、還沒發生 0） |
| `bars_since_bos` / `bars_since_choch` / `bars_since_mss` | 距離最近一次該類突破幾根 K 線 |
| `external_swing_ahead_atr` / `internal_swing_ahead_atr` | 交易方向上**最新確認**的 Swing（做多 → Swing 高點）離收盤價多遠（已經越過則為負） |
| `external_swing_behind_atr` / `internal_swing_behind_atr` | 反方向上最新確認的 Swing（做多 → Swing 低點）離收盤價多遠 |
| `displacement_strength` / `bars_since_displacement` | 最近一次同向 Displacement 的強度、距今幾根 |

### 2.4 流動性

| 特徵 | 說明 |
|---|---|
| `liquidity_ahead_atr` | 交易方向上最近的、尚未被取走的流動性價位（潛在目標）有多遠 |
| `liquidity_behind_atr` | 反方向上最近的未被取走的流動性價位有多遠 |
| `equal_levels_ahead` / `equal_levels_behind` | 兩側各有幾個等高 / 等低點 |
| `bars_since_sweep` | 進場之前該被掃的那一側（做多 → 下方）最近一次被掃是幾根之前 |
| `bars_since_opposing_sweep` | 另一側最近一次被掃是幾根之前 |
| `pdh_distance_atr` / `pdl_distance_atr` / `pwh_distance_atr` / `pwl_distance_atr` | 前一日 / 前一週的高低點離收盤價多遠（價位在上方為正；**這四個沒有方向正規化**） |

### 2.5 區域（Order Block / FVG）

| 特徵 | 說明 |
|---|---|
| `ob_distance_atr` / `ob_mitigated` | 與交易同向、仍然有效的 Order Block（做多 → 多方的 OB，含 Breaker）裡離收盤價最近的一個：有多遠（價格在區域內或已經穿過為 0）、是否已被回測 |
| `fvg_distance_atr` / `fvg_size_atr` / `fvg_fill_ratio` | 與交易同向、仍然有效的 FVG（含 Inverse FVG）裡離收盤價最近的一個：有多遠、多大、到當下為止被填補多少 |

### 2.6 Premium / Discount

| 特徵 | 說明 |
|---|---|
| `range_position` | 收盤價在 Dealing Range 裡的位置：0 = 對這筆交易最有利的一端（做多的低點），1 = 另一端 |
| `entry_range_position` | 進場價在 Dealing Range 裡的位置（同上） |
| `in_ote` / `entry_in_ote` | 收盤價 / 進場價是否在 OTE 區域內 |

### 2.7 時間與時段

| 特徵 | 說明 |
|---|---|
| `in_session` / `in_killzone` / `in_macro` | 成立當下是否有該類的時段正在進行 |
| `session_<名稱>` | 每個交易時段各一個（預設：`asia`、`london`、`new_york_am`、`new_york_pm`） |
| `hour_sin` / `hour_cos` | 一天之中的時刻（UTC），以正弦 / 餘弦表示，午夜前後才會連續 |
| `weekday` | 星期幾（0 = 星期一，UTC） |
| `<開盤價>_distance_atr` | 收盤價相對於各個固定時刻開盤價的距離（預設：`daily_open`、`midnight_open`）。方向正規化：價格在開盤價的有利一側（做多 → 上方）為正 |

時段以當地時間定義並處理日光節約時間（見 SMC_RULES.md）；時段的清單來自規則設定，改了設定特徵名稱也會跟著變。

開盤價的距離**只在那個開盤價仍是「最近一次」時才有值**：設定裡的每一個開盤價都一定有這個欄位，
但最近一次該開盤的時刻沒有 K 線正好在那時開盤（資料缺漏、時間框架對不上，例如 4H 的 K 線遇不到紐約 00:00）
時是空值——不會拿昨天、甚至更早的開盤價來算距離。

### 2.8 大週期與衍生品

| 特徵 | 說明 |
|---|---|
| `htf_bias` | 定義的 HTF Bias 與交易方向：同向 +1、反向 -1、中性或未知 0 |
| `htf_trend_1H` / `htf_trend_4H` / `htf_trend_1D` | 該時間框架外部結構的趨勢（同向 +1、反向 -1、未知 0）。**只用當下已收盤的大週期 K 線** |
| `funding_rate` | `detected_at` 以前最近一次結算的資金費率；沒有資料、或最近一筆已經超過 24 小時時為空值 |

### 2.9 條件特徵

`cond_<條件>` 記錄 Setup 成立當下每個條件是否成立。每個定義評估的條件不同，所以：

- 通用條件（例如 `cond_htf_bias_aligned`、`cond_risk_reward_ok`）大多數定義都有。
- 模型專屬的條件（例如 `cond_ob_with_fvg`、`cond_swept_major_liquidity`）只有用到它的定義才有。
  其他定義的樣本**沒有這個欄位**——那是「不適用」，不是缺值，也不是 0。匯出成表格時是空值。
- 樣本只包含有效的 Setup，所以**必要條件在同一個定義的樣本裡恆為 1、排除條件恆為 0**，沒有資訊量。
  有變化的是加分條件。訓練階段應該移除常數欄位。

## 3. 已知的限制

| 項目 | 說明 |
|---|---|
| `htf_trend_<時間框架>` 常常是空的 | 規則引擎只執行配方裡的定義用得到的時間框架（偵測用的與 HTF Bias 用的）。配方裡沒有任何定義用到 1D 時，`htf_trend_1D` 全部是空值；時間框架不比 Setup 自己的大時也是空值（1H 的 Setup 沒有 `htf_trend_1H`）。品質檢查會列出這類欄位 |
| `funding_rate` 只有近期有值 | 資料庫裡的資金費率從 2026-09-22 才開始（交易所只提供近期的歷史）。更早的樣本是空值 |
| 沒有未平倉量（Open Interest）特徵 | 資料庫裡沒有 OI 的歷史資料 |
| 沒有買賣價差、訂單簿特徵 | 沒有訂單簿的歷史資料 |
| 沒有跨商品特徵 | 例如 BTC 的走勢對 ETH 的影響、SMT Divergence。每個商品各自獨立計算 |
| 沒有標準化 / 縮放 | 特徵是原始數值。標準化要用訓練集的統計量，屬於訓練階段（Phase 5）的工作，在這裡做會造成洩漏 |
| 沒有特徵篩選 | 哪些特徵有用尚未驗證 |

## 4. 特徵的儲存（Feature Store）

每筆樣本的特徵存成一列 `feature_records`：

| 欄位 | 說明 |
|---|---|
| `symbol_id` / `timeframe` / `timestamp` | 商品、時間框架、特徵的時刻（= Setup 的 `detected_at`） |
| `feature_version` | 特徵的程式版本 |
| `source_data_version` | 輸入資料（K 線與資金費率）的雜湊 |
| `values` | 特徵名稱 → 數值（JSON） |

資料表結構見 [`DATABASE_DESIGN.md`](../architecture/DATABASE_DESIGN.md)。

## 5. 測試

- `tests/unit/test_features.py`：以手算的合成情境驗證每一組特徵的數值、方向正規化（多空鏡射的情境得到相同的特徵）、
  資料不足時是空值。
- `tests/leakage/test_dataset_leakage.py`：固定種子的隨機走勢上，把某個時刻之後的 K 線截掉或換成完全不同的價格，
  那個時刻以前成立的樣本的特徵一個數值都不會變。
