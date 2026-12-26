// @vitest-environment happy-dom
import { act, renderHook, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, test, vi } from "vitest";

import { ApiError } from "@/services/apiError";
import {
  FIRST_PAGE,
  NEW_SESSION,
  ORDERS_META,
  pageResponse,
  PAPER_EQUITY,
  PAPER_NOT_FOUND_RESPONSE,
  PAPER_OPTIONS,
  PAPER_ORDERS,
  PAPER_PATHS,
  PAPER_PERFORMANCE,
  PAPER_POSITIONS,
  PAPER_SESSIONS,
  PAPER_SIGNALS,
  PAPER_TRADE_DETAIL,
  PAPER_TRADES,
  PAPER_TRANSACTIONS,
  paperLedgerPath,
  paperSessionPath,
  RAW_ORDERS,
  RAW_PAPER_EQUITY,
  RAW_PAPER_OPTIONS,
  RAW_PAPER_TRADE_DETAIL,
  RAW_PAPER_TRADES,
  RAW_PERFORMANCE,
  RAW_POSITION,
  RAW_RUNNING_DETAIL,
  RAW_SIGNAL_DETAIL,
  RAW_SIGNALS,
  RAW_STOPPED_DETAIL,
  RAW_TRANSACTIONS,
  PAPER_TRADES_META,
  RUNNING_DETAIL,
  RUNNING_ID,
  RUNNING_SESSION,
  SIGNAL_DETAIL,
  SIGNALS_META,
  STOPPED_ID,
  STOPPED_SESSION,
  STOPPING_SESSION,
  FAILED_SESSION,
  TRANSACTIONS_META,
} from "@/test/paperFixtures";
import { createQueryTestContext } from "@/test/renderWithProviders";
import {
  BACKEND_UNREACHABLE_RESPONSE,
  countRequests,
  stubBackend,
  successResponse,
  type StubResponse,
} from "@/test/stubBackend";

import {
  getPaperLedgerRefetchInterval,
  getPaperSessionRefetchInterval,
  getPaperSessionsRefetchInterval,
  hasActivePaperSessions,
  isPaperActive,
  PAPER_DEFAULT_POLL_INTERVAL_MS,
  PAPER_IDLE_REFRESH_INTERVAL_MS,
  PAPER_MIN_POLL_INTERVAL_MS,
  PAPER_QUERY_KEYS,
  PAPER_RETRY_INTERVAL_MS,
  resolvePaperPollInterval,
  usePaperEquity,
  usePaperOptions,
  usePaperOrders,
  usePaperPerformance,
  usePaperPositions,
  usePaperSession,
  usePaperSessions,
  usePaperSignal,
  usePaperSignals,
  usePaperTrade,
  usePaperTrades,
  usePaperTransactions,
} from "./usePaperTrading";

const PAGE = { limit: 25, offset: 0 };
const POLL_MS = 30_000;
const NOT_FOUND = new ApiError({ code: "NOT_FOUND", message: "找不到這個模擬交易", status: 404 });
const UNREACHABLE = new ApiError({ code: "BACKEND_UNREACHABLE", message: "連不上", status: 502 });

afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

describe("resolvePaperPollInterval", () => {
  test("polls at half the scheduler's interval", () => {
    expect(resolvePaperPollInterval(60)).toBe(30_000);
    expect(resolvePaperPollInterval(300)).toBe(150_000);
  });

  test("never polls more often than every ten seconds", () => {
    expect(resolvePaperPollInterval(5)).toBe(PAPER_MIN_POLL_INTERVAL_MS);
    expect(resolvePaperPollInterval(20)).toBe(PAPER_MIN_POLL_INTERVAL_MS);
  });

  test.each([undefined, 0, -30, Number.NaN, Number.POSITIVE_INFINITY])(
    "uses the default when the scheduler interval is %s",
    (seconds) => {
      expect(resolvePaperPollInterval(seconds)).toBe(PAPER_DEFAULT_POLL_INTERVAL_MS);
    },
  );
});

describe("which accounts are still in progress", () => {
  test.each([
    [RUNNING_SESSION, true],
    [STOPPING_SESSION, true],
    [STOPPED_SESSION, false],
    [FAILED_SESSION, false],
  ])("$status is in progress: %s", (session, expected) => {
    expect(isPaperActive(session)).toBe(expected);
  });

  test("an account that has not arrived yet is not in progress", () => {
    expect(isPaperActive(undefined)).toBe(false);
  });

  test("the list is in progress when any account is", () => {
    expect(hasActivePaperSessions(PAPER_SESSIONS)).toBe(true);
    expect(hasActivePaperSessions([STOPPED_SESSION, FAILED_SESSION])).toBe(false);
    expect(hasActivePaperSessions(undefined)).toBe(false);
  });
});

