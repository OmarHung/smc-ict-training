import { z } from "zod";

import { equityPointSchema, tradesMetaSchema, type EquityPoint, type TradesMeta } from "@/types/backtest";
import {
  paperCommandMetaSchema,
  paperOptionsSchema,
  paperOrderSchema,
  paperPerformanceSchema,
  paperPositionSchema,
  paperSessionDetailSchema,
  paperSessionSchema,
  paperSignalDetailSchema,
  paperSignalSchema,
  paperTradeDetailSchema,
  paperTradeSchema,
  paperTransactionSchema,
  type PaperCommandMeta,
  type PaperOptions,
  type PaperOrder,
  type PaperPageQuery,
  type PaperPerformance,
  type PaperPosition,
  type PaperSession,
  type PaperSessionDetail,
  type PaperSignal,
  type PaperSignalDetail,
  type PaperSignalQuery,
  type PaperStartRequest,
  type PaperTrade,
  type PaperTradeDetail,
  type PaperTransaction,
} from "@/types/paperTrading";

import { apiRequest, apiRequestWithMeta, type ApiResult } from "./apiClient";

const PAPER_PATH = "/api/v1/paper-trading";

/**
 * 帳戶清單一次取幾個。明確寫在請求裡（剛好也是後端的預設值）：
 * 畫面要能說「只顯示最近建立的這麼多個」，不能依賴後端哪天改掉的預設值。
 */
export const PAPER_SESSION_LIMIT = 50;

const sessionListSchema = z.array(paperSessionSchema);
const positionListSchema = z.array(paperPositionSchema);
const tradeListSchema = z.array(paperTradeSchema);
const signalListSchema = z.array(paperSignalSchema);
const orderListSchema = z.array(paperOrderSchema);
const transactionListSchema = z.array(paperTransactionSchema);
const equityCurveSchema = z.array(equityPointSchema);

/** 一頁資料：這一頁的內容，以及符合條件的總筆數與這一頁的位置。 */
export type PaperPage<Row> = ApiResult<Row[], TradesMeta>;

/** 開始或停止的結果：帳戶，以及有沒有成功通知背景工作立刻處理。 */
export type PaperCommandResult = ApiResult<PaperSession, PaperCommandMeta>;

type QueryParams = Readonly<Record<string, string | number | undefined>>;

/**
 * 帳戶底下某一類資料的路徑。一律明確帶上 `session_id`：省略時後端會改用「最近的那一個」，
 * 畫面上選的帳戶與實際讀到的帳戶就可能不同。沒有指定的條件不會出現在網址上。
 */
export function buildLedgerPath(resource: string, sessionId: string, query: QueryParams = {}): string {
  const params = new URLSearchParams({ session_id: sessionId });
  for (const [name, value] of Object.entries(query)) {
    if (value !== undefined) {
      params.set(name, String(value));
    }
  }
  return `${PAPER_PATH}/${resource}?${params.toString()}`;
}

/** 開始模擬交易時可以選的內容、預設值與上限，以及排程多久處理一次。 */
export function getPaperOptions(signal?: AbortSignal): Promise<PaperOptions> {
  return apiRequest(`${PAPER_PATH}/options`, paperOptionsSchema, { signal });
}

/** 模擬交易帳戶清單，新的在前；只取最近建立的 `PAPER_SESSION_LIMIT` 個，沒有分頁。 */
export function getPaperSessions(signal?: AbortSignal): Promise<PaperSession[]> {
  const path = `${PAPER_PATH}/sessions?limit=${PAPER_SESSION_LIMIT}`;
  return apiRequest(path, sessionListSchema, { signal });
}

/** 一個帳戶的完整內容：狀態、策略、模型、帳戶快照、績效報告與提醒。 */
export function getPaperSession(sessionId: string, signal?: AbortSignal): Promise<PaperSessionDetail> {
  const path = `${PAPER_PATH}/sessions/${encodeURIComponent(sessionId)}`;
  return apiRequest(path, paperSessionDetailSchema, { signal });
}

/**
 * 開始模擬交易（成交全部是模擬的）。管理金鑰由 proxy 在伺服器端附上。
 * 設定不合規則時後端回 422，已經有同名的在進行回 409，進行中的數量到上限回 429。
 */
