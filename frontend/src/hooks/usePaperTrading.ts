import { keepPreviousData, useQuery, type UseQueryResult } from "@tanstack/react-query";

import { ApiError, isNotFoundError } from "@/services/apiError";
import {
  getPaperEquity,
  getPaperOptions,
  getPaperOrders,
  getPaperPerformance,
  getPaperPositions,
  getPaperSession,
  getPaperSessions,
  getPaperSignal,
  getPaperSignals,
  getPaperTrade,
  getPaperTrades,
  getPaperTransactions,
  type PaperPage,
} from "@/services/paperTradingApi";
import type { EquityPoint } from "@/types/backtest";
import type {
  PaperOptions,
  PaperOrder,
  PaperPageQuery,
  PaperPerformance,
  PaperPosition,
  PaperSession,
  PaperSessionDetail,
  PaperSignal,
  PaperSignalDetail,
  PaperSignalQuery,
  PaperStatus,
  PaperTrade,
  PaperTradeDetail,
  PaperTransaction,
} from "@/types/paperTrading";

const ROOT = "paper-trading";

/** 模擬交易各個查詢的 key，重新整理與失效時共用。 */
export const PAPER_QUERY_KEYS = {
  /** 模擬交易頁面讀的所有查詢；「重新整理」用它一次全部重新取得。 */
  all: [ROOT],
  options: [ROOT, "options"],
  sessions: [ROOT, "sessions"],
  session: (sessionId: string) => [ROOT, "session", sessionId],
  /** 一個帳戶底下的所有資料（部位、交易、訊號、進場單、交易明細、權益曲線、績效）。 */
  ledger: (sessionId: string) => [ROOT, "ledger", sessionId],
  positions: (sessionId: string) => [ROOT, "ledger", sessionId, "positions"],
  trades: (sessionId: string, query: PaperPageQuery) => [ROOT, "ledger", sessionId, "trades", query],
  trade: (sessionId: string, sequence: number) => [ROOT, "ledger", sessionId, "trade", sequence],
  performance: (sessionId: string) => [ROOT, "ledger", sessionId, "performance"],
  signals: (sessionId: string, query: PaperSignalQuery) => [
    ROOT,
    "ledger",
    sessionId,
    "signals",
    query,
  ],
  signal: (sessionId: string, setupId: string) => [ROOT, "ledger", sessionId, "signal", setupId],
  orders: (sessionId: string, query: PaperPageQuery) => [ROOT, "ledger", sessionId, "orders", query],
  transactions: (sessionId: string, query: PaperPageQuery) => [
    ROOT,
    "ledger",
    sessionId,
    "transactions",
    query,
  ],
  equity: (sessionId: string) => [ROOT, "ledger", sessionId, "equity"],
} as const;

/** 再怎麼頻繁也不低於這個間隔：帳戶只在 K 線收盤之後才會前進。 */
export const PAPER_MIN_POLL_INTERVAL_MS = 10_000;

/** 還不知道排程多久處理一次（選項還沒有取得）時的輪詢間隔。 */
export const PAPER_DEFAULT_POLL_INTERVAL_MS = 30_000;

/** 沒有帳戶在進行時每分鐘更新一次清單，只用來發現其他來源（CLI、其他分頁）開始的模擬交易。 */
export const PAPER_IDLE_REFRESH_INTERVAL_MS = 60_000;

/** 取得失敗時改用較短的間隔，後端恢復後畫面會自己跟上。 */
export const PAPER_RETRY_INTERVAL_MS = 10_000;

/** 可以選的內容取決於後端的版本與設定，執行期間不會改變；一小時內不重複查詢。 */
const OPTIONS_STALE_TIME_MS = 3_600_000;

const MS_PER_SECOND = 1_000;
const TICKS_PER_POLL = 2;

const ACTIVE_STATUSES: ReadonlySet<PaperStatus> = new Set(["running", "stopping"]);

type SessionStatus = Pick<PaperSession, "status">;

/** 輪詢的間隔；`false` 代表不輪詢（帳戶已經結束）。 */
export type PaperPollInterval = number | false;

/**
 * 帳戶進行中時多久更新一次：排程處理間隔的一半，但不低於 10 秒。
 * 還不知道排程的間隔（或後端給的不是正數）時用預設值。
 */
