# SMC / ICT AI Trading Research Platform：Frontend

研究平台的前端。Next.js 16 App Router、TypeScript、Tailwind CSS 4、TanStack Query、Lightweight Charts。

目前的頁面：

- 「總覽 Overview」（`/`）：後端回報的系統狀態、預設設定與模組路線圖。
- 「資料收集 Collection」（`/market`）：K 線覆蓋範圍、建立同步工作、同步工作進度、資料品質報告、標的與合約規格。
- 「K 線圖 Chart」（`/market/chart`）：K 線與成交量，往左拖曳會載入更早的資料；可以疊加最新完成的分析
  （Swing、BOS / CHoCH / MSS、FVG、Order Block / Breaker、流動性、Premium / Discount、
  交易時段 Session、Kill Zone / Macro，每一類各自開關），點選圖表會列出那個位置的標記明細。
  還沒有完成的分析時，圖上不會畫任何標記。
  另有 Setup 圖層（預設關閉）：畫出資料集裡有效 Setup 的進場區域、進場價、停損與停利。
- 「SMC / ICT 分析 Analysis」（`/analysis`）：多時間框架快照、建立分析的表單、分析紀錄
  （進行中的會自動更新，失敗的可以重新執行）。
- 「資料集 Datasets」（`/datasets`）：建立資料集的表單、版本清單（建置中的會自動更新，失敗的可以重新建置）、
  版本明細（來源與版本、品質檢查、來源資料、統計、樣本）、匯出 CSV / Parquet。
- 「模型訓練 Model Training」（`/training`）：建立訓練工作的表單、訓練工作清單（進行中的會自動更新，失敗的可以重新執行）、
  模型版本比較（測試集上與基準的比較）、模型明細（結論與警告、啟用 / 停用、評估報告與校準曲線、
  模型解釋 SHAP、預測、來源與可追溯性）。
- 「回測 Backtests」（`/backtests`、`/backtests/{id}`）：建立回測的表單、回測清單（進行中的會自動更新，
  沒有完成的可以重新執行；每個回測並排列出各策略的摘要）、回測明細（工作與設定、使用的資料、策略比較與
  AI 過濾的結論、績效報告、權益曲線與回撤、交易明細與每一次成交、分組績效）。
- 「模擬交易 Paper Trading」（`/paper-trading`）：模擬交易帳戶清單、開始模擬交易的表單、選定帳戶的完整內容
  （狀態與處理到哪一刻、餘額 / 權益 / 損益 / 保證金 / 曝險 / 風險狀態、使用中的策略與模型、還持有的部位、
  進場單、已出場的交易與每一次成交、每一個 Setup 的決定與依據、餘額的每一筆變動、權益曲線、績效報告）；
  進行中的帳戶可以停止。成交全部是模擬的，頁面最上面一律有這段聲明。
- 「監控 Monitoring」（`/monitoring`）：進行中的警示、每一項檢查的結果、已恢復的警示、主動通知有沒有設定。
  每一頁的狀態列都有警示的數量；監控本身停了，或連不上後端時，不會顯示成「沒有警示」。
- 「策略研究 Research」（`/research`）：登記型態條件的實驗、看每一組條件的成績，以及只能做一次的封存資料驗收。
- 「LLM 輔助 LLM Agents」一組五頁，各有清單、建立的表單與明細頁：
  - 「旁觀」（`/agents/observations`）：讓 LLM 對進行中的模擬交易逐一判斷新的 Setup；可以停止與恢復，不影響帳戶。
  - 「審查」（`/agents/reviews`）：以一個回測的設定讓 LLM 逐一判斷 Setup；可以並排比較、接著做完、重播成回測。
  - 「評估」（`/agents/evaluations`）：LLM 的行為題庫與成績。
  - 「知識庫」（`/knowledge`）：匯入、核准、撤回知識來源，以及檢索。
  - 「交易記憶」（`/memory`）：過去的案例、LLM 寫的反思與人工審核，以及檢索。
  - 每一次判斷的完整紀錄在 `/agents/runs/{id}`：結論、各角色的報告、可見的對話、查過的工具。

畫面上的每個值都來自後端 API；後端連不上時各區塊顯示錯誤狀態，不會填入預設數字。

## 需求

- Node.js 24
- pnpm 10（版本固定在 `package.json` 的 `packageManager`）

## 開始開發

```bash
pnpm install
cp .env.example .env.local   # 視需要修改
pnpm dev                     # http://127.0.0.1:3000
```

## 指令