export function startPaperTrading(request: PaperStartRequest): Promise<PaperCommandResult> {
  return apiRequestWithMeta(`${PAPER_PATH}/start`, paperSessionSchema, paperCommandMetaSchema, {
    method: "POST",
    body: request,
  });
}

/**
 * 要求停止一個帳戶：狀態先變成 stopping，下一次處理時才平倉、取消進場單並變成 stopped。
 * 已經結束的帳戶後端回 409。
 */
export function stopPaperTrading(sessionId: string): Promise<PaperCommandResult> {
  return apiRequestWithMeta(`${PAPER_PATH}/stop`, paperSessionSchema, paperCommandMetaSchema, {
    method: "POST",
    body: { session_id: sessionId },
  });
}

/** 還持有的部位。 */
export function getPaperPositions(sessionId: string, signal?: AbortSignal): Promise<PaperPosition[]> {
  return apiRequest(buildLedgerPath("positions", sessionId), positionListSchema, { signal });
}

/** 一頁已經出場的交易：最新出場的在最前面（後端排序，前端不重新排）。 */
export function getPaperTrades(
  sessionId: string,
  query: PaperPageQuery,
  signal?: AbortSignal,
): Promise<PaperPage<PaperTrade>> {
  const path = buildLedgerPath("trades", sessionId, { ...query });
  return apiRequestWithMeta(path, tradeListSchema, tradesMetaSchema, { signal });
}

/** 一筆交易的明細：每一次成交，以及進場當下的 Setup 與決策。 */
export function getPaperTrade(
  sessionId: string,
  sequence: number,
  signal?: AbortSignal,
): Promise<PaperTradeDetail> {
  return apiRequest(buildLedgerPath(`trades/${sequence}`, sessionId), paperTradeDetailSchema, {
    signal,
  });
}

/** 到 `as_of` 為止的績效報告（已扣除成本），以及樣本夠不夠的判定。 */
export function getPaperPerformance(sessionId: string, signal?: AbortSignal): Promise<PaperPerformance> {
  return apiRequest(buildLedgerPath("performance", sessionId), paperPerformanceSchema, { signal });
}

/** 一頁訊號（含沒有進場的）；可以只看某一種決定。 */
export function getPaperSignals(
  sessionId: string,
  query: PaperSignalQuery,
  signal?: AbortSignal,
): Promise<PaperPage<PaperSignal>> {
  const path = buildLedgerPath("signals", sessionId, {
    action: query.action,
    limit: query.limit,
    offset: query.offset,
  });
  return apiRequestWithMeta(path, signalListSchema, tradesMetaSchema, { signal });
}

/** 一個訊號的明細：決策與風險限制的每一項檢查、Setup 的依據與模型看到的特徵。 */
export function getPaperSignal(
  sessionId: string,
  setupId: string,
  signal?: AbortSignal,
): Promise<PaperSignalDetail> {
  const path = buildLedgerPath(`signals/${encodeURIComponent(setupId)}`, sessionId);
  return apiRequest(path, paperSignalDetailSchema, { signal });
}

/** 一頁進場單。 */
export function getPaperOrders(
  sessionId: string,
  query: PaperPageQuery,
  signal?: AbortSignal,
): Promise<PaperPage<PaperOrder>> {
  const path = buildLedgerPath("orders", sessionId, { ...query });
  return apiRequestWithMeta(path, orderListSchema, tradesMetaSchema, { signal });
}

/** 一頁交易明細：每一次成交與資金費率結算讓餘額改變了多少。 */
export function getPaperTransactions(
  sessionId: string,
  query: PaperPageQuery,
  signal?: AbortSignal,
): Promise<PaperPage<PaperTransaction>> {
  const path = buildLedgerPath("transactions", sessionId, { ...query });
  return apiRequestWithMeta(path, transactionListSchema, tradesMetaSchema, { signal });
}

/** 權益曲線（最多約 2,000 個點，由舊到新）；第一個點是開始時的資金。 */
export function getPaperEquity(sessionId: string, signal?: AbortSignal): Promise<EquityPoint[]> {
  return apiRequest(buildLedgerPath("equity", sessionId), equityCurveSchema, { signal });
}