export function resolvePaperPollInterval(tickIntervalSeconds: number | undefined): number {
  if (
    tickIntervalSeconds === undefined ||
    !Number.isFinite(tickIntervalSeconds) ||
    tickIntervalSeconds <= 0
  ) {
    return PAPER_DEFAULT_POLL_INTERVAL_MS;
  }
  const halfTickMs = (tickIntervalSeconds * MS_PER_SECOND) / TICKS_PER_POLL;
  return Math.max(PAPER_MIN_POLL_INTERVAL_MS, halfTickMs);
}

/** 這個帳戶是否還在進行（進行中，或已要求停止但還沒有平倉）。 */
export function isPaperActive(session: SessionStatus | undefined): boolean {
  return session !== undefined && ACTIVE_STATUSES.has(session.status);
}

/** 清單裡是否還有進行中的帳戶。 */
export function hasActivePaperSessions(sessions: readonly SessionStatus[] | undefined): boolean {
  return sessions?.some(isPaperActive) ?? false;
}

/** 帳戶清單下一次更新的間隔：有帳戶在進行就照輪詢間隔，否則每分鐘一次；失敗時用重試的間隔。 */
export function getPaperSessionsRefetchInterval(
  isActive: boolean,
  hasError: boolean,
  pollIntervalMs: number,
): number {
  if (hasError) {
    return PAPER_RETRY_INTERVAL_MS;
  }
  return isActive ? pollIntervalMs : PAPER_IDLE_REFRESH_INTERVAL_MS;
}

function isMissing(error: unknown): boolean {
  return error instanceof ApiError && isNotFoundError(error);
}

/**
 * 單一帳戶下一次更新的間隔。進行中才輪詢，已經結束的不輪詢（內容不會再變）；
 * 找不到這個帳戶（404）時不再重試，其他的錯誤可能會好，用重試的間隔。
 */
export function getPaperSessionRefetchInterval(
  isActive: boolean,
  error: unknown,
  pollIntervalMs: number,
): PaperPollInterval {
  if (isMissing(error)) {
    return false;
  }
  if (error !== null && error !== undefined) {
    return PAPER_RETRY_INTERVAL_MS;
  }
  return isActive ? pollIntervalMs : false;
}

/** 帳戶底下的資料下一次更新的間隔：跟著帳戶走，找不到（404）時不再重試。 */
export function getPaperLedgerRefetchInterval(
  pollInterval: PaperPollInterval,
  error: unknown,
): PaperPollInterval {
  return isMissing(error) ? false : pollInterval;
}

/** 開始模擬交易時可以選的內容、預設值與上限，以及排程多久處理一次。 */
export function usePaperOptions(): UseQueryResult<PaperOptions> {
  return useQuery({
    queryKey: PAPER_QUERY_KEYS.options,
    queryFn: ({ signal }) => getPaperOptions(signal),
    staleTime: OPTIONS_STALE_TIME_MS,
    retry: false,
  });
}

/** 訂閱帳戶清單。不做自動重試：輪詢本身就是重試。 */
export function usePaperSessions(pollIntervalMs: number): UseQueryResult<PaperSession[]> {
  return useQuery({
    queryKey: PAPER_QUERY_KEYS.sessions,
    queryFn: ({ signal }) => getPaperSessions(signal),
    refetchInterval: (query) =>
      getPaperSessionsRefetchInterval(
        hasActivePaperSessions(query.state.data),
        query.state.status === "error",
        pollIntervalMs,
      ),
    retry: false,
  });
}

/** 一個帳戶的完整內容。進行中時持續更新，結束之後不再輪詢。 */
export function usePaperSession(
  sessionId: string,
  pollIntervalMs: number,
): UseQueryResult<PaperSessionDetail> {
  return useQuery({
    queryKey: PAPER_QUERY_KEYS.session(sessionId),
    queryFn: ({ signal }) => getPaperSession(sessionId, signal),
    refetchInterval: (query) =>
      getPaperSessionRefetchInterval(
        isPaperActive(query.state.data),
        query.state.status === "error" ? query.state.error : null,
        pollIntervalMs,
      ),
    retry: false,
  });
}

type LedgerQueryState = { state: { status: string; error: Error | null } };

/** 帳戶底下各個查詢共用的輪詢設定。 */
function ledgerRefetchInterval(pollInterval: PaperPollInterval) {
  return (query: LedgerQueryState): PaperPollInterval =>
    getPaperLedgerRefetchInterval(
      pollInterval,
      query.state.status === "error" ? query.state.error : null,
    );
}