| 指令 | 用途 |
| --- | --- |
| `pnpm dev` | 開發伺服器（只監聽 127.0.0.1） |
| `pnpm build` | 正式建置，輸出可獨立執行的 `.next/standalone` |
| `pnpm start` | 在本機執行 `pnpm build` 的結果（只監聽 127.0.0.1，會讀取 `.env.local`） |
| `pnpm lint` | ESLint |
| `pnpm typecheck` | 產生路由型別後執行 `tsc --noEmit` |
| `pnpm test` | Vitest，執行一次 |
| `pnpm test:watch` | Vitest watch 模式 |
| `pnpm test:coverage` | Vitest 加上覆蓋率報告 |

## 環境變數

兩個都是**伺服器端、執行期**的變數，不會進到瀏覽器，也不會在建置時寫進輸出。

| 變數 | 預設值 | 說明 |
| --- | --- | --- |
| `BACKEND_INTERNAL_URL` | `http://localhost:8000` | 後端 API 的位址。Docker Compose 內是 `http://backend:8000` |
| `ADMIN_API_KEY` | （空） | 後端的管理金鑰，只會加在非 GET / HEAD 的請求上 |

本機放在 `.env.local`。不要放在 `.env` 或 `.env.production`：`next build` 會把這兩個檔案複製進 `.next/standalone`。
也不要加上 `NEXT_PUBLIC_` 前綴。

## 瀏覽器如何取得資料

瀏覽器不直接連後端，也拿不到任何金鑰。所有請求都送到同源的 `/api/v1/*`，由 Route Handler 轉發：

```
瀏覽器 ── /api/v1/health ──▶ Next.js（src/app/api/v1/[...path]/route.ts）── BACKEND_INTERNAL_URL ──▶ FastAPI
```

Proxy 的行為（`src/services/proxy/`）：

- 只轉發 `Accept`、`Content-Type` 兩個請求標頭；瀏覽器帶來的 `X-API-Key`、`Cookie`、`Host` 一律丟棄。
- 非 GET / HEAD 的請求加上 `X-API-Key: $ADMIN_API_KEY`；GET 不加。
- 回應只保留 `Content-Type`、`Content-Disposition`、`Cache-Control`、`Retry-After`。
- 後端的狀態碼與 body 原樣帶回（例如 health 為 down 時的 503）；資料集匯出的檔案（CSV、Parquet）也是原樣帶回。
- Proxy 自己產生的錯誤使用與後端相同的 envelope：

| HTTP | `error.code` | 情況 |
| --- | --- | --- |
| 502 | `BACKEND_UNREACHABLE` | 連不上後端 |
| 504 | `BACKEND_TIMEOUT` | 後端 30 秒內沒有開始回應（收到回應標頭之後不再計時，內容較大的匯出檔不會傳到一半被切斷） |
| 502 | `BACKEND_REDIRECT_BLOCKED` | 後端回了重新導向（不跟隨，避免金鑰被帶到其他主機） |
| 400 | `INVALID_PATH` | 路徑含有 `..`、編碼過的斜線等 |
| 400 | `INVALID_HOST` | 請求的 `Host` 不在 `FRONTEND_ALLOWED_HOSTS`（預設 `localhost`、`127.0.0.1`）裡。讀取與寫入都檢查，擋的是 DNS rebinding：被改解析到本機的網域在瀏覽器眼中是同源，下面的同源檢查擋不住 |
| 403 | `CROSS_SITE_REQUEST_BLOCKED` | 其他網站發出的寫入請求 |
| 500 | `PROXY_MISCONFIGURED` | `BACKEND_INTERNAL_URL` 不是合法的網址 |

**注意**：這個前端目前沒有使用者登入。任何連得到它的人都可以透過 proxy 送出帶有管理金鑰的寫入請求，
所以在加上使用者驗證之前，只能在本機或受信任的網路內使用。

## 目錄結構

