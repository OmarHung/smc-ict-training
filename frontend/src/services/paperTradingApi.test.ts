import { afterEach, describe, expect, test, vi } from "vitest";

import {
  ALREADY_RUNNING_RESPONSE,
  commandResponse,
  FIRST_PAGE,
  NEW_ID,
  NEW_SESSION,
  NOT_ACTIVE_RESPONSE,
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
  PAPER_TRADES_META,
  PAPER_TRANSACTIONS,
  PAPER_VALIDATION_RESPONSE,
  paperLedgerPath,
  paperSessionPath,
  RAW_EMPTY_PERFORMANCE,
  RAW_NEW_DETAIL,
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
  RAW_TRANSACTIONS,
  RUNNING_DETAIL,
  RUNNING_ID,
  RUNNING_SESSION,
  SIGNAL_DETAIL,
  SIGNALS_META,
  STOPPING_SESSION,
  TOO_MANY_SESSIONS_RESPONSE,
  TRANSACTIONS_META,
} from "@/test/paperFixtures";
import { countRequests, stubBackend, successResponse } from "@/test/stubBackend";
import type { PaperStartRequest } from "@/types/paperTrading";

import {
  buildLedgerPath,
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
  PAPER_SESSION_LIMIT,
  startPaperTrading,
  stopPaperTrading,
} from "./paperTradingApi";

const PAGE = { limit: 25, offset: 0 };

const REQUEST: PaperStartRequest = {
  name: "paper-new",
  max_days: 30,
  spec: {
    exchange: "okx",
    symbols: ["BTC-USDT-SWAP"],
    definitions: ["silver_bullet_5m"],
    execution: {
      timeframe: "5m",
      entry_order: "limit",
      maker_fee_pct: 0.02,
      taker_fee_pct: 0.05,
      slippage_pct: 0.02,
      spread_pct: 0.01,
    },
    account: {
      initial_equity: 10000,
      leverage: 3,
      sizing: { method: "fixed_fractional", risk_pct: 1 },
    },
    risk: {
      max_leverage: 5,
      max_daily_loss_pct: 3,
      max_drawdown_pct: 20,
      max_open_positions: 3,
      max_total_exposure_pct: 300,
      max_consecutive_losses: 4,
    },
  },
};

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("buildLedgerPath", () => {
  test("always names the account so the backend cannot pick a different one", () => {
    expect(buildLedgerPath("positions", RUNNING_ID)).toBe(
      `/api/v1/paper-trading/positions?session_id=${RUNNING_ID}`,
    );
  });

  test("adds the conditions that were given and leaves out the ones that were not", () => {
    const path = buildLedgerPath("signals", RUNNING_ID, { action: undefined, limit: 25, offset: 50 });

    expect(path).toBe(`/api/v1/paper-trading/signals?session_id=${RUNNING_ID}&limit=25&offset=50`);
  });
});

