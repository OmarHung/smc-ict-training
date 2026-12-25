# SMC / ICT Rules

規則引擎（`backend/app/modules/smc/`）**實際採用的定義**。規則版本 `1.0.0`。

SMC / ICT 的名詞在不同教材裡定義不盡相同。這份文件不主張哪一種才正確，只說明這套系統怎麼判定、
有哪些參數可以改。想用別的定義時，改設定即可；每一份設定都有自己的識別碼，不同定義算出來的結果不會混在一起。

> 規則引擎只輸出「偵測結果」。它不產生交易訊號、不計算勝率，也不含任何下單邏輯。
> Setup（進場模型）、特徵、標籤是 Phase 4 的工作，尚未實作。

---

## 1. 共通規則

### 1.1 只處理已收盤的 K 線

引擎逐根接收 K 線（`SmcEngine.on_bar`），而且只接受已收盤的 K 線：

- 從市場資料轉換時，尚未收盤的 K 線會被拒絕（`UnclosedBarError`）。
- 從資料庫執行分析時，查詢條件固定包含 `is_closed = true`。
- K 線必須依時間順序送入，重複或倒退的 K 線會被拒絕。

### 1.2 每筆結果都有兩個時間

| 欄位 | 意義 |
|---|---|
| `time`（資料庫與 API 為 `candle_time`） | 型態發生在哪一根 K 線（該 K 線的開盤時間） |
| `confirmed_at` | 這筆結果**最早可以被知道**的時刻：確認它的那根 K 線的收盤時間 |

例：右側需要 2 根確認的 Swing High，`candle_time` 是高點那一根，`confirmed_at` 是它之後第 2 根的收盤時間。

**任何使用結果的程式，只能使用 `confirmed_at <= 當下` 的結果。**

引擎在每根 K 線處理完後會自我檢查：這根 K 線產生的每一筆結果，`confirmed_at` 都必須落在
「前一根的收盤時間（不含）到這一根的收盤時間（含）」之間，否則丟出 `LookAheadError`。
因此「只送入前 N 根」與「送入全部」在第 N 根收盤時看到的結果完全相同——這一點由資料洩漏測試驗證（見第 12 節）。

### 1.3 一根 K 線內的處理順序

同一根 K 線可能同時觸發多件事，順序固定如下。前面的步驟看不到後面步驟的結果：

1. 讀取 ATR 與平均值（只含**之前**的 K 線）。
2. Displacement。
3. 結束的日 / 週 / 月、交易時段、開盤價（剛結束的期間高低點在這裡登記成流動性價位）。
4. 流動性：Raid 與 Sweep。
5. 結構突破：BOS / CHoCH / MSS（使用**這根之前**就已確認的 Swing）。
6. 等待 MSS 的 Sweep 確認。
7. 既有價格區域的更新（回測、填補、失效、過期、反轉）。
8. 建立新的 FVG。
9. 建立新的 Order Block。
10. 確認新的 Swing（並登記為流動性價位、更新結構參考價位與 Dealing Range）。

所以：這根 K 線才確認的 Swing，不會在同一根 K 線被突破；這根 K 線才建立的區域，不會被同一根 K 線回測。

### 1.4 ATR 與平均值

- ATR 是最近 `atr_period` 根 True Range 的**簡單平均**（不是 Wilder 平滑）。
- 判斷某一根 K 線時，ATR、平均成交量、平均實體都**不包含這一根**。
- 資料不足一個期間時，值是「未知」。需要它的判定一律當作不成立，不做估計。

### 1.5 缺漏的 K 線

引擎不補資料，缺漏會如實影響結果：

- FVG 需要三根**連續**的 K 線；中間有缺漏就不建立（看到的缺口可能只是缺資料）。
- 連續同向 K 線的計數遇到缺漏會重新開始。
- 日 / 週 / 月與時段的高低點有自己的規則，見第 9.3 節。
- 每次分析會記錄缺漏的根數（`missing_bars`）：第一根到最後一根 K 線之間少了幾根。
- 每根 K 線的收盤時間必須等於開盤時間加上時間框架；不符合的資料會讓整次分析失敗，而不是被當成正常的 K 線。

### 1.6 設定、版本與識別碼