```
src/
├── app/                  路由：layout、總覽頁、錯誤頁、/api/v1/* proxy、全站樣式與 design tokens
├── components/           共用元件：AppShell、Sidebar、TopBar、Card、StatusBadge、ErrorState…
├── features/dashboard/   總覽頁：System Health、Configuration、Roadmap
├── features/market/      資料收集頁：覆蓋範圍、同步表單、同步工作、品質報告、標的、能力
├── features/chart/       K 線圖：圖表元件、分頁載入、圖例、工具列、疊加圖層的擴充介面
│   └── overlay/          分析疊加：圖層、結果查詢、圖形（marker 與 canvas）、點選的命中判定與明細
├── features/analysis/    SMC / ICT 分析頁：快照、建立分析的表單、分析紀錄與明細
├── features/datasets/    資料集頁：建立表單、版本清單、版本明細、品質檢查、統計、樣本與樣本明細、匯出
├── features/training/    模型訓練頁：建立表單、訓練工作、模型版本、模型明細（結論、啟用、評估報告、
│                         校準曲線、模型解釋、預測、來源）
├── features/backtesting/ 回測頁：建立表單、回測清單、策略比較、績效報告、權益曲線與回撤、交易明細、
│                         分組績效；績效數字旁邊的標示（已扣成本、樣本內、樣本太少、結論）集中在 HonestyNotices
├── features/paperTrading/ 模擬交易頁：帳戶清單、開始表單、停止的確認流程、帳戶狀態與總覽、策略與模型、部位、
│                         進場單、已出場的交易、訊號與決策的依據、餘額變動、權益曲線、績效報告；
│                         後端沿用回測用語的文字在 paperWording 換成模擬交易的說法
├── features/research/    策略研究的登記、結果與最後的驗收
├── features/monitoring/  監控頁與狀態列上的警示數量
├── features/agents/      LLM 頁面共用：代碼的名稱、費用推估、表單欄位、判斷紀錄頁
├── features/observations/、reviews/、evaluations/、knowledge/、memory/
│                         LLM 輔助的五頁：清單、表單（`*FormValues.ts` 是檢查規則）、明細
├── hooks/                useHealth（每 10 秒輪詢）、useSystemInfo、useMarketData、useSyncJobs、useRequestSync、
│                         useAnalysisRuns、useAnalysisSnapshot、useRequestAnalysis、useRetryAnalysis、
│                         useDatasets、useRequestDatasetBuild、useRetryDatasetBuild、useDatasetExport、
│                         useTraining、useModels、useRequestTraining、useRetryTraining、useModelActivation、
│                         useBacktests、useRequestBacktest、useRetryBacktest、
│                         usePaperTrading、useStartPaperTrading、useStopPaperTrading、
│                         useAgents、useKnowledge、useMemory、useMonitoring、useResearch
├── services/             apiClient（envelope 解析、檔案下載）、systemApi、marketApi、analysisApi、datasetApi、
│                         trainingApi、backtestApi、paperTradingApi、agentsApi、knowledgeApi、memoryApi、monitoringApi、researchApi、proxy/（伺服器端）
├── lib/                  格式化、狀態對應、查詢狀態轉換、Setup 的文字說明、把檔案交給瀏覽器儲存等函式
├── types/                API 契約的 zod schema 與型別
└── test/                 測試用的資料與工具
scripts/                  build 之後複製靜態檔、本機啟動 standalone 伺服器
```

新增頁面時：在 `src/components/navigation.ts` 的 `NAV_SECTIONS` 登記；
某個模組的頁面完成後，在同一個檔案的 `MODULE_ROUTES` 登記它的 key，側邊欄的模組才會變成連結。

### K 線圖上的分析疊加

- 先找出這個標的 × 時間框架最新完成的分析，再用它的 `run_id` 查詢各圖層的結果；
  查詢範圍只限已經載入的 K 線（`start` / `end`），每個查詢最多 5,000 筆。
  後端在 `meta.truncated` 回報結果被截斷時，圖表上方會有提示。
- 純函式（`overlayItems`、`overlayFilters`、`overlaySpans`、`overlayDrawing`、`overlayHits`、`overlayDetails`、
  `overlayNotes`）決定畫什麼、點到什麼；`overlayAttachment` 與 `overlayPrimitive` 才接觸 Lightweight Charts。
- 測試環境沒有 canvas：元件測試用 `src/test/fakeChartInstance.ts` 與 `src/test/fakeOverlayAttachment.ts`
  取代圖表與疊加的繪製，檢查的是「交給圖表的圖形」。

圖層（預設只開 BOS / CHoCH / MSS、FVG、Order Block / Breaker；開關不會保存，重新整理頁面回到預設）：

| 圖層 | 內容 | 資料來源 |
|---|---|---|
| Swing | Swing High / Low 與標籤 | `/analysis/structure` |
| BOS / CHoCH / MSS | 突破的 K 線與被突破的價位 | `/analysis/structure` |
| FVG | FVG、Inverse FVG | `/analysis/fvg` |
| Order Block / Breaker | Order Block、Breaker | `/analysis/order-blocks` |
| 流動性 | 流動性價位，畫到被取走為止 | `/analysis/liquidity` |
| Premium / Discount | 最新一筆 Dealing Range 的高低點、Equilibrium、OTE | `/analysis/premium-discount` |
| 交易時段 Session | `category = session` 的時段方框 | `/analysis/sessions` |
| Kill Zone / Macro | `category = killzone`、`macro` 的時段方框 | `/analysis/sessions` |