describe("reading", () => {
  test("reads the options", async () => {
    stubBackend({ [PAPER_PATHS.options]: successResponse(RAW_PAPER_OPTIONS) });

    expect(await getPaperOptions()).toEqual(PAPER_OPTIONS);
  });

  test("reads the account list", async () => {
    stubBackend({ [PAPER_PATHS.sessions]: successResponse(PAPER_SESSIONS) });

    expect(await getPaperSessions()).toEqual(PAPER_SESSIONS);
  });

  test("asks for the 50 most recent accounts by name, not by the backend's default", async () => {
    const fetchMock = stubBackend({
      "/api/v1/paper-trading/sessions?limit=50": successResponse(PAPER_SESSIONS),
    });

    await getPaperSessions();

    expect(PAPER_SESSION_LIMIT).toBe(50);
    expect(countRequests(fetchMock, "/api/v1/paper-trading/sessions?limit=50")).toBe(1);
  });

  test("reads one account with its snapshot and performance report", async () => {
    stubBackend({ [paperSessionPath(RUNNING_ID)]: successResponse(RAW_RUNNING_DETAIL) });

    expect(await getPaperSession(RUNNING_ID)).toEqual(RUNNING_DETAIL);
  });

  test("keeps a missing snapshot and report as no data instead of zeros", async () => {
    stubBackend({ [paperSessionPath(NEW_ID)]: successResponse(RAW_NEW_DETAIL) });

    const detail = await getPaperSession(NEW_ID);

    expect(detail.snapshot).toBeNull();
    expect(detail.performance).toBeNull();
    expect(detail.as_of).toBeNull();
  });

  test("treats fields missing from the stored snapshot as no data", async () => {
    const sparse = { ...RAW_RUNNING_DETAIL, snapshot: { balance: 10120.5, exposure: {} } };
    stubBackend({ [paperSessionPath(RUNNING_ID)]: successResponse(sparse) });

    const { snapshot } = await getPaperSession(RUNNING_ID);

    expect(snapshot?.balance).toBe(10120.5);
    expect(snapshot?.equity).toBeNull();
    expect(snapshot?.exposure?.items).toBeNull();
    expect(snapshot?.risk).toBeNull();
  });

  test("rejects a status it does not know rather than guessing whether to poll", async () => {
    const odd = { ...RAW_RUNNING_DETAIL, status: "paused" };
    stubBackend({ [paperSessionPath(RUNNING_ID)]: successResponse(odd) });

    await expect(getPaperSession(RUNNING_ID)).rejects.toMatchObject({ code: "INVALID_RESPONSE" });
  });

  test("reports that the account does not exist", async () => {
    stubBackend({ [paperSessionPath("missing")]: PAPER_NOT_FOUND_RESPONSE });

    await expect(getPaperSession("missing")).rejects.toMatchObject({ code: "NOT_FOUND", status: 404 });
  });

  test("reads the open positions", async () => {
    stubBackend({ [paperLedgerPath("positions")]: successResponse([RAW_POSITION]) });

    expect(await getPaperPositions(RUNNING_ID)).toEqual(PAPER_POSITIONS);
  });

  test("reads a page of closed trades with the total", async () => {
    stubBackend({
      [paperLedgerPath("trades", RUNNING_ID, FIRST_PAGE)]: pageResponse(
        RAW_PAPER_TRADES,
        PAPER_TRADES_META,
      ),
    });

    expect(await getPaperTrades(RUNNING_ID, PAGE)).toEqual({
      data: PAPER_TRADES,
      meta: PAPER_TRADES_META,
    });
  });

  test("reads one trade with its fills and the decision behind it", async () => {
    stubBackend({ [paperLedgerPath("trades/1")]: successResponse(RAW_PAPER_TRADE_DETAIL) });

    expect(await getPaperTrade(RUNNING_ID, 1)).toEqual(PAPER_TRADE_DETAIL);
  });

  test("reads the performance report", async () => {
    stubBackend({ [paperLedgerPath("performance")]: successResponse(RAW_PERFORMANCE) });

    expect(await getPaperPerformance(RUNNING_ID)).toEqual(PAPER_PERFORMANCE);
  });

  test("keeps an empty performance report empty", async () => {
    stubBackend({ [paperLedgerPath("performance", NEW_ID)]: successResponse(RAW_EMPTY_PERFORMANCE) });

    const performance = await getPaperPerformance(NEW_ID);

    expect(performance).toMatchObject({ as_of: null, snapshot: null, metrics: null });
    expect(performance.is_small_sample).toBe(true);
  });

  test("reads a page of signals", async () => {
    stubBackend({
      [paperLedgerPath("signals", RUNNING_ID, FIRST_PAGE)]: pageResponse(RAW_SIGNALS, SIGNALS_META),
    });

    expect(await getPaperSignals(RUNNING_ID, PAGE)).toEqual({ data: PAPER_SIGNALS, meta: SIGNALS_META });
  });

  test("asks the backend to filter signals by decision", async () => {
    const path = paperLedgerPath("signals", RUNNING_ID, `action=reject&${FIRST_PAGE}`);
    const fetchMock = stubBackend({ [path]: pageResponse([], { total: 0, limit: 25, offset: 0 }) });

    const page = await getPaperSignals(RUNNING_ID, { ...PAGE, action: "reject" });

    expect(page.data).toEqual([]);
    expect(fetchMock).toHaveBeenCalledWith(path, expect.anything());
  });

  test("reads one signal with every check", async () => {
    const path = paperLedgerPath(`signals/${RAW_SIGNAL_DETAIL.setup_id}`);
    stubBackend({ [path]: successResponse(RAW_SIGNAL_DETAIL) });

    expect(await getPaperSignal(RUNNING_ID, RAW_SIGNAL_DETAIL.setup_id)).toEqual(SIGNAL_DETAIL);
  });

  test("reads a page of entry orders", async () => {
    stubBackend({
      [paperLedgerPath("orders", RUNNING_ID, FIRST_PAGE)]: pageResponse(RAW_ORDERS, ORDERS_META),
    });

    expect(await getPaperOrders(RUNNING_ID, PAGE)).toEqual({ data: PAPER_ORDERS, meta: ORDERS_META });
  });

  test("reads a page of transactions", async () => {
    stubBackend({
      [paperLedgerPath("transactions", RUNNING_ID, FIRST_PAGE)]: pageResponse(
        RAW_TRANSACTIONS,
        TRANSACTIONS_META,
      ),
    });

    expect(await getPaperTransactions(RUNNING_ID, PAGE)).toEqual({
      data: PAPER_TRANSACTIONS,
      meta: TRANSACTIONS_META,
    });
  });

  test("reads the equity curve", async () => {
    stubBackend({ [paperLedgerPath("equity")]: successResponse(RAW_PAPER_EQUITY) });

    expect(await getPaperEquity(RUNNING_ID)).toEqual(PAPER_EQUITY);
  });
});

