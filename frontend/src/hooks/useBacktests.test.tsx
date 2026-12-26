// @vitest-environment happy-dom
import { renderHook, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, test, vi } from "vitest";

import {
  BACKTEST_JOBS,
  BACKTEST_OPTIONS,
  BACKTEST_PATHS,
  backtestPath,
  EQUITY_POINTS,
  equityPath,
  EXPECTED_R_VARIANT,
  FAILED_JOB,
  GROUP_METRICS,
  groupMetricsPath,
  NOT_READY_RESPONSE,
  PENDING_DETAIL,
  PENDING_JOB,
  RAW_EQUITY,
  RAW_GROUP_METRICS,
  RAW_JOBS,
  RAW_OPTIONS,
  RAW_RULE_DETAIL,
  RAW_TRADE_DETAIL,
  RAW_TRADES_PAGE,
  RULE_DETAIL,
  RULE_JOB,
  RUNNING_JOB,
  TRADE_DETAIL,
  tradePath,
  TRADES,
  TRADES_META,
  tradesPath,
  tradesResponse,
} from "@/test/backtestFixtures";
import { ApiError } from "@/services/apiError";
import { createQueryTestContext } from "@/test/renderWithProviders";
import {
  BACKEND_UNREACHABLE_RESPONSE,
  countRequests,
  stubBackend,
  successResponse,
} from "@/test/stubBackend";
import type { TradeQuery } from "@/types/backtest";

import {
  BACKTEST_ACTIVE_POLL_INTERVAL_MS,
  BACKTEST_QUERY_KEYS,
  BACKTEST_REFRESH_INTERVAL_MS,
  BACKTEST_RETRY_INTERVAL_MS,
  getBacktestDetailRefetchInterval,
  getBacktestRefetchInterval,
  hasActiveBacktests,
  isBacktestActive,
  useBacktest,
  useBacktestEquity,
  useBacktestGroupMetrics,
  useBacktestOptions,
  useBacktests,
  useBacktestTrade,
  useBacktestTrades,
} from "./useBacktests";

const FIRST_PAGE: TradeQuery = { variant: "rule", limit: 25, offset: 0 };
const SECOND_PAGE: TradeQuery = { variant: "rule", limit: 25, offset: 25 };

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("isBacktestActive", () => {
  test.each([
    ["pending", PENDING_JOB],
    ["running", RUNNING_JOB],
  ])("is true for a %s backtest", (_label, job) => {
    expect(isBacktestActive(job)).toBe(true);
  });

  test.each([
    ["a finished backtest", RULE_JOB],
    ["a failed backtest", FAILED_JOB],
    ["a backtest that has not loaded yet", undefined],
  ])("is false for %s", (_label, job) => {
    expect(isBacktestActive(job)).toBe(false);
  });
});

describe("hasActiveBacktests", () => {
  test.each([
    ["a running backtest", [RULE_JOB, RUNNING_JOB]],
    ["a pending backtest", [PENDING_JOB]],
  ])("is true when the list has %s", (_label, jobs) => {
    expect(hasActiveBacktests(jobs)).toBe(true);
  });

  test.each([
    ["every backtest has finished", [RULE_JOB, FAILED_JOB]],
    ["the list is empty", []],
    ["the list has not loaded yet", undefined],
  ])("is false when %s", (_label, jobs) => {
    expect(hasActiveBacktests(jobs)).toBe(false);
  });
});

describe("getBacktestRefetchInterval", () => {
  test("polls every two seconds while a backtest is pending or running", () => {
    expect(getBacktestRefetchInterval(true, false)).toBe(BACKTEST_ACTIVE_POLL_INTERVAL_MS);
    expect(BACKTEST_ACTIVE_POLL_INTERVAL_MS).toBe(2_000);
  });

  test("goes back to once a minute when nothing is in progress", () => {
    expect(getBacktestRefetchInterval(false, false)).toBe(BACKTEST_REFRESH_INTERVAL_MS);
  });

  test("uses the retry interval after a failed request, even with a backtest in progress", () => {
    expect(getBacktestRefetchInterval(true, true)).toBe(BACKTEST_RETRY_INTERVAL_MS);
  });
});

describe("getBacktestDetailRefetchInterval", () => {
  const NOT_FOUND = new ApiError({ code: "NOT_FOUND", message: "找不到回測", status: 404 });
  const UNREACHABLE = new ApiError({ code: "BACKEND_UNREACHABLE", message: "連不上", status: 502 });

  test("stops asking for a backtest that does not exist", () => {
    // 打錯的網址：再問幾次都是 404，不需要每 10 秒打一次後端
    expect(getBacktestDetailRefetchInterval(false, NOT_FOUND)).toBe(false);
  });

  test("keeps retrying after an error that may go away", () => {
    expect(getBacktestDetailRefetchInterval(false, UNREACHABLE)).toBe(BACKTEST_RETRY_INTERVAL_MS);
  });

  test("polls like the list when there is no error", () => {
    expect(getBacktestDetailRefetchInterval(true, null)).toBe(BACKTEST_ACTIVE_POLL_INTERVAL_MS);
    expect(getBacktestDetailRefetchInterval(false, null)).toBe(BACKTEST_REFRESH_INTERVAL_MS);
  });
});