- 時段的方框橫向是開盤時間落在 `start_time`（含）到 `end_time`（不含）之間的 K 線，縱向是時段的 `low` 到 `high`。
  顏色依 `category` 決定（`--color-session`、`--color-killzone`、`--color-macro`），不看名稱：名稱是分析的設定裡自訂的。
  三類方框常常重疊，名稱各寫在不同的位置：交易時段在上緣外側、Kill Zone 在上緣內側、Macro 在下緣內側。
- 「隱藏已回測的區域」是前端的顯示篩選，不改變查詢。勾選後 FVG 與 Order Block / Breaker 圖層只畫
  `status = active` 的區域；`mitigated`、`invalidated`、`expired` 的都不畫，點選時也不會出現在明細裡。
  （失效的區域一定先被價格穿過，只藏 `mitigated` 而留下它們並不一致，所以一併隱藏。）

目前的限制：

- 開盤價（`/analysis/sessions` 的 `opens`：Daily Open、Midnight Open）尚未顯示在圖上。
- 時段只有已經結束的：後端在時段結束後才回報高低點，進行中的時段不會畫。
- 時間框架對不上時段的起訖時間時後端不會回報那個時段（例如 1D 沒有任何時段），圖層開著時會有一行說明。
- 載入範圍內沒有 K 線的時段不畫；只有一部分在載入範圍內的，畫載入的那一段（高低點仍是整個時段的）。
- 方框比 24px 窄時不寫名稱（例如 1H 圖上一小時的 Macro），點選方框可以在明細裡看到名稱。
- Premium / Discount 只畫最新的一筆 Dealing Range。
- 每個查詢最多 5,000 筆，沒有分頁；被截斷時只有提示，不會再去取更舊的結果。

### K 線圖上的 Setup 圖層

- 資料來源是 `/analysis/setups`：**最新建好、包含這個標的的資料集版本**裡，這個時間框架上 `status = valid` 的 Setup。
  它和上面的分析疊加沒有關係（不看 `run_id`），圖層旁會寫出是哪一個資料集、版本、Setup / Label 的版本與配方識別碼。
- 每個 Setup 畫四樣東西：進場區域（淡色色塊）、進場價（實線）、停損（紅色虛線）、停利（綠色虛線）；
  橫向從成立之後的第一根 K 線畫到結果確定（出場、取消或到期）的那一根。
- 點選 K 線會在明細列出那個位置的 Setup。明細分成兩段：成立當下已知的內容（價位、條件、依據、市場狀態），
  以及「成立之後才發生（事後資訊）」——標籤的結果、失效時間與原因。後者不可以當成成立當下的判斷依據。
- 沒有任何建好的資料集包含這個標的時（後端回 404，`details.reason = NO_COMPLETED_DATASET`），
  圖層顯示說明文字，不當成錯誤。

目前的限制：

- 只查已經載入的 K 線範圍，最多 5,000 筆；被拒絕（`rejected`）與被排除（`excluded`）的 Setup 不畫。
- 不能指定要看哪一個資料集版本；要看特定版本的 Setup 請用資料集頁的樣本清單或 API 的 `dataset_version_id`。
- 同一段時間有很多 Setup 時文字會互相重疊。

### 資料集頁

- 建立表單送出 `POST /datasets/build`：名稱、說明、標的、Setup 定義（清單來自 `/analysis/setup-definitions`）、
  成立時間的範圍，以及四個進階設定（暖機天數、最長持有 K 線數、切分間隔、Walk-forward 折數；留白使用後端的預設值）。
  配方的其他欄位（成交規則、成本、切分比例、篩選、市場狀態的參數）表單沒有提供，要用 API。
- 版本清單在有版本還在等待或建置中時每 2 秒更新一次；失敗的版本可以按「重新建置」（`POST /datasets/{id}/retry`）。
- 統計表列出整體，以及依定義、方向、時段、趨勢、波動分組的結果分布，並註明這是**標籤的出現頻率，不是策略績效**。
- 樣本清單每頁 25 筆，可以依切分、結果、方向、定義篩選；樣本明細和圖表一樣把事後資訊分開標示。
- 匯出由頁面自己下載再交給瀏覽器儲存（`lib/saveFile.ts`），所以後端拒絕時（例如超過 50,000 筆、同時匯出的請求太多）
  會顯示後端的訊息，不會存下一個內容是錯誤訊息的檔案。暫時的下載網址在按下之後 60 秒才釋放
  （立刻釋放在部分瀏覽器會讓下載失敗）；**這個行為只有單元測試，沒有在 Safari、Firefox 實際下載確認過**。

