import { afterEach, describe, expect, test, vi } from "vitest";

import {
  ALREADY_SUCCEEDED_RESPONSE,
  BACKTEST_JOBS,
  BACKTEST_OPTIONS,
  BACKTEST_PATHS,
  backtestPath,
  backtestRetryPath,
  EQUITY_POINTS,
  equityPath,
  EXPECTED_R_VARIANT,
  FAILED_JOB,
  GROUP_METRICS,
  groupMetricsPath,
  IN_SAMPLE_DETAIL,
  IN_SAMPLE_RESULT,
  NO_TRADES_RESULT,
  NOT_READY_RESPONSE,
  OUT_OF_SAMPLE_DETAIL,
  OUT_OF_SAMPLE_RESULT,
  PENDING_JOB,
  RAW_AI_TRADES_PAGE,
  RAW_EQUITY,
  RAW_GROUP_METRICS,
  RAW_IN_SAMPLE_DETAIL,
  RAW_JOBS,
  RAW_OPTIONS,
  RAW_OUT_OF_SAMPLE_DETAIL,
  RAW_RULE_DETAIL,
  RAW_TRADE_DETAIL,
  RAW_TRADES_PAGE,
  RETRIED_JOB,
  RULE_DETAIL,
  RULE_JOB,
  RULE_RESULT,
  TRADE_DETAIL,
  tradePath,
  TRADES,
  TRADES_META,
  tradesPath,
  tradesResponse,
  UNKNOWN_VARIANT_RESPONSE,
  ZERO_FEE_RESPONSE,
} from "@/test/backtestFixtures";
import { stubBackend, successResponse } from "@/test/stubBackend";
import type { BacktestRequest, TradeQuery } from "@/types/backtest";

import {
  buildTradesPath,
  getBacktest,
  getBacktestEquity,
  getBacktestGroupMetrics,
  getBacktestOptions,
  getBacktests,
  getBacktestTrade,
  getBacktestTrades,
  requestBacktest,
  retryBacktest,
} from "./backtestApi";