/** 還持有的部位。 */
export function usePaperPositions(
  sessionId: string,
  pollInterval: PaperPollInterval,
): UseQueryResult<PaperPosition[]> {
  return useQuery({
    queryKey: PAPER_QUERY_KEYS.positions(sessionId),
    queryFn: ({ signal }) => getPaperPositions(sessionId, signal),
    refetchInterval: ledgerRefetchInterval(pollInterval),
    retry: false,
  });
}

/**
 * 一頁已經出場的交易。換頁時，新的一頁回來之前繼續顯示上一頁（`isPlaceholderData` 為 true），
 * 表格與分頁不會閃成空白。
 */
export function usePaperTrades(
  sessionId: string,
  query: PaperPageQuery,
  pollInterval: PaperPollInterval,
): UseQueryResult<PaperPage<PaperTrade>> {
  return useQuery({
    queryKey: PAPER_QUERY_KEYS.trades(sessionId, query),
    queryFn: ({ signal }) => getPaperTrades(sessionId, query, signal),
    placeholderData: keepPreviousData,
    refetchInterval: ledgerRefetchInterval(pollInterval),
    retry: false,
  });
}

/** 一筆交易的明細。已經出場的交易不會再變，所以不重新取得。 */
export function usePaperTrade(sessionId: string, sequence: number): UseQueryResult<PaperTradeDetail> {
  return useQuery({
    queryKey: PAPER_QUERY_KEYS.trade(sessionId, sequence),
    queryFn: ({ signal }) => getPaperTrade(sessionId, sequence, signal),
    staleTime: Number.POSITIVE_INFINITY,
    retry: false,
  });
}

/** 到 `as_of` 為止的績效報告。 */
export function usePaperPerformance(
  sessionId: string,
  pollInterval: PaperPollInterval,
): UseQueryResult<PaperPerformance> {
  return useQuery({
    queryKey: PAPER_QUERY_KEYS.performance(sessionId),
    queryFn: ({ signal }) => getPaperPerformance(sessionId, signal),
    refetchInterval: ledgerRefetchInterval(pollInterval),
    retry: false,
  });
}

/** 一頁訊號（含沒有進場的）。 */
export function usePaperSignals(
  sessionId: string,
  query: PaperSignalQuery,
  pollInterval: PaperPollInterval,
): UseQueryResult<PaperPage<PaperSignal>> {
  return useQuery({
    queryKey: PAPER_QUERY_KEYS.signals(sessionId, query),
    queryFn: ({ signal }) => getPaperSignals(sessionId, query, signal),
    placeholderData: keepPreviousData,
    refetchInterval: ledgerRefetchInterval(pollInterval),
    retry: false,
  });
}

/** 一個訊號的明細。決策記錄下來之後不會再變，所以不重新取得。 */
export function usePaperSignal(sessionId: string, setupId: string): UseQueryResult<PaperSignalDetail> {
  return useQuery({
    queryKey: PAPER_QUERY_KEYS.signal(sessionId, setupId),
    queryFn: ({ signal }) => getPaperSignal(sessionId, setupId, signal),
    staleTime: Number.POSITIVE_INFINITY,
    retry: false,
  });
}

/** 一頁進場單。 */
export function usePaperOrders(
  sessionId: string,
  query: PaperPageQuery,
  pollInterval: PaperPollInterval,
): UseQueryResult<PaperPage<PaperOrder>> {
  return useQuery({
    queryKey: PAPER_QUERY_KEYS.orders(sessionId, query),
    queryFn: ({ signal }) => getPaperOrders(sessionId, query, signal),
    placeholderData: keepPreviousData,
    refetchInterval: ledgerRefetchInterval(pollInterval),
    retry: false,
  });
}

/** 一頁交易明細（成交與資金費率結算）。 */
export function usePaperTransactions(
  sessionId: string,
  query: PaperPageQuery,
  pollInterval: PaperPollInterval,
): UseQueryResult<PaperPage<PaperTransaction>> {
  return useQuery({
    queryKey: PAPER_QUERY_KEYS.transactions(sessionId, query),
    queryFn: ({ signal }) => getPaperTransactions(sessionId, query, signal),
    placeholderData: keepPreviousData,
    refetchInterval: ledgerRefetchInterval(pollInterval),
    retry: false,
  });
}

/** 權益曲線。 */
export function usePaperEquity(
  sessionId: string,
  pollInterval: PaperPollInterval,
): UseQueryResult<EquityPoint[]> {
  return useQuery({
    queryKey: PAPER_QUERY_KEYS.equity(sessionId),
    queryFn: ({ signal }) => getPaperEquity(sessionId, signal),
    refetchInterval: ledgerRefetchInterval(pollInterval),
    retry: false,
  });
}