- 所有參數集中在 `SmcConfig`（見第 11 節）。API 可以只傳想改的參數，其餘使用預設值。
- 不認得的參數名稱、型別錯誤、超出範圍的值都會被拒絕，不會被忽略。
  型別不做轉換：整數參數不接受字串、布林或帶小數的數字；布林參數不接受 0 / 1；
  數值必須是有限的數字（不接受 NaN 與無限大）。小數參數可以寫成整數（`1` 等同 `1.0`）。
- `fingerprint`：規則版本加上全部參數的雜湊（16 個十六進位字元）。任何一個參數不同，識別碼就不同。
- `rule_version`：規則的實作有任何會改變輸出的修改時遞增。儲存的設定如果屬於其他版本，引擎拒絕使用。
  版本號是人工維護的：修改規則的人必須記得遞增，程式不會自動偵測。
- 分析執行前會重新計算儲存設定的識別碼；與建立時記錄的不同（設定被改過或損毀）就拒絕執行。

---

## 2. Swing High / Low

**判定**（fractal）：某根 K 線的高點**嚴格高於**左邊 `left` 根、而且**不低於**右邊 `right` 根，就是 Swing High。
Swing Low 相反。左側嚴格、右側允許相等，所以一段等高的平台只會標記第一根。

**兩個層級**同時追蹤，各有自己的左右根數：

| 層級 | 預設左 / 右 | 用途 |
|---|---|---|
| Internal（內部結構） | 2 / 2 | 較小的擺動，預設用來判定 MSS |
| External（外部結構） | 5 / 5 | 較大的擺動，預設用來定義 Dealing Range 與整體偏向 |

外部 Swing 一定同時也是內部 Swing，所以同一個高點會以兩個層級各出現一次。

**標籤**：與前一個同層級、同類型的 Swing 比較——

- Swing High：較高為 `HH`、較低為 `LH`、相同為 `EQH`。
- Swing Low：較高為 `HL`、較低為 `LL`、相同為 `EQL`。
- 第一個 Swing 沒有比較對象，沒有標籤。

**已確認與未確認**：

- 引擎回報的 Swing 都是已確認的：右邊的 K 線全部收盤之後才成立，之後不會被改寫或移除（不重繪）。
- 尚未確認的候選可以另外查詢（`SmcEngine.pending_swings`），**只供顯示**。它不是引擎的輸出，
  不會寫入資料庫，也不可以用在分析、特徵或決策裡。

---

## 3. 市場結構：BOS、CHoCH、MSS

三者是不同的概念，各自有獨立的判定條件，分開記錄。內部與外部結構各自獨立追蹤。

| 名稱 | 判定 |
|---|---|
| **BOS**（Break of Structure） | **順著**目前趨勢方向，突破參考的 Swing。尚未有趨勢時的第一次突破也記為 BOS（`trend_before` 為空），它建立了初始趨勢 |
| **CHoCH**（Change of Character） | **逆著**目前趨勢方向，突破參考的 Swing |
| **MSS**（Market Structure Shift） | 一次 CHoCH，而且突破時伴隨同方向的 Displacement；可另外要求突破前先取走反方向的流動性 |

- MSS 成立時，會連同它的 CHoCH 一起回報，是兩筆獨立的結果。
- MSS 只在 `mss_scope` 指定的層級判定（預設 Internal）。
- 突破之後，趨勢方向變成突破的方向。

### 3.1 怎樣算突破

| 參數 | 預設 | 說明 |
|---|---|---|
| `break_confirmation` | `close` | `close`：收盤價越過才算。`wick`：影線越過就算 |
| `min_break_atr` | 0 | 越過的距離至少是 ATR 的幾倍。ATR 未知時無法確認，不算突破 |
| `min_break_pct` | 0 | 越過的距離至少是該價位的百分之幾 |
| `require_displacement` | 否 | 突破時必須伴隨同方向的 Displacement（突破當根或之前幾根內，根數同 `mss_displacement_lookback`）。條件不成立時價位保留，之後的 K 線仍可完成突破 |

- 剛好碰到價位不算突破，必須越過。
- 每個價位只會被突破一次。
- 影線模式下，同一根 K 線可能兩側都被突破；兩筆都會記錄，最後的趨勢採用收盤方向那一側。

### 3.2 參考價位（`choch_reference`）

| 設定 | 順勢側 | 逆勢側 |
|---|---|---|
| `last_swing`（預設） | 最近一個已確認的 Swing | 最近一個已確認的 Swing |
| `protected` | 最近一次突破之後最極端的 Swing；較不極端的新 Swing 不取代它 | 促成最近一次突破的回檔點；突破之後才出現的 Swing 不取代它 |

