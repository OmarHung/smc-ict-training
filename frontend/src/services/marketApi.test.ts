import { afterEach, describe, expect, test, vi } from "vitest";

import {
  CAPABILITIES,
  CLOSED_CANDLES,
  COVERAGE,
  MARKET_PATHS,
  MARKET_SYMBOLS,
  QUALITY_REPORTS,
  RUNNING_JOB,
  SYNC_JOBS,
} from "@/test/marketFixtures";
import { stubBackend, successResponse } from "@/test/stubBackend";
import type { CandleQuery, SyncRequest } from "@/types/market";

import { ApiError } from "./apiError";
import {
  buildCandlesPath,
  getCandles,
  getCapabilities,
  getCoverage,
  getMarketSymbols,
  getQualityReports,
  getSyncJobs,
  requestSync,
} from "./marketApi";

const CANDLE_QUERY: CandleQuery = {
  exchange: "okx",
  symbol: "BTC-USDT-SWAP",
  timeframe: "1H",
  limit: 1000,
  includeUnclosed: false,
};

const LATEST_CANDLES_PATH =
  "/api/v1/market/candles?exchange=okx&symbol=BTC-USDT-SWAP&timeframe=1H&limit=1000";

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("market list endpoints", () => {
  test.each([
    ["symbols", MARKET_PATHS.symbols, getMarketSymbols, MARKET_SYMBOLS],
    ["coverage", MARKET_PATHS.coverage, getCoverage, COVERAGE],
    ["quality reports", MARKET_PATHS.qualityReports, getQualityReports, QUALITY_REPORTS],
    ["sync jobs", MARKET_PATHS.syncJobs, getSyncJobs, SYNC_JOBS],
    ["capabilities", MARKET_PATHS.capabilities, getCapabilities, CAPABILITIES],
  ] as const)("reads %s through the same-origin proxy", async (_label, path, request, data) => {
    const fetchMock = stubBackend({ [path]: successResponse(data) });

    const result = await request();

    expect(fetchMock.mock.calls[0][0]).toBe(path);
    expect(fetchMock.mock.calls[0][1]?.method).toBe("GET");
    expect(result).toEqual(data);
  });

  test("keeps the null contract fields of a symbol that was never synced", async () => {
    stubBackend({ [MARKET_PATHS.symbols]: successResponse(MARKET_SYMBOLS) });

    const [, unsynced] = await getMarketSymbols();

    expect(unsynced.tick_size).toBeNull();
    expect(unsynced.spec_synced_at).toBeNull();
  });

  test("accepts a sync job whose data type and mode are not known to the frontend", async () => {
    const job = { ...RUNNING_JOB, data_type: "liquidations", mode: "replay" };
    stubBackend({ [MARKET_PATHS.syncJobs]: successResponse([job]) });

    expect(await getSyncJobs()).toEqual([job]);
  });

  test("rejects a sync job with a status the screen cannot present", async () => {
    stubBackend({
      [MARKET_PATHS.syncJobs]: successResponse([{ ...RUNNING_JOB, status: "paused" }]),
    });

    await expect(getSyncJobs()).rejects.toMatchObject({ code: "INVALID_RESPONSE" });
  });

  test("accepts a quality issue code the frontend has never seen", async () => {
    const issues = [{ open_time: "2026-11-30T23:00:00Z", code: "brand_new_code", message: "…" }];
    const report = { ...QUALITY_REPORTS[1], issues };
    stubBackend({ [MARKET_PATHS.qualityReports]: successResponse([report]) });

    expect((await getQualityReports())[0].issues).toEqual(issues);
  });

  test("raises the error the backend puts in the envelope", async () => {
    const body = {
      success: false,
      data: null,
      error: { code: "INTERNAL_ERROR", message: "伺服器發生未預期的錯誤", details: null },
      meta: null,
    };
    stubBackend({ [MARKET_PATHS.coverage]: { status: 500, body } });

    const error = await getCoverage().catch((caught: unknown) => caught);

    expect(error).toBeInstanceOf(ApiError);
    expect(error).toMatchObject({
      code: "INTERNAL_ERROR",
      message: "伺服器發生未預期的錯誤",
      status: 500,
    });
  });
});

