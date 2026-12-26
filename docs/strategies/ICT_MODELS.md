# ICT Models 與 Setup Engine

> 本文件說明 Setup Engine（Phase 4）與七個進場模型。規則引擎本身（Swing、BOS / CHoCH / MSS、
> Liquidity、Order Block、FVG、Premium / Discount、時段）見 [`SMC_RULES.md`](../concepts/SMC_RULES.md)。
>
> 程式位置：`backend/app/modules/setups/`。版本：`SETUP_VERSION = "1.0.0"`。

最後更新：2026-12-26（加入 `displacement_bos`）

---

## 1. 這個模組做什麼、不做什麼

Setup Engine 把規則引擎輸出的事件（Sweep、MSS、FVG、Order Block……）組合成**交易 Setup**：
一個具體的交易計畫——方向、進場區域、限價單價位、停損、停利、期限，以及成立當下每個條件是否成立。

- 它是**確定性的規則**：同樣的 K 線與同樣的定義，永遠得到同樣的 Setup（`setup_id` 也相同）。
- 它**不預測**。一個 Setup 值不值得做，是 Phase 5 的模型要回答的問題；這裡只負責把候選找出來，
  並如實記錄當下的條件。
- 它**不下單**。本系統沒有任何實盤下單程式碼。
- 內建定義的參數（緩衝幾倍 ATR、風報比門檻、等幾根 K 線）是**起始值**，不是經過驗證有效的設定。
  第 7 節有真實資料上的觀察。

## 2. 沒有未來資料

- Setup 只會在一根 K 線**收盤時**成立，`detected_at` 就是那根 K 線的收盤時間。
- 判斷時只能用當下已確認的規則引擎結果（Swing 要等右側 K 線收盤才算確認，見 SMC_RULES.md）。
- 大週期的資訊只用當下**已收盤**的大週期 K 線：15m 的 Setup 在 10:15 成立時，1H 只看得到 10:00 收盤的那一根。
- Setup 上有兩個欄位是成立**之後**才知道的：`invalidated_at` 與 `invalidation_reason`
  （成交之前被反方向的結構突破提前取消）。它們只用於產生標籤，不會成為特徵。

`tests/leakage/test_setup_leakage.py` 以固定種子的隨機走勢驗證：把某個時刻之後的 K 線截掉或換成別的價格，
那個時刻以前成立的 Setup 一筆都不會改變。

## 3. Setup 定義（設定檔）

每一份定義是一個 JSON（`backend/app/modules/setups/definitions/*.json`，或呼叫 API 時直接傳入）。
程式裡沒有寫死的門檻。

| 欄位 | 說明 |
|---|---|
| `name` | 這份定義的名稱（英數字、`_`、`-`）。同一個模型可以有多份定義（不同時間框架或參數） |
| `model` | 使用哪一個模型（第 5 節） |
| `version` | 這份定義自己的版本 |
| `timeframe` | 偵測型態、掛單與判斷成交所用的時間框架 |
| `bias_timeframes` | HTF Bias：這些時間框架的外部結構趨勢**全部一致**才算有方向。不可小於 `timeframe`，最多 4 個 |
| `directions` | `long` / `short`，預設兩者都做 |
| `sessions` | `in_session` 條件所指的交易時段 |
| `required` / `optional` / `exclusions` | 三種角色的條件（見下） |
| `entry.level` | 限價單在進場區域內的位置：0 = 價格最先碰到的那一側，0.5 = 中點，1 = 另一側 |
| `stop_loss.buffer_atr` / `buffer_pct` | 停損放在模型指定的結構價位之外，再加上緩衝（ATR 的倍數、或價位的百分比） |
| `take_profit.mode` | `risk_multiple`（固定風險倍數）、`liquidity`（進場價之外最近的未被取走的對向流動性）、`structure`（模型提供的結構目標）。後兩種找不到目標時退回 `risk_multiple`，並在 `evidence.target_source` 註明 `*_unavailable` |
| `take_profit.risk_multiple` | 風險倍數（預設 2） |
| `invalidation.opposite_break` | 成交之前，同一個時間框架出現反方向的 `mss`（預設）/ `choch` 就提前失效；`none` 不檢查 |
| `min_risk_reward` | `risk_reward_ok` 的門檻 |
| `max_risk_atr` / `min_risk_atr` | `stop_too_wide` / `stop_too_tight` 的門檻（停損距離是 ATR 的幾倍） |
| `max_age_bars` | 成立之後最多等幾根 K 線成交 |
| `params` | 模型專屬的參數 |

### 三種角色的條件，不合併成一個總分