目前的限制：

- 版本清單只取後端預設的筆數（最新的 50 個版本），沒有分頁。
- 統計沒有顯示依標的、依時間框架的分組與 walk-forward 各折的內容（後端有提供）。
- 匯出只能選切分；API 的 `start` / `end` 參數（依成立時間分批）畫面上沒有。
- 沒有刪除資料集的功能（後端也沒有這個 API）。

### 模型訓練頁

- 建立表單送出 `POST /training/jobs`。可以選的演算法、超參數的範圍與預設值、校準方法都來自 `/training/options`；
  資料集版本只列出建好的（`status = succeeded`）。這個環境沒有安裝的演算法不能選，並顯示後端回報的原因。
  超參數留白就使用後端的預設值；填了的值先在瀏覽器檢查範圍，後端回 422 時原樣顯示每個欄位的錯誤。
- 訓練工作在有工作等待或訓練中時每 2 秒更新一次，全部結束時模型清單會重新取得。
  還沒有成功的工作可以重新執行（`POST /training/jobs/{id}/retry`）；成功的可以跳到它訓練出來的模型。
- 模型版本的清單先列結論（與基準比較、啟用檢查、使用中），再列數字，表格比畫面寬時不用往右捲就看得到結論。
  清單的「啟用檢查」是模型**登錄當下**的結果（欄名有標明）；啟用時後端會再檢查一次，以明細裡的為準。
  每個數字都是測試集上的：樣本數、模型與基準的損失、改善與 95% 信賴區間、ECE、排序能力。
  只有後端判定「明確比基準好」（整個區間大於 0）才標示比基準好；區間包含 0 就直接寫「沒有比基準好」。
  測試集少於啟用門檻（`/training/options` 的 `gates.min_test_samples`）的模型另外標示。
  「使用中的模型」另外查詢 `GET /models?is_active=true`，不受清單的篩選影響。
- 模型的輸出一律稱為停利 / 停損 / 逾時的**機率**，並標明是校準後的還是未校準的：依模型設定裡的 `calibration`，
  再看評估報告裡停利類別實際套用的校準函式——沒有被校準（`identity`）時停利機率標成未校準，
  Sigmoid 的斜率是負的時註明「校準把排序反了過來」。評估報告取不到時只依校準方法判斷。
- 評估報告（`GET /models/{id}/metrics`）：各切分的指標（校準前、校準後、基準排在相鄰的列）、與基準的比較、
  校準曲線（Reliability Diagram，行內 SVG；校準前與校準後畫在一起，每一格的樣本數在圖下方的表格裡）、
  依分數排序的結果（`selection`）。報告裡缺少的部分各自寫「沒有資料」。
  基準寫明種類：有校準的模型是「訓練集的比例經過同樣的校準」，這時另外列出訓練集的比例；
  ECE 旁邊列出它的抽樣雜訊（`calibration_noise_tp`）。訓練流程 1.0.0 的報告沒有這兩項，照樣可以顯示。
- 模型解釋（`explanation`）：整體、依 Setup 定義、偏向停損 / 虧損三段，後端附的說明原樣顯示。
  SHAP 只描述模型的輸出依據哪些特徵，不是價格變動或盈虧的原因。
- 預測每頁 25 筆，可以換訓練 / 驗證 / 測試三段（預設測試集）；「實際結果」與「實際淨 R」標明是事後資訊。
  展開一列可以看分數；只有測試集裡被解釋到的樣本有各特徵的貢獻。貢獻（SHAP）解釋的是**校準之前**的模型輸出：
  有校準的模型會寫明這一點，校準把排序反過來時另外提醒「正的貢獻反而讓畫面上的停利機率變低」。
- 啟用與停用都要再按一次確認。後端每次啟用都重新檢查門檻，拒絕時（409 `MODEL_GATES_FAILED`）
  列出 `error.details.checks` 裡每一項沒有通過的檢查與原因；之後模型清單與明細會重新取得。
  確認區塊出現時鍵盤焦點會移過去，取消之後回到原本的按鈕；在清單按「檢視」會把明細捲進畫面並把焦點移到明細。

目前的限制：

- 訓練工作與模型清單只取後端預設的筆數（最新的 50 個），沒有分頁；模型清單只能依種類篩選（API 另有 `name`）。
- 沒有顯示混淆矩陣（`confusion_matrix`）與 `uncalibrated_skill`；校準曲線只畫停利機率的
  （後端只提供這一個類別的曲線），擠在一起的樣本數標籤會與線重疊。