`last_swing` 比較敏感，CHoCH 出現得早也多；`protected` 要求突破真正的結構點，訊號較少。

### 3.3 MSS 的附加條件

| 參數 | 預設 | 說明 |
|---|---|---|
| `mss_displacement_lookback` | 3 | Displacement 出現在突破當根或之前幾根內才算（含當根，3 代表當根與前 2 根） |
| `mss_requires_sweep` | 否 | 是否要求突破之前先取走反方向的流動性（向上的 MSS 要先取走下方流動性） |
| `mss_sweep_lookback` | 20 | 取走流動性發生在突破當根或之前幾根內才算 |

每筆結構突破都記錄 `with_displacement` 與 `after_sweep`，不論設定是否要求它們。

---

## 4. Displacement

一根明顯強於近期平均的單向 K 線。**所有啟用的條件都必須成立**：

| 條件 | 參數 | 預設 |
|---|---|---|
| 實體 ≥ ATR 的倍數 | `min_body_atr` | 1.5（`atr_period` 14） |
| 實體占整根範圍的比例 | `min_body_ratio` | 0.6 |
| 收盤位置夠接近極端（多方由低點算起） | `min_close_position` | 0（不檢查） |
| 成交量 ≥ 近期平均的倍數 | `min_volume_ratio` | 不檢查（`volume_period` 20） |
| 連續同方向 K 線的根數（含這根） | `min_consecutive` | 1（不檢查） |
| 實體 ≥ 之前幾根平均實體的倍數（相對動能） | `min_relative_body` | 不檢查（`momentum_period` 20） |
| 必須留下同方向的 FVG | `require_fvg` | 否 |

- 方向由 K 線的收盤相對開盤決定；十字線不會是 Displacement。
- `require_fvg` 啟用時，要等下一根 K 線收盤才知道有沒有留下 FVG，所以 Displacement 的確認時間會晚一根。
- 每筆結果記錄實際的數值：`body_atr`、`body_ratio`、`volume_ratio`、`consecutive`、`relative_body`。

---

## 5. Fair Value Gap（FVG）

連續三根 K 線中，第一根與第三根的影線沒有重疊：

- **多方 FVG**：第一根高點 < 第三根低點 → 區域為［第一根高點，第三根低點］。
- **空方 FVG**：第一根低點 > 第三根高點 → 區域為［第三根高點，第一根低點］。

第三根 K 線收盤時才成立：`candle_time` 是中間那一根，`confirmed_at` 是第三根的收盤時間。
在那之前這個 FVG 不存在，也不能被使用。

| 參數 | 預設 | 說明 |
|---|---|---|
| `min_size_atr` | 0 | 缺口至少是 ATR 的幾倍。ATR 未知時不建立 |
| `min_size_pct` | 0 | 缺口至少是中間那根收盤價的百分之幾 |
| `require_displacement` | 否 | 中間那根必須是同方向的 Displacement |
| `mitigation` | `touch` | 多深才算被回測：`touch` 碰到、`midpoint` 到中點（CE）、`full` 完全填補 |
| `invalidation` | `close` | 越過區域另一側才算失效：以收盤價或影線為準 |
| `track_inverse` | 是 | 失效後是否轉成反方向的 Inverse FVG |
| `max_age_bars` | 不限 | 有效期：建立後經過幾根 K 線仍未失效就過期 |

每個 FVG 都記錄中間那根是不是 Displacement（`with_displacement`）。生命週期見第 7 節。

---

## 6. Order Block 與 Breaker Block

**Order Block**：造成結構突破的那段走勢，起點之前最後一根反向的 K 線。

1. 結構被突破（BOS 或 CHoCH）時，找這段走勢的起點：被突破的 Swing 之後、到突破當根為止，
   價格最低（多方）或最高（空方）的那根 K 線。相同時取較晚的一根。
2. 從起點（含）往回最多 `max_lookback` 根，找最後一根反向 K 線：多方突破找陰線，空方突破找陽線。
3. 找不到，或不符合附加條件，就不建立。