| 角色 | 規則 | Setup 的狀態 |
|---|---|---|
| **必要條件** `required` | 全部成立才是有效的 Setup | 有任何一項不成立 → `rejected`（`failed_required` 列出哪些） |
| **加分條件** `optional` | 成立與否都記錄下來，**不影響**是否有效 | 成立的列在 `optional_met`，之後成為特徵 |
| **排除條件** `exclusions` | 有任何一項成立就排除，即使必要條件全部成立 | `excluded`（`hit_exclusions` 列出哪些） |

被拒絕與被排除的 Setup **也會存下來**（沒有特徵與標籤），所以可以檢查每個條件各擋掉了多少。

設定會被檢查：同一個條件不可以出現在兩種角色；條件與它的參數必須一起出現（例如用了 `stop_too_wide`
就必須設定 `max_risk_atr`，反之亦然）；用到 HTF Bias 的條件就必須設定 `bias_timeframes`；
模型不認得的條件與參數會被拒絕。

### 每個模型都可以用的條件

| 條件 | 成立的意思 |
|---|---|
| `htf_bias_aligned` | HTF Bias 與交易方向相同 |
| `htf_bias_opposed` | HTF Bias 與交易方向相反（通常放在排除條件）。Bias 是中性或未知時，兩個都不成立 |
| `favourable_price_zone` | 進場價在目前 Dealing Range 有利的那一半（做多在 Discount、做空在 Premium） |
| `in_session` | 成立當下，`sessions` 裡有任何一個時段正在進行 |
| `risk_reward_ok` | 報酬風險比 ≥ `min_risk_reward` |
| `stop_too_wide` / `stop_too_tight` | 停損距離超過 / 不到 ATR 的指定倍數 |
| `entry_already_passed` | 成立當下的收盤價已經越過進場價（限價單會立刻成交，不是「等價格回來」） |

## 4. Setup 的內容與生命週期

| 欄位 | 說明 |
|---|---|
| `setup_id` | 由定義名稱、定義版本、商品、時間框架、方向與型態的錨點（哪一次 Sweep、哪一個 Order Block）雜湊而成。同一個型態不會重複產生 Setup |
| `status` | `valid` / `rejected` / `excluded` |
| `detected_at` / `expires_at` | 成立的時刻；到期的時刻（`max_age_bars` 與模型自己的期限取較早者） |
| `entry_zone` / `entry_price` | 進場區域與限價單價位 |
| `stop_loss` / `take_profit` / `risk_reward` | |
| `reference_price` | 成立當下的價格（完成型態那根 K 線的收盤價） |
| `htf_bias` | `bullish` / `bearish` / `neutral`；沒有設定或還不知道時為空 |
| `conditions` | 所有評估過的條件與結果 |
| `evidence` | 構成這個 Setup 的事件與數值：錨點、停損依據的價位、停利的來源、當下的 ATR，以及模型自己的內容 |

輸出格式（`DetectedSetup.to_dict()`；API 的格式見 API_REFERENCE.md）：

```json
{
  "setup_id": "…",
  "setup_type": "sweep_mss_fvg",
  "direction": "long",
  "status": "valid",
  "entry_zone": { "low": 107.4, "high": 108.6 },
  "stop_loss": 104.0,
  "take_profit": 116.0,
  "risk_reward": 2.0,
  "conditions": { "htf_bias_aligned": true, "risk_reward_ok": true, "fvg_with_displacement": true }
}
```

（數字是測試情境裡的合成價格，只用來說明格式，不是交易建議。）

需要 ATR 的定義（用到 `buffer_atr`、`max_risk_atr` 或 `min_risk_atr`）在 ATR 還沒有足夠資料時**不會產生 Setup**，
不用不完整的資料湊數。進場價與停損重疊（風險為 0）的候選也不會成為 Setup。

## 5. 七個模型

每個模型是獨立的外掛（`models/*.py`）：自己的核心型態、專屬條件、參數與測試。
「核心型態」是模型的定義本身，不完整時模型根本不會提出候選；它不在定義檔的條件清單裡。
以下都以做多說明，做空完全對稱。

### 5.1 Liquidity Sweep + MSS + FVG（`sweep_mss_fvg`）

1. 下方流動性被掃：價格跌破某個流動性價位後收回（規則引擎的 Sweep）。
2. 之後出現向上的 MSS（逆勢突破，而且伴隨 Displacement）。
3. 這段向上的走勢留下向上的 FVG，而且還沒有被回測。

三件事都確認的那根 K 線收盤時成立。從 Sweep 到成立最多 `max_pattern_bars` 根（預設 10）。
同一次 Sweep 只產生一個 Setup。

