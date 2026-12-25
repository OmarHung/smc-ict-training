# SMC / ICT AI Trading Research Platform：Frontend

研究平台的前端。Next.js 16 App Router、TypeScript、Tailwind CSS 4、TanStack Query、Lightweight Charts。

目前的頁面：

- 「總覽 Overview」（`/`）：後端回報的系統狀態、預設設定與模組路線圖。
- 「資料收集 Collection」（`/market`）：K 線覆蓋範圍、建立同步工作、同步工作進度、資料品質報告、標的與合約規格。
- 「K 線圖 Chart」（`/market/chart`）：K 線與成交量，往左拖曳會載入更早的資料；可以疊加最新完成的分析
  （Swing、BOS / CHoCH / MSS、FVG、Order Block / Breaker、流動性、Premium / Discount、
  交易時段 Session、Kill Zone / Macro，每一類各自開關），點選圖表會列出那個位置的標記明細。
  還沒有完成的分析時，圖上不會畫任何標記。
- 「SMC / ICT 分析 Analysis」（`/analysis`）：多時間框架快照、建立分析的表單、分析紀錄
  （進行中的會自動更新，失敗的可以重新執行）。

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
- 後端的狀態碼與 body 原樣帶回（例如 health 為 down 時的 503）。
- Proxy 自己產生的錯誤使用與後端相同的 envelope：

| HTTP | `error.code` | 情況 |
| --- | --- | --- |
| 502 | `BACKEND_UNREACHABLE` | 連不上後端 |
| 504 | `BACKEND_TIMEOUT` | 後端 30 秒內沒有回應 |
| 502 | `BACKEND_REDIRECT_BLOCKED` | 後端回了重新導向（不跟隨，避免金鑰被帶到其他主機） |
| 400 | `INVALID_PATH` | 路徑含有 `..`、編碼過的斜線等 |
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
├── hooks/                useHealth（每 10 秒輪詢）、useSystemInfo、useMarketData、useSyncJobs、useRequestSync、
│                         useAnalysisRuns、useAnalysisSnapshot、useRequestAnalysis、useRetryAnalysis
├── services/             apiClient（envelope 解析）、systemApi、marketApi、analysisApi、proxy/（伺服器端）
├── lib/                  格式化、狀態對應、查詢狀態轉換等純函式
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

## 視覺規範

Design tokens 集中在 `src/app/globals.css` 的 `@theme`（顏色、字級、圓角、間距），元件只使用這些 token。

- 數字、代碼、識別字使用等寬字體（`figure` utility，含 `tabular-nums`）。
- 綠色與紅色只用在「正常 / 異常」這類狀態；模組的實作進度使用中性色與琥珀色。
- 時間一律以 UTC 顯示。
- 沒有值的地方顯示「—」，不用 0 代替。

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