| 參數 | 預設 | 說明 |
|---|---|---|
| `boundary` | `wick` | 區域範圍：`wick` 含影線（高到低）、`body` 只取實體 |
| `max_lookback` | 20 | 從起點往回最多找幾根 |
| `require_displacement` | 是 | 走勢中必須有同方向的 Displacement |
| `require_fvg` | 否 | 走勢中必須留下同方向的 FVG（以突破當根收盤時已成立的為準） |
| `scopes` | 內部與外部 | 哪些層級的結構突破會建立 Order Block |
| `invalidation` | `close` | 失效以收盤價或影線為準 |
| `track_breaker` | 是 | 失效後是否轉成反方向的 Breaker Block |
| `max_age_bars` | 不限 | 有效期 |

- Order Block 在突破當根收盤時成立（`confirmed_at`）；`candle_time` 是那根反向 K 線。
- 每個 Order Block 記錄：由哪一層結構建立（`scope`）、造成它的是 BOS 還是 CHoCH（`break_kind`）、
  走勢中有沒有 Displacement 與 FVG（`with_displacement`、`with_fvg`）。
- 同一根 K 線只登記一次。內部與外部結構在同一根 K 線同時突破時，記為外部。
- MSS 與它的 CHoCH 是同一次突破，不會重複建立。
- Order Block 一律以「碰到」為回測（不受 FVG 的 `mitigation` 設定影響）。

**Breaker Block**：Order Block 失效後，同一個價格範圍轉成反方向的區域。`origin_zone_id` 指向原本的 Order Block。

---

## 7. 價格區域的生命週期

FVG、Inverse FVG、Order Block、Breaker Block 共用同一套生命週期：

```
ACTIVE ──價格回到區域內──▶ MITIGATED ──越過區域另一側──▶ INVALIDATED ──（依設定）──▶ 建立反方向的新區域
   └──────────────────越過區域另一側──────────────────────▲
ACTIVE / MITIGATED ──超過有效期──▶ EXPIRED
```

- 多方區域是支撐：價格由上方回落進入；跌破下緣失效。空方區域相反。
- `invalidation_price`：越過就失效的價位（多方區域的下緣、空方區域的上緣）。
- 失效或過期的區域不再更新。過期的區域不會反轉。
- 反轉產生的 Inverse FVG / Breaker 是一個**新的**區域，建立時間是原區域失效的時刻。

每個狀態變化都記錄時間，所以任何時刻的狀態都可以重建：

| 欄位 | 意義 |
|---|---|
| `confirmed_at` | 區域成立的時間 |
| `mitigated_at` | 第一次回測到設定深度的時間 |
| `filled_at` | 第一次被完全填補（價格到達區域另一側）的時間 |
| `invalidated_at` | 失效的時間 |
| `expired_at` | 過期的時間 |

時刻 T 的狀態：T 早於 `confirmed_at` 時不存在；否則依序看 `invalidated_at`、`expired_at`、`mitigated_at`
是否不晚於 T；都不是就是 ACTIVE。

> **`fill_ratio` 不是時間點資料。** 它是價格深入區域的最大比例，只代表分析結束時的值，沒有對應的時間欄位。
> 查詢過去某個時刻的狀態時，API 不提供這個欄位。建立特徵時必須由逐根執行的引擎取得當下的值，不可以用儲存的最終值。

---

## 8. 流動性

### 8.1 價位的來源

| 類型（`kind`） | 來源 | 標籤 |
|---|---|---|
| `swing` | 已確認的 Swing（哪些層級由 `swing_scopes` 決定，預設內部與外部） | Swing 的標籤（`HH`、`LL`…） |
| `equal` | 新確認的 Swing，與同一層級、尚未被取走的既有價位相差在 `equal_tolerance_atr` × ATR 之內 | `EQH×2`、`EQL×3`…（數字是組成的 Swing 個數） |
| `previous_day` / `previous_week` / `previous_month` | 剛結束的那一日 / 週（週一起算）/ 月的高低點 | `PDH` `PDL` / `PWH` `PWL` / `PMH` `PML` |
| `session` | 剛結束的交易時段的高低點（只有一般時段；Kill Zone 與 Macro 不登記） | `asia_high`、`london_low`… |

- 高點是買方流動性（`buy_side`，BSL）；低點是賣方流動性（`sell_side`，SSL）。
- Swing 形成的價位帶有層級（`scope`）：內部或外部流動性。期間與時段的價位沒有層級。
- 同一個 Swing 如果同時是內部與外部 Swing，會登記成兩個價位（層級不同）。
- Equal Highs / Lows 是**另外建立**的價位：`price` 取最外側（越過它才算取走整組），
  `upper` / `lower` 涵蓋所有組成的 Swing。原本各自的 Swing 價位仍然保留。
  同時有多個符合的既有價位時，取組成個數最多、其次最接近的一個。ATR 未知時不建立 Equal 價位。