describe("startPaperTrading", () => {
  test("posts the request and returns the account with whether the worker was notified", async () => {
    const fetchMock = stubBackend({ [PAPER_PATHS.start]: commandResponse(NEW_SESSION, 201) });

    const result = await startPaperTrading(REQUEST);

    expect(result).toEqual({ data: NEW_SESSION, meta: { dispatched: true } });
    const [, init] = fetchMock.mock.calls[0]!;
    expect(init?.method).toBe("POST");
    expect(JSON.parse(String(init?.body))).toEqual(REQUEST);
  });

  test.each([
    ["the settings break a rule", PAPER_VALIDATION_RESPONSE, "VALIDATION_ERROR", 422],
    ["one with the same name is running", ALREADY_RUNNING_RESPONSE, "PAPER_SESSION_ALREADY_RUNNING", 409],
    ["too many are running", TOO_MANY_SESSIONS_RESPONSE, "TOO_MANY_PAPER_SESSIONS", 429],
  ])("reports the backend's own error when %s", async (_label, response, code, status) => {
    stubBackend({ [PAPER_PATHS.start]: response });

    await expect(startPaperTrading(REQUEST)).rejects.toMatchObject({ code, status });
  });
});

describe("stopPaperTrading", () => {
  test("names the account to stop and returns it as stopping", async () => {
    const fetchMock = stubBackend({ [PAPER_PATHS.stop]: commandResponse(STOPPING_SESSION, 202, false) });

    const result = await stopPaperTrading(RUNNING_ID);

    expect(result).toEqual({ data: STOPPING_SESSION, meta: { dispatched: false } });
    const [, init] = fetchMock.mock.calls[0]!;
    expect(init?.method).toBe("POST");
    expect(JSON.parse(String(init?.body))).toEqual({ session_id: RUNNING_SESSION.id });
  });

  test("reports that an account that has ended cannot be stopped", async () => {
    stubBackend({ [PAPER_PATHS.stop]: NOT_ACTIVE_RESPONSE });

    await expect(stopPaperTrading(RUNNING_ID)).rejects.toMatchObject({
      code: "PAPER_SESSION_NOT_ACTIVE",
      status: 409,
    });
  });
});