- 啟用按鈕在檢查沒有通過時仍然可以按；後端會拒絕並列出原因。
- 信賴區間的「95%」是寫在畫面上的文字，沒有讀後端回報的 `confidence_level`（後端目前固定是 0.95）。
- 訓練設定（`/training/options`）取不到時，清單上「樣本太少」的標示不會出現，也沒有說明門檻未知。
- 表格展開的補充列與表格一樣寬：窄畫面要橫向捲動才讀得完。
- 預測不能三段一起看，也不能排序或依定義篩選；順序是後端的（排序分數由高到低）。
- 正在看哪一個模型、清單的篩選都不保存在網址上，重新整理頁面會回到沒有選的狀態。
- 沒有刪除訓練工作或模型的功能（後端也沒有這個 API）。

### 回測頁

- 建立表單送出 `POST /backtests`。可以選的 Setup 定義、標的、撮合時間框架、進場方式與所有預設值都來自
  `/backtests/options`；數值欄位的範圍與後端的常數一致。**吃單手續費必須大於 0、滑價與點差不可以都是 0**
  （回測一定包含交易成本），撮合時間框架不可以大於所選定義裡最小的時間框架；起訖時間必須落在 2000 ～ 2099 年、
  最長 3660 天（與後端相同的限制，前端各寫一份常數，以後端為準）；這些在送出前就檢查。
  數值欄位只接受一般的十進位寫法：`0x2710`、`1e1` 這些 `Number()` 會讀成另一個數值的寫法會被擋下來。
  AI 過濾最多 4 個模型；模型不能用在這份設定上時（422 `MODEL_NOT_USABLE`）顯示後端說明的原因，
  進行中的回測太多時（429）請使用者稍後再試。
- 回測清單在有回測等待或執行中時自動更新。每個完成的回測下面並排列出各策略的摘要
  （交易筆數、淨損益、報酬率、最大回撤、勝率、獲利因子、平均 R、Sharpe、結論）。
  明細頁在回測等待或執行中時也會自動更新；回測不存在（404）時停止輪詢。
- **績效數字的呈現規則**（集中在 `HonestyNotices.tsx` 與 `backtests.ts`）：
  - 每一張績效表、每一份報告上方都寫明「已扣除交易成本（手續費、滑價與點差、資金費率）」；
    後端回報沒有扣的時候改成警告。沒有扣成本的數字只放在「未扣成本（對照用）」一段，名稱都帶「未扣成本」。
  - 結論只用後端的 `verdict`（只根據樣本外）；前端不從數字推論「有改善」。只有 `improved` 用綠色。
  - 策略的交易包含樣本內的期間（`in_sample_trades > 0`）時，名稱旁邊標「含樣本內 N / M 筆：績效高估」，
    它的正報酬用琥珀色、不用獲利的顏色。交易不到 30 筆（`is_small_sample`）時標「只有 N 筆交易：樣本太少」，
    正報酬同樣不用獲利的顏色。沒有任何交易時標「沒有任何交易」。虧損一律照實用虧損的顏色。
  - AI 策略有交易、後端卻分不出樣本外的界線（`in_sample_trades` 是 `null`）時，標
    「不知道樣本外的界線：不能當作模型有效的證據」，正報酬當成高估處理；比較表裡的樣本內筆數與模型看過的期間寫
    「不知道」，整段的結論改成「不知道樣本外界線，不下結論」。
  - 比較表的「模型看過的期間」：後端有附上開頭（`comparison.in_sample_from`）時寫「開頭 ～ 結尾」，
    沒有時寫「結尾 之前」（之前的一律算看過）。有任何一個策略附上開頭時，表格上方多一段說明：
    樣本外有兩段，訓練資料之前的那一段是往回測。
  - 帶正負號的金額與百分比四捨五入之後是 0 時不帶正負號（不顯示 `+0.00%`、`-0.00`）。
  - 比較表的「留下 / 濾掉 / 新增」上方說明它們各自算的是什麼，以及「留下」加「新增」不一定等於那個策略的交易筆數。
  - 後端的提醒（資料的提醒與每個策略的 `metrics.warnings`）原樣列出、一律展開，不能收起來。
  - 算不出來的指標顯示「—」與後端說明的原因，不顯示成 0。