describe("BACKTEST_QUERY_KEYS", () => {
  test("keeps every query of the pages under the prefix the refresh button invalidates", () => {
    const keys = [
      BACKTEST_QUERY_KEYS.options,
      BACKTEST_QUERY_KEYS.jobs,
      BACKTEST_QUERY_KEYS.details,
      BACKTEST_QUERY_KEYS.detail(RULE_JOB.id),
      BACKTEST_QUERY_KEYS.results(RULE_JOB.id),
      BACKTEST_QUERY_KEYS.trades(RULE_JOB.id, FIRST_PAGE),
      BACKTEST_QUERY_KEYS.trade(RULE_JOB.id, "rule", 1),
      BACKTEST_QUERY_KEYS.equity(RULE_JOB.id, "rule"),
      BACKTEST_QUERY_KEYS.groupMetrics(RULE_JOB.id, "rule"),
    ];

    for (const key of keys) {
      expect(key.slice(0, BACKTEST_QUERY_KEYS.all.length)).toEqual(BACKTEST_QUERY_KEYS.all);
    }
  });

  test("keeps the trades, equity and group metrics of a backtest under its results prefix", () => {
    const prefix = BACKTEST_QUERY_KEYS.results(RULE_JOB.id);
    const keys = [
      BACKTEST_QUERY_KEYS.trades(RULE_JOB.id, FIRST_PAGE),
      BACKTEST_QUERY_KEYS.trade(RULE_JOB.id, "rule", 1),
      BACKTEST_QUERY_KEYS.equity(RULE_JOB.id, "rule"),
      BACKTEST_QUERY_KEYS.groupMetrics(RULE_JOB.id, "rule"),
    ];

    for (const key of keys) {
      expect(key.slice(0, prefix.length)).toEqual(prefix);
    }
  });

  test("gives every strategy and every page its own entry", () => {
    expect(BACKTEST_QUERY_KEYS.trades(RULE_JOB.id, FIRST_PAGE)).not.toEqual(
      BACKTEST_QUERY_KEYS.trades(RULE_JOB.id, SECOND_PAGE),
    );
    expect(BACKTEST_QUERY_KEYS.equity(RULE_JOB.id, "rule")).not.toEqual(
      BACKTEST_QUERY_KEYS.equity(RULE_JOB.id, EXPECTED_R_VARIANT),
    );
    expect(BACKTEST_QUERY_KEYS.detail(RULE_JOB.id)).not.toEqual(
      BACKTEST_QUERY_KEYS.detail(PENDING_JOB.id),
    );
  });
});

describe("useBacktestOptions", () => {
  test("reads what can be chosen and the defaults from the backend", async () => {
    stubBackend({ [BACKTEST_PATHS.options]: successResponse(RAW_OPTIONS) });
    const { wrapper } = createQueryTestContext();

    const { result } = renderHook(() => useBacktestOptions(), { wrapper });

    await waitFor(() => expect(result.current.data).toEqual(BACKTEST_OPTIONS));
  });
});

describe("useBacktests", () => {
  test("reads the list of backtests from the backend", async () => {
    stubBackend({ [BACKTEST_PATHS.backtests]: successResponse(RAW_JOBS) });
    const { wrapper } = createQueryTestContext();

    const { result } = renderHook(() => useBacktests(), { wrapper });

    await waitFor(() => expect(result.current.data).toEqual(BACKTEST_JOBS));
  });

  test("reports an unreachable backend once, without retrying", async () => {
    const fetchMock = stubBackend({ [BACKTEST_PATHS.backtests]: BACKEND_UNREACHABLE_RESPONSE });
    const { wrapper } = createQueryTestContext();

    const { result } = renderHook(() => useBacktests(), { wrapper });

    await waitFor(() => expect(result.current.isError).toBe(true));
    expect(result.current.error).toMatchObject({ code: "BACKEND_UNREACHABLE" });
    expect(countRequests(fetchMock, BACKTEST_PATHS.backtests)).toBe(1);
  });
});