- 進場區域：那個 FVG。停損依據：從價位被越過起到成立為止的最低價。結構目標：無。
- 專屬條件：`fvg_with_displacement`（FVG 由 Displacement 造成）、`swept_major_liquidity`
  （被掃的價位不是單一的 Swing 高低點，而是等高 / 等低點，或時段、前一日、前一週、前一月的高低點）。

### 5.2 Order Block Retest（`order_block_retest`）

規則引擎確認了一個 Order Block（結構突破之前最後一根反向 K 線）。突破確認的那根 K 線收盤時成立，
之後等價格回到 Order Block。

- 進場區域：Order Block 的範圍。停損依據：Order Block 的另一側。結構目標：無。
- 專屬條件：`ob_with_displacement`、`ob_with_fvg`、`ob_from_choch`（產生它的突破是 CHoCH，不是順勢的 BOS）、
  `ob_external`（外部結構）、`after_sweep`（成立的那根 K 線往回 `sweep_lookback` 根之內掃過反方向的流動性：
  做多時是下方的流動性被掃過）。

### 5.3 Breaker Block Retest（`breaker_retest`）

一個 Order Block 被收盤價穿越而失效，規則引擎把它轉成反方向的 Breaker Block。失效確認的那根 K 線收盤時成立，
之後等價格回到 Breaker。

- 進場區域：Breaker 的範圍（原本那個 Order Block 的範圍）。停損依據：Breaker 的另一側。結構目標：無。
- 專屬條件：`breaker_external`、`after_sweep`。

### 5.4 OTE Entry（`ote_entry`）

規則引擎確認了一個新的 Dealing Range。多方走勢（低點在前、高點在後）→ 等價格折返到 OTE 區域做多。
確認區間端點的那個 Swing 被確認時成立。

- 進場區域：OTE（從走勢終點往回折返 62%–79%，比例由規則設定決定）。停損依據：走勢的起點。
- **結構目標：走勢的終點**（`target_extension` 可以再往外延伸）。
- 專屬條件：`leg_with_displacement`（這段走勢裡有 Displacement）、`leg_broke_structure`（這段走勢突破過結構）。

### 5.5 Silver Bullet（`silver_bullet`）

在指定的時間窗（預設是紐約時間 03:00–04:00、10:00–11:00、14:00–15:00；以當地時間定義，日光節約時間自動處理）
之內形成的 FVG。

- FVG 中間那根 K 線與確認它的第三根 K 線，開盤時間都必須在同一段時間窗內。
- 每一段時間窗、每個方向只取第一個（`first_only`，可關閉）。
- 必須在時間窗結束之前成交：期限是時間窗的結尾（與 `max_age_bars` 取較早者）。
- 進場區域：那個 FVG。停損依據：形成 FVG 的三根 K 線的極值。結構目標：無。
- 專屬條件：`fvg_with_displacement`、`after_sweep`。

### 5.6 Judas Swing（`judas_swing`）

在指定的時間窗（預設是倫敦與紐約的 Kill Zone）裡，價格先跌破「參考時段」（預設是亞洲時段）的低點、再收回。
規則引擎回報這個時段低點的 Sweep 的那根 K 線收盤時成立。

- 參考時段必須是剛結束不久的那一個（`max_session_age_hours`，預設 12 小時之內）。
- 進場區域：被掃的時段價位，到確認 Sweep 那根 K 線的收盤價之間（`entry.level = 1` 就是掛在被掃的價位上）。
- 停損依據：從價位被越過起到成立為止的極值。**結構目標：參考時段的另一端**。
- 專屬條件：`beyond_open`（假突破的極值越過了午夜開盤價：做多時極值在開盤價之下。
  比較的開盤價由 `open_name` 指定）。只和**當天的**開盤價比較：最近一次該開盤的時刻沒有 K 線
  （資料缺漏）時，這個條件不成立，不會改用前一天的開盤價。

### 5.7 帶推動的 BOS（`displacement_bos`）

外部結構順勢突破（BOS）的那根 K 線收盤時成立，不等回測，以收盤價進場。

- 進場區域是一個價位（突破 K 線的收盤價），停損依據也是它，所以停損距離完全由 `stop_loss.buffer_atr` 決定。
- 專屬條件：`break_with_displacement`、`after_sweep`、`has_prior_trend`。
- 要用市價進場（`execution.entry_order = "market"`）；用限價單等於等價格回到收盤價，是另一種策略。
- 規則的由來與驗收標準見 [`PATTERN_VALIDATION.md`](../concepts/PATTERN_VALIDATION.md)。

## 6. 內建定義

`GET /api/v1/analysis/setup-definitions` 會回傳完整內容。摘要：