- 價位的 `time`：Swing 價位是該 Swing 所在的 K 線；Equal 價位是其中最早的那個 Swing；
  日 / 週 / 月與時段的價位是那段期間的開始時間（不是出現高低點的那一根 K 線）。
- 日界線所用的時區由 `period_timezone` 決定（預設 UTC）。

### 8.2 Raid 與 Sweep

| 名稱 | 判定 |
|---|---|
| **Raid** | 價格越過價位（流動性被取走） |
| **Sweep** | 越過之後又收回到價位之內（依下列設定） |

Sweep 的條件可以設定：

| 參數 | 預設 | 說明 |
|---|---|---|
| `raid_on_touch` | 否 | 剛好碰到價位（沒有越過）是否就算取走 |
| `sweep_requires_reclaim` | 是 | Sweep 是否必須收盤回到價位之內。否：越過就算 Sweep |
| `allow_wick_sweep` | 是 | 只有影線越過、當根就收回，是否算 Sweep。否：必須先收盤越過，之後再收回 |
| `reclaim_window` | 1 | 越過後幾根 K 線內收回才算（1 = 只看越過的那一根） |
| `sweep_requires_mss` | 否 | 收回之後，是否還要出現反方向的 MSS 才算 Sweep |
| `sweep_mss_window` | 10 | 從收回的那一根起算，幾根之內要出現 MSS |

- 狀態：`intact`（未被取走）→ `raided` → `swept`。Sweep 一定發生在 Raid 之後或同一根 K 線。
- 期限內沒有收回的價位維持 `raided`，之後不會再變成 Sweep。
- `sweep_requires_mss` 啟用時，Sweep 的確認時間是 MSS 出現的時間。
- 每個價位記錄 `raided_at` 與 `swept_at`，任何時刻的狀態都可以重建。
- 價位在建立它的那根 K 線收盤後才存在，只會被之後的 K 線取走。

---

## 9. Dealing Range、Premium / Discount、OTE 與交易時段

### 9.1 Dealing Range

來源由 `source` 決定：

| `source` | 區間的兩端 |
|---|---|
| `swing`（預設） | 最近一個已確認的 Swing High 與 Swing Low（層級由 `scope` 決定，預設外部） |
| `day` / `week` / `month` | 剛結束的那一日 / 週 / 月的高低點（日界線依 `timezone`） |

- 方向：低點在前是多方走勢，高點在前是空方走勢。期間的高低點在同一根 K 線時，以期間的收盤相對開盤判斷。
- 兩端還不齊，或低點不低於高點時，沒有有效的區間。
- 區間只用已確認的資料，所以價格可能已經離開區間（位置小於 0 或大於 1）。那代表區間正在擴張，
  新的端點要等下一個 Swing 確認（或下一個期間結束）才知道。

### 9.2 Premium / Discount 與 OTE

- **Equilibrium**：區間的中點。高於中點是 Premium，低於中點是 Discount。
- **位置**（`range_position`）：0 是低點、0.5 是 Equilibrium、1 是高點。
- **OTE**：從走勢終點往回折返 `ote_min`–`ote_max`（預設 0.62–0.79）的區域。
  多方走勢的 OTE 在 Discount，空方走勢的 OTE 在 Premium。

### 9.3 交易時段、Kill Zone、Macro 與開盤價

時段以**當地時間**定義，換算成 UTC 時使用 IANA 時區資料庫，所以日光節約時間切換後會自動調整。
程式裡沒有寫死的 UTC 小時。一根 K 線屬於哪個時段，以它的開盤時間判斷。

預設的時段（全部是紐約時間 `America/New_York`）：

| 名稱 | 時間 | 類別 |
|---|---|---|
| `asia` | 20:00–00:00 | session |
| `london` | 02:00–05:00 | session |
| `new_york_am` | 08:30–11:00 | session |
| `new_york_pm` | 13:30–16:00 | session |
| `london_killzone` | 02:00–05:00 | killzone |
| `new_york_killzone` | 07:00–10:00 | killzone |
| `silver_bullet_london` | 03:00–04:00 | macro |
| `silver_bullet_am` | 10:00–11:00 | macro |
| `silver_bullet_pm` | 14:00–15:00 | macro |