describe("refetch intervals", () => {
  test("the list polls while an account is in progress and idles otherwise", () => {
    expect(getPaperSessionsRefetchInterval(true, false, POLL_MS)).toBe(POLL_MS);
    expect(getPaperSessionsRefetchInterval(false, false, POLL_MS)).toBe(
      PAPER_IDLE_REFRESH_INTERVAL_MS,
    );
  });

  test("the list retries sooner after a failure", () => {
    expect(getPaperSessionsRefetchInterval(true, true, POLL_MS)).toBe(PAPER_RETRY_INTERVAL_MS);
  });

  test("one account polls only while it is in progress", () => {
    expect(getPaperSessionRefetchInterval(true, null, POLL_MS)).toBe(POLL_MS);
    expect(getPaperSessionRefetchInterval(false, null, POLL_MS)).toBe(false);
  });

  test("one account retries after a failure that may clear", () => {
    expect(getPaperSessionRefetchInterval(false, UNREACHABLE, POLL_MS)).toBe(PAPER_RETRY_INTERVAL_MS);
  });

  test("one account stops asking once the backend says it does not exist", () => {
    expect(getPaperSessionRefetchInterval(true, NOT_FOUND, POLL_MS)).toBe(false);
  });

  test("the account's data follows the account and stops on not found", () => {
    expect(getPaperLedgerRefetchInterval(POLL_MS, null)).toBe(POLL_MS);
    expect(getPaperLedgerRefetchInterval(POLL_MS, UNREACHABLE)).toBe(POLL_MS);
    expect(getPaperLedgerRefetchInterval(false, null)).toBe(false);
    expect(getPaperLedgerRefetchInterval(POLL_MS, NOT_FOUND)).toBe(false);
  });
});

describe("query keys", () => {
  test("keeps everything of one account under one key so it can be refreshed together", () => {
    const ledger = PAPER_QUERY_KEYS.ledger(RUNNING_ID);
    const keys = [
      PAPER_QUERY_KEYS.positions(RUNNING_ID),
      PAPER_QUERY_KEYS.trades(RUNNING_ID, PAGE),
      PAPER_QUERY_KEYS.trade(RUNNING_ID, 1),
      PAPER_QUERY_KEYS.performance(RUNNING_ID),
      PAPER_QUERY_KEYS.signals(RUNNING_ID, PAGE),
      PAPER_QUERY_KEYS.signal(RUNNING_ID, "setup"),
      PAPER_QUERY_KEYS.orders(RUNNING_ID, PAGE),
      PAPER_QUERY_KEYS.transactions(RUNNING_ID, PAGE),
      PAPER_QUERY_KEYS.equity(RUNNING_ID),
    ];

    for (const key of keys) {
      expect(key.slice(0, ledger.length)).toEqual(ledger);
    }
    expect(new Set(keys.map((key) => JSON.stringify(key))).size).toBe(keys.length);
  });

  test("keeps every query of the page under the page's key", () => {
    for (const key of [
      PAPER_QUERY_KEYS.options,
      PAPER_QUERY_KEYS.sessions,
      PAPER_QUERY_KEYS.session(RUNNING_ID),
      PAPER_QUERY_KEYS.ledger(RUNNING_ID),
    ]) {
      expect(key[0]).toBe(PAPER_QUERY_KEYS.all[0]);
    }
  });
});