const REQUEST: BacktestRequest = {
  name: "rule-2026-all-setups",
  spec: {
    exchange: "okx",
    symbols: ["BTC-USDT-SWAP", "ETH-USDT-SWAP"],
    start: "2026-01-15T00:00:00Z",
    end: "2026-12-25T00:00:00Z",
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

const FIRST_PAGE: TradeQuery = { variant: "rule", limit: 25, offset: 0 };

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("backtest options and jobs", () => {
  test("reads what can be chosen for a backtest through the same-origin proxy", async () => {
    const fetchMock = stubBackend({ [BACKTEST_PATHS.options]: successResponse(RAW_OPTIONS) });

    const options = await getBacktestOptions();

    expect(fetchMock.mock.calls[0][0]).toBe(BACKTEST_PATHS.options);
    expect(fetchMock.mock.calls[0][1]?.method).toBe("GET");
    expect(options).toEqual(BACKTEST_OPTIONS);
  });

  test("keeps the defaults and limits the form is built from", async () => {
    stubBackend({ [BACKTEST_PATHS.options]: successResponse(RAW_OPTIONS) });

    const options = await getBacktestOptions();

    expect(options.defaults.execution).toEqual({
      timeframe: "5m",
      entry_order: "limit",
      maker_fee_pct: 0.02,
      taker_fee_pct: 0.05,
      slippage_pct: 0.02,
      spread_pct: 0.01,
    });
    expect(options.defaults.account).toEqual({
      initial_equity: 10000,
      leverage: 3,
      sizing: { method: "fixed_fractional", risk_pct: 1 },
    });
    expect(options.limits).toEqual({ max_symbols: 10, max_definitions: 12, max_ai_filters: 4 });
    expect(options.dimensions[0]).toBe("overall");
  });

  test("reads the list of backtests with the summary of every strategy", async () => {
    stubBackend({ [BACKTEST_PATHS.backtests]: successResponse(RAW_JOBS) });

    const jobs = await getBacktests();

    expect(jobs).toEqual(BACKTEST_JOBS);
    expect(jobs.map((job) => job.results.length)).toEqual([4, 4, 1]);
  });

  test("rejects a list whose job has a status the page cannot poll on", async () => {
    stubBackend({
      [BACKTEST_PATHS.backtests]: successResponse([{ ...RULE_JOB, status: "paused" }]),
    });

    await expect(getBacktests()).rejects.toMatchObject({ code: "INVALID_RESPONSE" });
  });

  test("posts a new backtest and returns the job the backend created", async () => {
    const fetchMock = stubBackend({
      [BACKTEST_PATHS.backtests]: successResponse(PENDING_JOB, 202),
    });

    const created = await requestBacktest(REQUEST);

    const init = fetchMock.mock.calls[0][1];
    expect(init?.method).toBe("POST");
    expect(JSON.parse(String(init?.body))).toEqual(REQUEST);
    expect(created).toEqual(PENDING_JOB);
  });

  test("never sends an api key from the browser", async () => {
    const fetchMock = stubBackend({
      [BACKTEST_PATHS.backtests]: successResponse(PENDING_JOB, 202),
    });

    await requestBacktest(REQUEST);

    const headers = new Headers(fetchMock.mock.calls[0][1]?.headers);
    expect(headers.has("X-API-Key")).toBe(false);
  });

  test("reports the backend message when a backtest without fees is refused", async () => {
    stubBackend({ [BACKTEST_PATHS.backtests]: ZERO_FEE_RESPONSE });

    await expect(requestBacktest(REQUEST)).rejects.toMatchObject({
      code: "VALIDATION_ERROR",
      status: 422,
      message: "execution.taker_fee_pct 必須大於 0：回測必須包含手續費",
    });
  });

  test("asks the backend to run a failed backtest again", async () => {
    const fetchMock = stubBackend({
      [backtestRetryPath(FAILED_JOB.id)]: successResponse(RETRIED_JOB, 202),
    });

    const retried = await retryBacktest(FAILED_JOB.id);

    expect(fetchMock.mock.calls[0][1]?.method).toBe("POST");
    expect(retried.status).toBe("pending");
  });

  test("reports that a finished backtest cannot be run again", async () => {
    stubBackend({ [backtestRetryPath(RULE_JOB.id)]: ALREADY_SUCCEEDED_RESPONSE });

    await expect(retryBacktest(RULE_JOB.id)).rejects.toMatchObject({
      code: "BACKTEST_ALREADY_SUCCEEDED",
      status: 409,
    });
  });
});

describe("backtest detail", () => {
  test("reads a rule-only backtest with its settings, data source and warnings", async () => {
    stubBackend({ [backtestPath(RULE_DETAIL.id)]: successResponse(RAW_RULE_DETAIL) });

    const detail = await getBacktest(RULE_DETAIL.id);

    expect(detail).toEqual(RULE_DETAIL);
    expect(detail.spec.execution?.taker_fee_pct).toBe(0.05);
    expect(detail.spec.definitions?.map((definition) => definition.name)).toContain(
      "silver_bullet_5m",
    );
    expect(detail.source_data?.symbols?.["BTC-USDT-SWAP"]?.series?.["5m"]?.missing_bars).toBe(0);
    expect(detail.warnings).toHaveLength(2);
  });

  test("keeps the figures of the baseline report as the backend sent them", () => {
    const { metrics } = RULE_RESULT;

    expect(RULE_RESULT.costs_included).toBe(true);
    expect(RULE_RESULT.verdict).toBeNull();
    expect(RULE_RESULT.comparison).toBeNull();
    expect(metrics.trades).toBe(130);
    expect(metrics.total_return_pct).toBeCloseTo(-15.91, 2);
    expect(metrics.max_drawdown_recovered_at).toBeNull();
    expect(metrics.warnings).toEqual([
      "最大回撤限制在 2026-04-12T01:40:00+00:00 觸發，之後沒有再開新倉。",
    ]);
  });

  test("reads a backtest whose ai strategies traded inside the period the model had seen", async () => {
    stubBackend({ [backtestPath(IN_SAMPLE_DETAIL.id)]: successResponse(RAW_IN_SAMPLE_DETAIL) });

    const detail = await getBacktest(IN_SAMPLE_DETAIL.id);

    expect(detail).toEqual(IN_SAMPLE_DETAIL);
    expect(IN_SAMPLE_RESULT.variant).toBe(EXPECTED_R_VARIANT);
    expect(IN_SAMPLE_RESULT.in_sample_trades).toBe(135);
    expect(IN_SAMPLE_RESULT.verdict).toBe("insufficient_data");
    expect(IN_SAMPLE_RESULT.comparison?.all?.verdict).toBeNull();
    expect(IN_SAMPLE_RESULT.comparison?.evidence).toBeNull();
    expect(IN_SAMPLE_RESULT.comparison?.out_of_sample?.selection_lift).toBeNull();
    expect(IN_SAMPLE_RESULT.metrics.warnings).toHaveLength(4);
  });

  test("keeps what could not be computed as null with its reason, never as zero", () => {
    const { metrics } = NO_TRADES_RESULT;

    expect(NO_TRADES_RESULT.trade_count).toBe(0);
    expect(NO_TRADES_RESULT.win_rate).toBeNull();
    expect(NO_TRADES_RESULT.sharpe).toBeNull();
    expect(metrics.win_rate).toBeNull();
    expect(metrics.win_rate_interval).toBeNull();
    expect(metrics.sharpe).toEqual({ value: null, reason: "每日權益沒有波動，比值沒有定義" });
    expect(metrics.long?.average_r).toBeNull();
  });

  test("reads the out-of-sample comparison with the selection lift and its interval", async () => {
    stubBackend({
      [backtestPath(OUT_OF_SAMPLE_DETAIL.id)]: successResponse(RAW_OUT_OF_SAMPLE_DETAIL),
    });

    const detail = await getBacktest(OUT_OF_SAMPLE_DETAIL.id);

    expect(detail).toEqual(OUT_OF_SAMPLE_DETAIL);
    const comparison = OUT_OF_SAMPLE_RESULT.comparison;
    expect(OUT_OF_SAMPLE_RESULT.in_sample_trades).toBe(0);
    expect(comparison?.verdict).toBe("inconclusive");
    expect(comparison?.evidence).toBe("out_of_sample");
    expect(comparison?.out_of_sample?.kept).toBe(24);
    expect(comparison?.out_of_sample?.added).toBe(19);
    expect(comparison?.out_of_sample?.removed?.trades).toBe(82);
    expect(comparison?.out_of_sample?.selection_lift?.mean).toBeCloseTo(0.0827, 4);
  });

  test("treats a report section the backend left out as no data", async () => {
    const [first] = RAW_RULE_DETAIL.results;
    const sparse = { ...RAW_RULE_DETAIL, results: [{ ...first, metrics: {}, comparison: null }] };
    stubBackend({ [backtestPath(RULE_DETAIL.id)]: successResponse(sparse) });

    const detail = await getBacktest(RULE_DETAIL.id);

    expect(detail.results[0]?.metrics.sharpe).toBeNull();
    expect(detail.results[0]?.metrics.monthly_returns).toBeNull();
    expect(detail.results[0]?.metrics.warnings).toBeNull();
  });
});

describe("backtest trades", () => {
  test("asks for the first page of the baseline when nothing is filtered", () => {
    expect(buildTradesPath(RULE_DETAIL.id, FIRST_PAGE)).toBe(tradesPath(RULE_DETAIL.id));
  });

  test("puts every chosen filter on the url under the name the backend expects", () => {
    const path = buildTradesPath(RULE_DETAIL.id, {
      variant: EXPECTED_R_VARIANT,
      symbol: "BTC-USDT-SWAP",
      direction: "short",
      definition: "silver_bullet_5m",
      exitReason: "stop_loss",
      outcome: "loss",
      limit: 25,
      offset: 50,
    });

    const params = new URL(path, "http://localhost").searchParams;
    expect(Object.fromEntries(params)).toEqual({
      variant: EXPECTED_R_VARIANT,
      limit: "25",
      offset: "50",
      symbol: "BTC-USDT-SWAP",
      direction: "short",
      definition: "silver_bullet_5m",
      exit_reason: "stop_loss",
      outcome: "loss",
    });
  });

  test("reads one page of trades together with the total that matches", async () => {
    stubBackend({ [tradesPath(RULE_DETAIL.id)]: tradesResponse(RAW_TRADES_PAGE) });

    const page = await getBacktestTrades(RULE_DETAIL.id, FIRST_PAGE);

    expect(page.data).toEqual(TRADES);
    expect(page.meta).toEqual(TRADES_META);
    expect(page.meta.total).toBe(130);
  });

  test("keeps the model score recorded on each trade of an ai strategy", async () => {
    const query: TradeQuery = { variant: EXPECTED_R_VARIANT, limit: 25, offset: 0 };
    stubBackend({
      [buildTradesPath(OUT_OF_SAMPLE_DETAIL.id, query)]: tradesResponse(RAW_AI_TRADES_PAGE),
    });

    const page = await getBacktestTrades(OUT_OF_SAMPLE_DETAIL.id, query);

    expect(page.data[0]?.scores["expected-r-lgbm v4"]).toBeCloseTo(0.5268, 4);
  });

  test("reports that the backtest has no results yet", async () => {
    stubBackend({ [tradesPath(PENDING_JOB.id)]: NOT_READY_RESPONSE });

    await expect(getBacktestTrades(PENDING_JOB.id, FIRST_PAGE)).rejects.toMatchObject({
      code: "BACKTEST_NOT_READY",
      status: 409,
    });
  });

  test("reads the fills and the setup behind one trade", async () => {
    stubBackend({ [tradePath(RULE_DETAIL.id, 1)]: successResponse(RAW_TRADE_DETAIL) });

    const trade = await getBacktestTrade(RULE_DETAIL.id, "rule", 1);

    expect(trade).toEqual(TRADE_DETAIL);
    expect(trade.fills.map((fill) => fill.kind)).toEqual(["entry", "take_profit"]);
    expect(trade.setup?.conditions?.risk_reward_ok).toBe(true);
    expect(trade.setup?.entry_zone).toEqual({ low: 3287.49, high: 3287.51 });
  });

  test("encodes the strategy code of an ai filter on the url", async () => {
    const fetchMock = stubBackend({
      [tradePath(RULE_DETAIL.id, 1, EXPECTED_R_VARIANT)]: successResponse(RAW_TRADE_DETAIL),
    });

    await getBacktestTrade(RULE_DETAIL.id, EXPECTED_R_VARIANT, 1);

    expect(fetchMock.mock.calls[0][0]).toContain("variant=ai%3Ae081ceec");
  });
});

describe("backtest equity and group metrics", () => {
  test("reads the equity curve of one strategy", async () => {
    stubBackend({ [equityPath(RULE_DETAIL.id)]: successResponse(RAW_EQUITY) });

    const points = await getBacktestEquity(RULE_DETAIL.id, "rule");

    expect(points).toEqual(EQUITY_POINTS);
    expect(points[0]).toEqual({
      time: "2026-01-15T00:00:00Z",
      balance: 10000,
      equity: 10000,
      equity_low: 10000,
      drawdown_pct: 0,
    });
  });

  test("reports a strategy the backtest does not have", async () => {
    stubBackend({ [equityPath(RULE_DETAIL.id, "nope")]: UNKNOWN_VARIANT_RESPONSE });

    await expect(getBacktestEquity(RULE_DETAIL.id, "nope")).rejects.toMatchObject({
      code: "NOT_FOUND",
      status: 404,
    });
  });

  test("reads the metrics of every group across all dimensions", async () => {
    stubBackend({ [groupMetricsPath(RULE_DETAIL.id)]: successResponse(RAW_GROUP_METRICS) });

    const groups = await getBacktestGroupMetrics(RULE_DETAIL.id, "rule");

    expect(groups).toEqual(GROUP_METRICS);
    expect(new Set(groups.map((group) => group.dimension)).size).toBe(9);
    expect(groups.find((group) => group.dimension === "overall")?.trades).toBe(130);
    expect(groups.filter((group) => group.is_small_sample).length).toBeGreaterThan(0);
  });
});