describe("buildCandlesPath", () => {
  test("asks for the newest candles when no range is given", () => {
    expect(buildCandlesPath(CANDLE_QUERY)).toBe(LATEST_CANDLES_PATH);
  });

  test("adds the exclusive upper bound when loading earlier candles", () => {
    const path = buildCandlesPath({ ...CANDLE_QUERY, end: "2026-11-14T00:00:00Z" });

    expect(path).toBe(`${LATEST_CANDLES_PATH}&end=2026-11-14T00%3A00%3A00Z`);
  });

  test("asks for unclosed candles only when they are wanted", () => {
    expect(buildCandlesPath(CANDLE_QUERY)).not.toContain("include_unclosed");
    expect(buildCandlesPath({ ...CANDLE_QUERY, includeUnclosed: true })).toBe(
      `${LATEST_CANDLES_PATH}&include_unclosed=true`,
    );
  });

  test("escapes characters that have a meaning in a query string", () => {
    const path = buildCandlesPath({ ...CANDLE_QUERY, symbol: "A&B=C" });

    expect(path).toContain("symbol=A%26B%3DC");
  });
});

describe("getCandles", () => {
  test("returns the candles of the requested series", async () => {
    const fetchMock = stubBackend({ [LATEST_CANDLES_PATH]: successResponse(CLOSED_CANDLES) });

    const candles = await getCandles(CANDLE_QUERY);

    expect(fetchMock.mock.calls[0][0]).toBe(LATEST_CANDLES_PATH);
    expect(candles).toEqual(CLOSED_CANDLES);
  });

  test("returns an empty list when the series has no candles", async () => {
    stubBackend({ [LATEST_CANDLES_PATH]: successResponse([]) });

    expect(await getCandles(CANDLE_QUERY)).toEqual([]);
  });

  test("rejects a candle whose open time cannot be placed on the time axis", async () => {
    const broken = [{ ...CLOSED_CANDLES[0], open_time: "yesterday" }];
    stubBackend({ [LATEST_CANDLES_PATH]: successResponse(broken) });

    await expect(getCandles(CANDLE_QUERY)).rejects.toMatchObject({ code: "INVALID_RESPONSE" });
  });

  test("passes the abort signal on so an abandoned request can be cancelled", async () => {
    const fetchMock = stubBackend({ [LATEST_CANDLES_PATH]: successResponse(CLOSED_CANDLES) });
    const controller = new AbortController();

    await getCandles(CANDLE_QUERY, controller.signal);

    expect(fetchMock.mock.calls[0][1]?.signal).toBe(controller.signal);
  });
});

describe("requestSync", () => {
  const REQUEST: SyncRequest = {
    exchange: "okx",
    symbols: ["BTC-USDT-SWAP"],
    timeframes: ["1H"],
    data_types: ["candles"],
    mode: "incremental",
  };

  test("posts the request as json and returns the jobs the backend created", async () => {
    const fetchMock = stubBackend({ [MARKET_PATHS.sync]: successResponse([RUNNING_JOB], 202) });

    const jobs = await requestSync(REQUEST);

    const [path, init] = fetchMock.mock.calls[0];
    expect(path).toBe(MARKET_PATHS.sync);
    expect(init?.method).toBe("POST");
    expect(JSON.parse(String(init?.body))).toEqual(REQUEST);
    expect(jobs).toEqual([RUNNING_JOB]);
  });

  test("never sends an admin key from the browser", async () => {
    const fetchMock = stubBackend({ [MARKET_PATHS.sync]: successResponse([RUNNING_JOB], 202) });

    await requestSync(REQUEST);

    const headers = new Headers(fetchMock.mock.calls[0][1]?.headers);
    expect(headers.has("x-api-key")).toBe(false);
    expect(headers.has("authorization")).toBe(false);
  });

  test("raises the validation error with its details", async () => {
    const details = [{ loc: ["body"], msg: "Value error, start 不可以晚於現在", type: "value_error" }];
    const body = {
      success: false,
      data: null,
      error: { code: "VALIDATION_ERROR", message: "請求參數驗證失敗", details },
      meta: null,
    };
    stubBackend({ [MARKET_PATHS.sync]: { status: 422, body } });

    await expect(requestSync(REQUEST)).rejects.toMatchObject({
      code: "VALIDATION_ERROR",
      status: 422,
      details,
    });
  });
});