- 明細頁可以切換要看的策略；績效報告、權益曲線、交易明細與分組績效都跟著切換。
  交易明細每頁 25 筆，可以依標的、方向、定義、出場原因、損益篩選；展開一筆可以看每一次成交
  （時間、價格、沒有滑價時的價格、手續費、是不是吃單）與進場當下 Setup 的條件與依據。
- 權益曲線（Lightweight Charts）上方是權益（含未實現損益）與每一段的最低權益，下方是回撤。

目前的限制：

- 表單只開放主要的設定。`fill_rule`、`stop_entry_offset_r`、`max_holding_bars`、`apply_funding`、
  分批停利 / 保本 / 移動停損（`management`）、決策規則（`decision`）、冷卻時數、相關部位風險、`warmup_days`
  只能用 API 設定；明細頁會顯示儲存的設定裡這些值。
- AI 過濾的模型清單列出所有已登錄的模型，包含沒有通過啟用檢查的（回測會提醒）。
- 回測清單只取最新的 50 個，沒有分頁、篩選或刪除（後端沒有刪除的 API）。
- 正在看哪一個策略、交易的篩選與頁數都不保存在網址上；網址只有回測的編號。
- 權益曲線最多約 2,000 個點（後端壓縮過）；圖上不能框選區間。
- 沒有顯示逐個 Setup 的決策明細（後端只存每一種結果的次數）。
- 回測清單不顯示後端的提醒（清單的 API 不回傳提醒）；要看資料與各策略的提醒必須進明細頁。
  清單上只有「含樣本內」「樣本太少」「沒有任何交易」這幾個標記。
- 沒有任何交易的策略，淨損益、報酬率、最大回撤這幾個後端回傳 0 的欄位會顯示 `0.00`（旁邊標「沒有任何交易」）；
  後端回傳 `null` 的指標（勝率、平均 R…）才顯示「—」。
- 來源資料顯示每個標的、每個時間框架的 K 線根數、缺漏與起訖，資金費率的筆數與起訖，以及整份資料的檢查碼
  （`source_data_version`）。每一組 K 線自己的檢查碼、每個標的的合約規格（`contract`）、資金費率的檢查碼
  （`funding_rates.checksum`、`settlements_checksum`）沒有顯示，要看必須直接讀 API 的回應。
- 沒有端對端（E2E）自動化測試；瀏覽器操作是手動驗證的。

### 模擬交易頁

- **資料多久更新一次**：清單裡有進行中（或停止中）的帳戶時自動更新，間隔是排程處理間隔
  （`/paper-trading/options` 的 `tick_interval_seconds`）的一半、不低於 10 秒；沒有進行中的帳戶就不輪詢。
  帳戶不存在（404）時停止輪詢。帳戶的內容是「處理到 `as_of` 那一刻」的樣子，每個區塊上方都寫明，不是即時報價。
- **帳戶清單**取最近建立的 50 個（`/sessions?limit=50`），預設看最近的那一個，點「檢視」切換；
  回來的數量到了 50 個時，下方說明更早建立的帳戶不在清單裡。「處理到」那一格的第二行是開始的時間。
- **開始表單**送出 `POST /paper-trading/start`。欄位與回測表單的主要欄位相同（沒有起訖時間），另外有名稱與
  `max_days`；可以選的內容、預設值與上限來自 `/paper-trading/options`。AI 過濾最多 1 個模型。
  後端拒絕時（422、409 同名的帳戶還在進行、429 進行中的帳戶太多、401）原樣顯示錯誤碼與訊息。
  成功之後下方切換到新的帳戶。
- **停止**只有進行中的帳戶看得到，要再確認一次才送出（停止之後不能再繼續）。確認區塊是 `alertdialog`：
  出現時鍵盤焦點移到「取消」，取消或按 Escape 之後回到「停止模擬交易」，確定之後留在這個區塊（結果顯示在這裡）。
  後端接受之後帳戶先變成「停止中」，平倉完成、下一次更新時才變成「已停止」。
- **落後多久**：狀態卡片在 `as_of` 後面寫「取得資料時落後多久，依這台電腦的時鐘」；
  落後超過 2 根撮合 K 線（而且超過 10 分鐘）時明顯標示。
- **數字的範圍**（集中在各區塊上方的說明）：
  - 帳戶總覽與績效報告的期末權益、淨損益、總報酬率、每月報酬與回撤**包含還持有的部位的未實現損益**；
    勝率、獲利因子、平均 R、成本拆分與「未扣成本」的對照數字**只算已經出場的交易**。
    還持有部位時，「未扣成本」的數字不能直接和總報酬率、淨損益相減（報告上方有說明）。
  - 部位表的「未實現損益」只算價差；這個部位已經付的手續費與資金費率列在同一列，已經從餘額扣除。
    資金費率是淨支出：正值是付出，負值是收到。
  - 當日損益的「一天」是 UTC 的一天，日期後面標 UTC。
  - 已出場的交易不到 30 筆時，績效報告上方標「樣本太少」；權益與報酬率不用獲利或虧損的顏色。