預設的開盤價：`midnight_open`（紐約 00:00）、`daily_open`（UTC 00:00）。

這些時間是常見的用法，不是唯一的定義；時段、Kill Zone、Macro 與開盤價都可以在設定裡增減或修改
（最多 50 個時段、20 個開盤價；名稱限英數字、底線、連字號，長度 1–32）。
`silver_bullet_*` 只是時間窗，Silver Bullet 進場模型本身尚未實作（Phase 4）。

**時間視窗的規則**（日 / 週 / 月與時段共用）：

- 整根都落在視窗內的 K 線才屬於這個視窗。
- 視窗結束、而且視窗內最後一根 K 線已收盤時回報高低點，確認時間是視窗的結尾。
- 最後一根 K 線缺漏時，等下一根 K 線出現才回報，確認時間仍是視窗的結尾。
- **不回報**的情況：視窗開頭沒有 K 線（資料從中途才開始，或 K 線的開盤時間對不上視窗的開頭）；
  有 K 線跨過視窗的結尾。

也就是說，**時間框架必須對得上視窗的邊界，才會有這個視窗的高低點**。以預設設定與真實資料實測：

| 時間框架 | 可以取得的時段 | 開盤價 |
|---|---|---|
| 5m、15m | 全部 9 個 | Midnight Open、Daily Open |
| 1H | 7 個（`new_york_am`、`new_york_pm` 從 :30 開始，對不上） | Midnight Open、Daily Open |
| 4H | 只有 `asia`，而且只在紐約的日光節約時間期間 | Daily Open；Midnight Open 只在日光節約時間期間 |
| 1D | 無 | 只有 Daily Open |

開盤價只取「正好在那個時刻開盤」的 K 線的開盤價，不會用鄰近的 K 線代替。
「目前的開盤價」（`open_prices()`，特徵與 Setup 條件用的就是它）只包含仍是最近一次的那些：
下一次的時刻已經過了、卻沒有 K 線在那時開盤時，上一次的開盤價視為過期，不再回報。
引擎只處理已收盤的 K 線，所以開盤價的確認時間是那根 K 線的收盤時間（比實際可知的時刻晚一根，屬於保守的一側）。

---

## 10. 多時間框架

每個時間框架各有一個獨立的引擎。多時間框架最常見的資料洩漏，是在小週期的某個時刻用了
「已經開盤、但還沒收盤」的大週期 K 線。防止的方式：

1. 各時間框架的 K 線依**收盤時間**合併；同一時刻收盤時，較大的時間框架先處理。
   所以處理一根小週期 K 線時，大週期引擎裡正好只有此刻已經收盤的 K 線。
2. `MultiTimeframeEngine` 維護一個共用的時鐘，收盤時間早於時鐘的 K 線一律拒絕。
3. 大週期的 K 線使用交易所提供的原始 K 線，不由小週期重新合成。

### 10.1 摘要（`SmcEngine.summary`）

把引擎到最後一根已處理的 K 線為止的狀態整理成固定格式：

| 欄位 | 意義 |
|---|---|
| `as_of` | 摘要所描述的時刻（最後一根 K 線的收盤時間） |
| `bias` | 外部結構的趨勢方向；還沒有突破過時為空 |
| `internal_trend` | 內部結構的趨勢方向 |
| `structure` | 外部結構最近的 Swing High 與 Swing Low 的標籤，例如 `HH_HL`、`LH_LL`；兩側都有標籤之後才有值 |
| `premium_discount`、`range_position`、`in_ote` | 最後收盤價相對於 Dealing Range 的位置 |
| `liquidity_sweep`、`sweep_type` | 最近是否出現 Sweep，取走的是 `BSL` 還是 `SSL`（只計 Sweep，不計 Raid） |
| `mss`、`displacement` | 最近出現的 MSS / Displacement 的方向 |
| `fvg`、`fvg_type` | 最近建立、而且仍然有效（未失效、未過期）的 FVG；有多個時取最新的一個。不含 Inverse FVG |
| `active_sessions` | `as_of` 當下進行中的時段 |

「最近」由 `lookback` 決定（預設 20）：最後一根 K 線與它之前的 19 根之內發生的才算。

### 10.2 標準化輸出（`MultiTimeframeEngine.snapshot`）