| 名稱 | 時間框架 | HTF Bias | 必要條件 | 排除條件 | 進場 | 停利 | 期限 |
|---|---|---|---|---|---|---|---|
| `sweep_mss_fvg_15m` | 15m | 4H + 1H | `htf_bias_aligned`、`risk_reward_ok` | `stop_too_wide`（6 ATR）、`stop_too_tight`（0.3 ATR） | FVG 中點 | 2R | 24 根 |
| `order_block_retest_1h` | 1H | 4H | `htf_bias_aligned`、`ob_with_displacement`、`risk_reward_ok` | `stop_too_wide`（5 ATR） | 近端 | 2R | 48 根 |
| `breaker_retest_1h` | 1H | 4H | `htf_bias_aligned`、`risk_reward_ok` | `stop_too_wide`（5 ATR） | 近端 | 2R | 48 根 |
| `ote_entry_1h` | 1H | 4H | `htf_bias_aligned`、`leg_with_displacement`、`risk_reward_ok` | `entry_already_passed`、`stop_too_wide`（8 ATR） | OTE 中點 | 走勢終點 | 48 根 |
| `silver_bullet_5m` | 5m | 1H | `htf_bias_aligned`、`risk_reward_ok` | `stop_too_wide`（6 ATR）、`stop_too_tight`（0.5 ATR） | 近端 | 2R | 12 根（或時間窗結束） |
| `judas_swing_15m` | 15m | 4H | `risk_reward_ok` | `htf_bias_opposed`、`stop_too_tight`（0.3 ATR） | 被掃的價位 | 時段另一端 | 16 根 |
| `displacement_bos_4h` | 4H | 無 | `break_with_displacement`、`risk_reward_ok` | `stop_too_wide`（1.5 ATR） | 突破 K 線收盤價（市價） | 1.01R | 1 根 |

前六個的停損緩衝是 0.1 ATR、`min_risk_reward` 是 1.5、反方向的 MSS 會讓 Setup 提前失效。
`displacement_bos_4h` 的停損緩衝是 1 ATR、`min_risk_reward` 是 1.0、不提前失效。

## 7. 真實資料上的觀察（不是績效宣稱）

2026-12-26 以資料庫裡的 OKX BTC-USDT-SWAP、ETH-USDT-SWAP 真實 K 線（成立時間 2026-04-01 至 2026-12-01，
暖機自 2026-01-01）跑當時的六個內建定義，得到 4,584 個 Setup：

| 定義 | valid | rejected | excluded |
|---|---|---|---|
| `silver_bullet_5m` | 961 | 1,005 | 17 |
| `ote_entry_1h` | 241 | 901 | 362 |
| `breaker_retest_1h` | 220 | 115 | 2 |
| `order_block_retest_1h` | 171 | 169 | 0 |
| `sweep_mss_fvg_15m` | 80 | 197 | 0 |
| `judas_swing_15m` | 54 | 0 | 89 |

這些數字只說明「引擎在真實資料上找得到東西、每個條件確實在篩選」。標籤的分布見
[`LABEL_GENERATION.md`](../training/LABEL_GENERATION.md) 第 8 節——在預設成本下，
**這六個內建定義扣除成本後的平均結果都是負的**，它們是起點，不是可以直接使用的策略。

## 8. 新增一個模型

1. 在 `models/` 新增一個檔案，繼承 `SetupModel`：宣告 `name`、專屬的 `conditions`、`params_type`
   （frozen dataclass，在 `__post_init__` 驗證範圍），實作「這根 K 線有沒有新的候選」。
   候選要提供方向、進場區域、停損依據的價位、錨點（用來產生 `setup_id`）、專屬條件的結果與 `evidence`。
2. 在 `registry.py` 登記。
3. 在 `definitions/` 加一份 JSON。
4. 測試：手算的合成情境（多、空各一）＋ 把它加進 `tests/leakage/` 的模型清單。

交易計畫（進場價、停損、停利、狀態）由共用的 `plan.py` 產生，模型不需要重寫。

## 9. 尚未實作

規格書列出、但**目前沒有**的模型與功能：

| 項目 | 現況 |
|---|---|
| SMT Divergence | 未實作。需要同時比較兩個商品的結構；目前每個商品各自獨立執行 |
| Power of Three / AMD | 未實作 |
| Turtle Soup | 未實作（Sweep 事件已經有，缺的是它自己的進場規則） |
| Opening Range | 未實作 |
| Daily / Weekly Profile | 未實作 |
| ICT 2022 Model | 未實作 |
| 即時偵測 | 未實作。Setup 只在建置資料集時由歷史資料產生；`/analysis/setups` 讀的是資料集的內容 |
| 多個 Setup 之間的取捨（同時出現、互相衝突時做哪一個） | 未實作。每個 Setup 各自獨立；部位與風險管理屬於 Phase 6–7 |