describe("reading through the hooks", () => {
  function routes(): Record<string, StubResponse> {
    return {
      [PAPER_PATHS.options]: successResponse(RAW_PAPER_OPTIONS),
      [PAPER_PATHS.sessions]: successResponse(PAPER_SESSIONS),
      [paperSessionPath(RUNNING_ID)]: successResponse(RAW_RUNNING_DETAIL),
      [paperLedgerPath("positions")]: successResponse([RAW_POSITION]),
      [paperLedgerPath("trades", RUNNING_ID, FIRST_PAGE)]: pageResponse(RAW_PAPER_TRADES, PAPER_TRADES_META),
      [paperLedgerPath("trades/1")]: successResponse(RAW_PAPER_TRADE_DETAIL),
      [paperLedgerPath("performance")]: successResponse(RAW_PERFORMANCE),
      [paperLedgerPath("signals", RUNNING_ID, FIRST_PAGE)]: pageResponse(RAW_SIGNALS, SIGNALS_META),
      [paperLedgerPath(`signals/${RAW_SIGNAL_DETAIL.setup_id}`)]: successResponse(RAW_SIGNAL_DETAIL),
      [paperLedgerPath("orders", RUNNING_ID, FIRST_PAGE)]: pageResponse(RAW_ORDERS, ORDERS_META),
      [paperLedgerPath("transactions", RUNNING_ID, FIRST_PAGE)]: pageResponse(
        RAW_TRANSACTIONS,
        TRANSACTIONS_META,
      ),
      [paperLedgerPath("equity")]: successResponse(RAW_PAPER_EQUITY),
    };
  }

  test.each([
    ["the options", () => usePaperOptions(), PAPER_OPTIONS],
    ["the account list", () => usePaperSessions(POLL_MS), PAPER_SESSIONS],
    ["one account", () => usePaperSession(RUNNING_ID, POLL_MS), RUNNING_DETAIL],
    ["open positions", () => usePaperPositions(RUNNING_ID, false), PAPER_POSITIONS],
    [
      "closed trades",
      () => usePaperTrades(RUNNING_ID, PAGE, false),
      { data: PAPER_TRADES, meta: PAPER_TRADES_META },
    ],
    ["one trade", () => usePaperTrade(RUNNING_ID, 1), PAPER_TRADE_DETAIL],
    ["the performance report", () => usePaperPerformance(RUNNING_ID, false), PAPER_PERFORMANCE],
    [
      "signals",
      () => usePaperSignals(RUNNING_ID, PAGE, false),
      { data: PAPER_SIGNALS, meta: SIGNALS_META },
    ],
    ["one signal", () => usePaperSignal(RUNNING_ID, RAW_SIGNAL_DETAIL.setup_id), SIGNAL_DETAIL],
    [
      "entry orders",
      () => usePaperOrders(RUNNING_ID, PAGE, false),
      { data: PAPER_ORDERS, meta: ORDERS_META },
    ],
    [
      "transactions",
      () => usePaperTransactions(RUNNING_ID, PAGE, false),
      { data: PAPER_TRANSACTIONS, meta: TRANSACTIONS_META },
    ],
    ["the equity curve", () => usePaperEquity(RUNNING_ID, false), PAPER_EQUITY],
  ] as const)("reads %s", async (_label, useHook, expected) => {
    stubBackend(routes());
    const { wrapper } = createQueryTestContext();

    const { result } = renderHook(() => useHook(), { wrapper });

    await waitFor(() => expect(result.current.data).toEqual(expected));
  });

  test("reports the backend error without retrying on its own", async () => {
    const fetchMock = stubBackend({ [PAPER_PATHS.sessions]: BACKEND_UNREACHABLE_RESPONSE });
    const { wrapper } = createQueryTestContext();

    const { result } = renderHook(() => usePaperSessions(POLL_MS), { wrapper });

    await waitFor(() => expect(result.current.isError).toBe(true));
    expect(result.current.error).toMatchObject({ code: "BACKEND_UNREACHABLE" });
    expect(countRequests(fetchMock, PAPER_PATHS.sessions)).toBe(1);
  });
});