```json
{
  "symbol": "BTC-USDT-SWAP",
  "timestamp": "共用時鐘的時刻",
  "market_bias": "bullish | bearish | neutral | null",
  "timeframes": { "4H": { "…": "該時間框架的摘要" }, "1H": { }, "15m": { } }
}
```

`market_bias` 由指定的時間框架（預設是其中最大的一個）的 `bias` 決定：全部一致才有方向；
有任何一個不同或還不知道就是 `neutral`；全部都不知道則為空。

API 的 `GET /analysis/snapshot` 用的是另一種組法：每個時間框架取**最新一次完成的分析**的摘要，
各自標示自己的 `as_of`（見 [API_REFERENCE.md](../api/API_REFERENCE.md)）。

---

## 11. 參數總表

API 傳入設定時使用下列結構（只需要列出想改的部分）：

```json
{
  "swing": { "internal_left": 2, "internal_right": 2, "external_left": 5, "external_right": 5 },
  "structure": {
    "break_confirmation": "close", "min_break_atr": 0, "min_break_pct": 0,
    "require_displacement": false, "choch_reference": "last_swing", "mss_scope": "internal",
    "mss_displacement_lookback": 3, "mss_requires_sweep": false, "mss_sweep_lookback": 20
  },
  "displacement": {
    "atr_period": 14, "min_body_atr": 1.5, "min_body_ratio": 0.6, "min_close_position": 0,
    "min_volume_ratio": null, "volume_period": 20, "min_consecutive": 1,
    "min_relative_body": null, "momentum_period": 20, "require_fvg": false
  },
  "fvg": {
    "min_size_atr": 0, "min_size_pct": 0, "mitigation": "touch", "invalidation": "close",
    "track_inverse": true, "require_displacement": false, "max_age_bars": null
  },
  "order_block": {
    "boundary": "wick", "max_lookback": 20, "require_displacement": true,
    "scopes": ["internal", "external"], "invalidation": "close", "track_breaker": true,
    "require_fvg": false, "max_age_bars": null
  },
  "liquidity": {
    "swing_scopes": ["internal", "external"], "equal_tolerance_atr": 0.1, "raid_on_touch": false,
    "sweep_requires_reclaim": true, "reclaim_window": 1, "allow_wick_sweep": true,
    "sweep_requires_mss": false, "sweep_mss_window": 10, "period_timezone": "UTC",
    "track_previous_day": true, "track_previous_week": true, "track_previous_month": true,
    "track_sessions": true
  },
  "premium_discount": {
    "source": "swing", "scope": "external", "timezone": "UTC", "ote_min": 0.62, "ote_max": 0.79
  },
  "session": {
    "sessions": [
      { "name": "london", "timezone": "America/New_York", "start": "02:00:00", "end": "05:00:00",
        "category": "session" }
    ],
    "opens": [ { "name": "midnight_open", "timezone": "America/New_York", "time": "00:00:00" } ]
  },
  "history_size": 500
}
```

上面的數值就是預設值（`session` 只列出一個例子，完整的預設清單見第 9.3 節）。
`history_size` 是引擎保留供回溯的 K 線根數（例如尋找 Order Block），至少 50。

設定之間的限制：

- `allow_wick_sweep` 為否、而且 `sweep_requires_reclaim` 為是時，`reclaim_window` 必須至少是 2（需要後面的 K 線來收回）。
- `0 < ote_min < ote_max < 1`。
- 時段名稱與開盤價名稱各自不可重複；時區必須是 IANA 名稱。
- 時段與開盤價的時間是**不帶時區的當地時間**（`09:30:00` 或 `09:30`）；時區一律用 `timezone` 欄位指定，
  寫成 `09:30:00+08:00` 會被拒絕。
- 傳入 `session.sessions` 或 `session.opens` 時是**整組取代**預設清單，不是合併。

數值的上限（遠大於任何有意義的用法，用來擋掉會耗盡記憶體或時間的極端值）：

| 參數 | 上限 |
|---|---|
| 以 K 線根數計的參數：Swing 的左右根數、`atr_period`、`volume_period`、`momentum_period`、`min_consecutive`、`mss_displacement_lookback`、`mss_sweep_lookback`、`max_lookback`、`reclaim_window`、`sweep_mss_window` | 10,000 |
| `history_size` | 10,000（下限 50） |
| `max_age_bars`（FVG、Order Block） | 1,000,000 |
| ATR 倍數與比例：`min_break_atr`、`min_body_atr`、`min_size_atr`、`equal_tolerance_atr`、`min_volume_ratio`、`min_relative_body` | 1,000 |
| 百分比：`min_break_pct`、`min_size_pct` | 100 |
| 時段定義 / 開盤價定義的數量 | 50 / 20 |
| 時段與開盤價的名稱 | 英數字、底線、連字號，1–32 個字元 |