- **文字**：績效報告沿用回測報告的區塊，後端寫在報告裡的文字（提醒、算不出某個指標的原因）先經過
  `paperWording.ts` 換成模擬交易的說法，頁面上不會出現「回測」。
- 已出場的交易、進場單、訊號、餘額變動每頁 25 筆；換頁失敗時保留「上一頁」，可以回到看得到的那一頁。
  已出場的交易最新的在最前面；展開一筆可以看成本拆解、每一次成交、進場當下的決策（每一項檢查與風險限制）
  與 Setup 的依據。訊號可以依決定篩選，沒有進場的 Setup 也在裡面。

目前的限制：

- 表單只開放主要的設定（與回測表單相同）；其餘的設定要用 API。
- 帳戶清單沒有分頁、篩選或刪除（後端沒有刪除的 API）；正在看哪一個帳戶不保存在網址上。
- 「落後多久」是用瀏覽器的時鐘算的，使用者電腦的時鐘不準時會不準。
- 「樣本太少」的提醒只在績效報告上方；帳戶清單與帳戶總覽的報酬率旁邊沒有另外標示。
- 已出場的交易只顯示進場時的停損（後端沒有保留出場前最後的停損價）。
- 沒有手動下單、手動平倉、修改停損的操作；進場與出場沒有通知（失敗與停住見「監控」頁）。
- 頁面不是即時的：成交在撮合 K 線收盤之後才決定，加上輪詢的間隔，畫面比實際的時間晚。
- 沒有端對端（E2E）自動化測試；瀏覽器操作是手動驗證的（開始、停止、已出場的交易與明細展開）。
  `failed` 的帳戶、409 / 429 的錯誤只有元件測試，沒有在真實瀏覽器看過。

### LLM 輔助的頁面

- **會花錢的操作一律要再確認一次**（`ConfirmAction`）：先列出用哪一個模型，再依過去同一個模型的紀錄推估費用；
  焦點預設在「取消」。沒有紀錄可以參考時會直說。推估只是參考，實際費用以供應商的帳單為準。
- 沒有啟用 LLM 時不顯示表單；使用離線 provider 時標明「不是 LLM」。
- 每一份審查、評估、旁觀與反思都有 token 上限，用完就停。
- 知識要核准之後 Agent 才檢索得到；匯入時被移除的內容會列出來。反思也要人工核准才會被檢索到。
- 這些清單的後端不回報總筆數，所以分頁只有上一頁與下一頁（`OpenPagination`）。
- 目前的限制：沒有刪除的操作（後端沒有這個 API）；審查只能以已完成的回測設定建立；
  沒有從頁面呼叫過真正的 LLM，瀏覽器操作是用離線 provider 手動驗證的。

## 視覺規範

Design tokens 集中在 `src/app/globals.css` 的 `@theme`（顏色、字級、圓角、間距），元件只使用這些 token。

- 數字、代碼、識別字使用等寬字體（`figure` utility，含 `tabular-nums`）。
- 綠色與紅色只用在「正常 / 異常」這類狀態；模組的實作進度使用中性色與琥珀色。
- 時間一律以 UTC 顯示。
- 沒有值的地方顯示「—」，不用 0 代替。
- 比容器寬的表格在卡片裡水平捲動；放操作按鈕的最後一欄固定在右邊（`DataTable` 欄位的 `isPinned`），不會被捲到看不見。

## 測試

```bash
pnpm test
pnpm test:coverage
```

純邏輯與 proxy 的測試在 Node 環境執行；元件測試在檔案開頭以 `// @vitest-environment happy-dom` 切換環境，
使用 Testing Library。`src/test/stubBackend.ts` 會把 `fetch` 換成依路徑回應的替身。

## Docker

Build context 是這個目錄：

```bash
docker build -t smc-ict-frontend:dev .
docker run --rm -p 3000:3000 \
  -e BACKEND_INTERNAL_URL=http://backend:8000 \
  -e ADMIN_API_KEY=... \
  smc-ict-frontend:dev
```

映像檔以非 root 的 `node` 使用者執行，監聽 `0.0.0.0:3000`。
建置時需要連到 npm registry 與 Google Fonts（字型在建置時下載並改為自行提供，執行期不會連外）。