describe("polling", () => {
  test("keeps asking for an account in progress and stops once it has ended", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const path = paperSessionPath(RUNNING_ID);
    const responses: Record<string, StubResponse> = { [path]: successResponse(RAW_RUNNING_DETAIL) };
    const fetchMock = stubBackend(responses);
    const { wrapper } = createQueryTestContext();
    const { result } = renderHook(() => usePaperSession(RUNNING_ID, POLL_MS), { wrapper });
    await waitFor(() => expect(result.current.data?.status).toBe("running"));

    responses[path] = successResponse({ ...RAW_STOPPED_DETAIL, id: RUNNING_ID });
    await act(() => vi.advanceTimersByTimeAsync(POLL_MS));
    await waitFor(() => expect(result.current.data?.status).toBe("stopped"));

    const requestsWhenEnded = countRequests(fetchMock, path);
    await act(() => vi.advanceTimersByTimeAsync(POLL_MS * 3));

    expect(requestsWhenEnded).toBe(2);
    expect(countRequests(fetchMock, path)).toBe(requestsWhenEnded);
  });

  test("does not poll an account that had already ended", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const path = paperSessionPath(STOPPED_ID);
    const fetchMock = stubBackend({ [path]: successResponse(RAW_STOPPED_DETAIL) });
    const { wrapper } = createQueryTestContext();
    const { result } = renderHook(() => usePaperSession(STOPPED_ID, POLL_MS), { wrapper });
    await waitFor(() => expect(result.current.data?.status).toBe("stopped"));

    await act(() => vi.advanceTimersByTimeAsync(POLL_MS * 3));

    expect(countRequests(fetchMock, path)).toBe(1);
  });

  test("stops asking for an account the backend does not have", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const path = paperSessionPath("missing");
    const fetchMock = stubBackend({ [path]: PAPER_NOT_FOUND_RESPONSE });
    const { wrapper } = createQueryTestContext();
    const { result } = renderHook(() => usePaperSession("missing", POLL_MS), { wrapper });
    await waitFor(() => expect(result.current.isError).toBe(true));

    await act(() => vi.advanceTimersByTimeAsync(PAPER_RETRY_INTERVAL_MS * 3));

    expect(countRequests(fetchMock, path)).toBe(1);
  });

  test("refreshes the account's data at the given interval and not at all when told not to", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const path = paperLedgerPath("positions");
    const fetchMock = stubBackend({ [path]: successResponse([RAW_POSITION]) });
    const { wrapper } = createQueryTestContext();
    const { result, rerender } = renderHook(
      ({ interval }: { interval: number | false }) => usePaperPositions(RUNNING_ID, interval),
      { wrapper, initialProps: { interval: POLL_MS as number | false } },
    );
    await waitFor(() => expect(result.current.data).toEqual(PAPER_POSITIONS));

    await act(() => vi.advanceTimersByTimeAsync(POLL_MS));
    await waitFor(() => expect(countRequests(fetchMock, path)).toBe(2));

    rerender({ interval: false });
    await act(() => vi.advanceTimersByTimeAsync(POLL_MS * 3));

    expect(countRequests(fetchMock, path)).toBe(2);
  });

  test("keeps the list refreshing every minute when no account is in progress", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const fetchMock = stubBackend({ [PAPER_PATHS.sessions]: successResponse([STOPPED_SESSION]) });
    const { wrapper } = createQueryTestContext();
    const { result } = renderHook(() => usePaperSessions(POLL_MS), { wrapper });
    await waitFor(() => expect(result.current.data).toEqual([STOPPED_SESSION]));

    await act(() => vi.advanceTimersByTimeAsync(POLL_MS));
    expect(countRequests(fetchMock, PAPER_PATHS.sessions)).toBe(1);

    await act(() => vi.advanceTimersByTimeAsync(PAPER_IDLE_REFRESH_INTERVAL_MS));
    await waitFor(() => expect(countRequests(fetchMock, PAPER_PATHS.sessions)).toBe(2));
  });

  test("shows the previous page until the next one arrives", async () => {
    const second = paperLedgerPath("trades", RUNNING_ID, "limit=25&offset=25");
    stubBackend({
      [paperLedgerPath("trades", RUNNING_ID, FIRST_PAGE)]: pageResponse(RAW_PAPER_TRADES, PAPER_TRADES_META),
      [second]: pageResponse([], { total: 3, limit: 25, offset: 25 }),
    });
    const { wrapper } = createQueryTestContext();
    const { result, rerender } = renderHook(
      ({ offset }: { offset: number }) => usePaperTrades(RUNNING_ID, { limit: 25, offset }, false),
      { wrapper, initialProps: { offset: 0 } },
    );
    await waitFor(() => expect(result.current.data?.data).toEqual(PAPER_TRADES));

    rerender({ offset: 25 });

    expect(result.current.isPlaceholderData).toBe(true);
    expect(result.current.data?.data).toEqual(PAPER_TRADES);
    await waitFor(() => expect(result.current.data?.data).toEqual([]));
    expect(result.current.isPlaceholderData).toBe(false);
  });

  test("reads a newly started account that has no data yet", async () => {
    stubBackend({ [PAPER_PATHS.sessions]: successResponse([NEW_SESSION]) });
    const { wrapper } = createQueryTestContext();

    const { result } = renderHook(() => usePaperSessions(POLL_MS), { wrapper });

    await waitFor(() => expect(result.current.data?.[0]?.as_of).toBeNull());
  });
});