describe("useBacktest", () => {
  test("reads one backtest with its reports", async () => {
    stubBackend({ [backtestPath(RULE_DETAIL.id)]: successResponse(RAW_RULE_DETAIL) });
    const { wrapper } = createQueryTestContext();

    const { result } = renderHook(() => useBacktest(RULE_DETAIL.id), { wrapper });

    await waitFor(() => expect(result.current.data).toEqual(RULE_DETAIL));
  });

  test("reads a backtest that has no results yet", async () => {
    stubBackend({ [backtestPath(PENDING_DETAIL.id)]: successResponse(PENDING_DETAIL) });
    const { wrapper } = createQueryTestContext();

    const { result } = renderHook(() => useBacktest(PENDING_DETAIL.id), { wrapper });

    await waitFor(() => expect(result.current.data?.status).toBe("pending"));
    expect(result.current.data?.results).toEqual([]);
  });

  test("reports an unreachable backend once, without retrying", async () => {
    const path = backtestPath(RULE_DETAIL.id);
    const fetchMock = stubBackend({ [path]: BACKEND_UNREACHABLE_RESPONSE });
    const { wrapper } = createQueryTestContext();

    const { result } = renderHook(() => useBacktest(RULE_DETAIL.id), { wrapper });

    await waitFor(() => expect(result.current.isError).toBe(true));
    expect(countRequests(fetchMock, path)).toBe(1);
  });
});

describe("useBacktestTrades", () => {
  test("reads one page of trades with the total that matches", async () => {
    stubBackend({ [tradesPath(RULE_DETAIL.id)]: tradesResponse(RAW_TRADES_PAGE) });
    const { wrapper } = createQueryTestContext();

    const { result } = renderHook(() => useBacktestTrades(RULE_DETAIL.id, FIRST_PAGE), { wrapper });

    await waitFor(() => expect(result.current.data?.data).toEqual(TRADES));
    expect(result.current.data?.meta).toEqual(TRADES_META);
  });

  test("keeps showing the previous page until the next one arrives", async () => {
    stubBackend({
      [tradesPath(RULE_DETAIL.id)]: tradesResponse(RAW_TRADES_PAGE),
      [tradesPath(RULE_DETAIL.id, "variant=rule&limit=25&offset=25")]: tradesResponse({
        data: [],
        meta: { ...TRADES_META, offset: 25 },
      }),
    });
    const { wrapper } = createQueryTestContext();
    const { result, rerender } = renderHook(
      ({ query }) => useBacktestTrades(RULE_DETAIL.id, query),
      { initialProps: { query: FIRST_PAGE }, wrapper },
    );
    await waitFor(() => expect(result.current.data?.data).toEqual(TRADES));

    rerender({ query: SECOND_PAGE });

    expect(result.current.isPlaceholderData).toBe(true);
    expect(result.current.data?.data).toEqual(TRADES);
    await waitFor(() => expect(result.current.isPlaceholderData).toBe(false));
    expect(result.current.data?.data).toEqual([]);
  });

  test("reports that the backtest has no results yet, without retrying", async () => {
    const path = tradesPath(PENDING_JOB.id);
    const fetchMock = stubBackend({ [path]: NOT_READY_RESPONSE });
    const { wrapper } = createQueryTestContext();

    const { result } = renderHook(() => useBacktestTrades(PENDING_JOB.id, FIRST_PAGE), { wrapper });

    await waitFor(() => expect(result.current.isError).toBe(true));
    expect(result.current.error).toMatchObject({ code: "BACKTEST_NOT_READY", status: 409 });
    expect(countRequests(fetchMock, path)).toBe(1);
  });
});

describe("useBacktestTrade", () => {
  test("reads the fills and the setup of one trade", async () => {
    stubBackend({ [tradePath(RULE_DETAIL.id, 1)]: successResponse(RAW_TRADE_DETAIL) });
    const { wrapper } = createQueryTestContext();

    const { result } = renderHook(() => useBacktestTrade(RULE_DETAIL.id, "rule", 1), { wrapper });

    await waitFor(() => expect(result.current.data).toEqual(TRADE_DETAIL));
  });
});

describe("useBacktestEquity", () => {
  test("reads the equity curve of the chosen strategy", async () => {
    stubBackend({ [equityPath(RULE_DETAIL.id)]: successResponse(RAW_EQUITY) });
    const { wrapper } = createQueryTestContext();

    const { result } = renderHook(() => useBacktestEquity(RULE_DETAIL.id, "rule"), { wrapper });

    await waitFor(() => expect(result.current.data).toEqual(EQUITY_POINTS));
  });
});

describe("useBacktestGroupMetrics", () => {
  test("reads the metrics of every group of the chosen strategy", async () => {
    stubBackend({ [groupMetricsPath(RULE_DETAIL.id)]: successResponse(RAW_GROUP_METRICS) });
    const { wrapper } = createQueryTestContext();

    const { result } = renderHook(() => useBacktestGroupMetrics(RULE_DETAIL.id, "rule"), {
      wrapper,
    });

    await waitFor(() => expect(result.current.data).toEqual(GROUP_METRICS));
  });
});