---

## 12. 驗證方式

| 類別 | 內容 |
|---|---|
| 手算案例 | 以少量合成 K 線建立結果可以事先推算的情境，逐一比對每根 K 線產生的結果與最後的狀態（`tests/unit/test_smc_*.py`） |
| 資料洩漏防護 | `tests/leakage/`，以合成 K 線（五個時間框架，含有缺漏的序列）執行：(1) 每筆結果的確認時間都落在產生它的那根 K 線內，而且結果裡沒有任何時間欄位晚於確認時間；(2) 改變未來的 K 線不會改變過去的結果；(3) 只送入前 N 根與送入全部，在第 N 根的結果與狀態相同；(4) 由時間欄位重建的歷史狀態，等於當時實際的狀態 |
| 不同的定義 | 第 (1)、(4) 項另外以三組設定執行（預設、區域有有效期、另一組定義：受保護的 CHoCH 參考、最小突破距離、Displacement 需要 FVG、Sweep 需要 MSS…），確認換了定義仍然成立 |
| 真實行情 | 以 repo 內附的真實 OKX K 線（BTC-USDT-SWAP 的 15m / 1H / 4H / 1D，預設設定）執行第 (1) 項，並確認各類結果都有出現 |
| 加速不改變結果 | 尋找 Equal Highs / Lows 的對象時只查價格相近的價位；測試以隨機序列比對它與「逐一檢查每個價位」的結果完全相同（`tests/unit/test_smc_liquidity.py`） |
| 經過資料庫與 API | `tests/integration/test_analysis_*.py`：儲存的內容等於引擎的輸出；API 的 `as_of` 查詢結果，等於「只給到那個時刻為止的 K 線」直接執行引擎的結果 |

合成 K 線只用在測試裡，用來建立可以事先推算結果的案例；它們不會進入資料庫，也不代表任何真實行情。

---

## 13. 已知限制與尚未實作

- **進場模型不在這份文件裡**：規則引擎只辨識市場結構。把結構組合成交易 Setup 的進場模型
  （Sweep + MSS + FVG、Order Block Retest、Breaker Retest、OTE Entry、Silver Bullet、Judas Swing）在 Phase 4 實作，
  見 [`ICT_MODELS.md`](../strategies/ICT_MODELS.md)。Power of Three / AMD、SMT Divergence、Turtle Soup、
  Opening Range、Daily / Weekly Profile、ICT 2022 Model **仍未實作**。
- **沒有成交量分布、Tick 或委託簿資料**：所有規則只用 OHLCV。
- **ATR 是簡單平均**，與常見圖表軟體的 Wilder ATR 數值不同。
- **同一個價位可能出現兩次**：同時是內部與外部 Swing 的高低點，會登記成兩個流動性價位。
- **分析一律從範圍內的第一根 K 線冷啟動**：開頭的一段沒有 ATR、沒有 Swing，結果會比較少。
  需要某段期間的完整結果時，分析的起點要比那段期間更早。
- **期間結尾缺資料時，`as_of` 查詢與即時執行有一個邊界差異**：日 / 週 / 月或時段的最後一根 K 線缺漏時，
  引擎要到下一根 K 線收盤才會發現期間已經結束，但記錄的 `confirmed_at` 是期間的結尾。
  所以用落在這兩個時刻之間的 `as_of` 查詢時，會看到當時的即時執行還沒產生的高低點。
  這些高低點只用到期間內的 K 線，內容沒有未來資料；差別只在「引擎何時得知」。資料沒有缺漏時不會發生。
- **分析讀取 K 線時沒有鎖定資料**：分析執行期間同一段 K 線被同步工作改寫的話，這次分析可能讀到一部分新、
  一部分舊的資料。`input_checksum` 如實反映實際讀到的內容；請避免在分析同一個標的 × 時間框架的同時回補它的歷史資料。
- **規則沒有經過獲利能力的驗證**：這裡只保證「依照定義正確偵測、而且不使用未來資料」。
  定義本身有沒有交易價值，要靠後續的資料集、訓練與回測才能回答。
