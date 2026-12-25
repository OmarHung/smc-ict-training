import { afterEach, describe, expect, test, vi } from "vitest";

import {
  ANALYSIS_PATHS,
  ANALYSIS_RUNS,
  DEALING_RANGES,
  errorResponse,
  FAILED_RUN,
  FAIR_VALUE_GAPS,
  LIQUIDITY,
  NO_ANALYSIS_RESPONSE,
  ORDER_BLOCKS,
  PENDING_RUN,
  RESULT_META,
  resultResponse,
  RETRIED_RUN,
  retryPath,
  RUN_DETAIL,
  runDetailPath,
  SESSIONS,
  SNAPSHOT,
  STRUCTURE,
  SUCCEEDED_RUN,
  TRUNCATED_META,
} from "@/test/analysisFixtures";
import { stubBackend, successResponse } from "@/test/stubBackend";
import type { AnalysisRequest, ResultQuery } from "@/types/analysis";

import {
  buildResultPath,
  buildSnapshotPath,
  getAnalysisRun,
  getAnalysisRuns,
  getDealingRanges,
  getFairValueGaps,
  getLiquidity,
  getOrderBlocks,
  getSessions,
  getSnapshot,
  getStructure,
  requestAnalysis,
  retryAnalysisRun,
} from "./analysisApi";
import { ApiError } from "./apiError";

const QUERY: ResultQuery = {
  exchange: "okx",
  symbol: "BTC-USDT-SWAP",
  timeframe: "1H",
  limit: 5000,
};

const BASE_QUERY_STRING = "exchange=okx&symbol=BTC-USDT-SWAP&timeframe=1H&limit=5000";

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("analysis runs", () => {
  test("reads the list of runs through the same-origin proxy", async () => {
    const fetchMock = stubBackend({ [ANALYSIS_PATHS.runs]: successResponse(ANALYSIS_RUNS) });

    const runs = await getAnalysisRuns();

    expect(fetchMock.mock.calls[0][0]).toBe(ANALYSIS_PATHS.runs);
    expect(fetchMock.mock.calls[0][1]?.method).toBe("GET");
    expect(runs).toEqual(ANALYSIS_RUNS);
  });

  test("keeps the empty fields of a run that has not started", async () => {
    stubBackend({ [ANALYSIS_PATHS.runs]: successResponse([PENDING_RUN]) });

    const [run] = await getAnalysisRuns();

    expect(run.analysed_until).toBeNull();
    expect(run.result_counts).toBeNull();
    expect(run.summary).toBeNull();
  });

  test("accepts result counts and summary values the frontend has never seen", async () => {
    const run = {
      ...SUCCEEDED_RUN,
      result_counts: { ...SUCCEEDED_RUN.result_counts, judas_swings: 4 },
      summary: { ...SUCCEEDED_RUN.summary, bias: "ranging" },
    };
    stubBackend({ [ANALYSIS_PATHS.runs]: successResponse([run]) });

    expect(await getAnalysisRuns()).toEqual([run]);
  });

  test("rejects a run with a status the screen cannot present", async () => {
    stubBackend({
      [ANALYSIS_PATHS.runs]: successResponse([{ ...SUCCEEDED_RUN, status: "cancelled" }]),
    });

    await expect(getAnalysisRuns()).rejects.toMatchObject({ code: "INVALID_RESPONSE" });
  });

  test("reads one run together with the configuration it used", async () => {
    const path = runDetailPath(RUN_DETAIL.id);
    const fetchMock = stubBackend({ [path]: successResponse(RUN_DETAIL) });

    const run = await getAnalysisRun(RUN_DETAIL.id);

    expect(fetchMock.mock.calls[0][0]).toBe(path);
    expect(run.config).toEqual(RUN_DETAIL.config);
  });

  test("escapes the run id so it cannot change the path", async () => {
    const fetchMock = stubBackend({});

    await getAnalysisRun("../market/sync").catch(() => undefined);

    expect(fetchMock.mock.calls[0][0]).toBe("/api/v1/analysis/runs/..%2Fmarket%2Fsync");
  });

  test("passes the abort signal on so an abandoned request can be cancelled", async () => {
    const fetchMock = stubBackend({ [ANALYSIS_PATHS.runs]: successResponse(ANALYSIS_RUNS) });
    const controller = new AbortController();

    await getAnalysisRuns(controller.signal);

    expect(fetchMock.mock.calls[0][1]?.signal).toBe(controller.signal);
  });
});

describe("requestAnalysis", () => {
  const REQUEST: AnalysisRequest = {
    exchange: "okx",
    symbol: "BTC-USDT-SWAP",
    timeframes: ["1H", "4H"],
    config: { fvg: { min_size_atr: 0.5 } },
  };

  test("posts the request as json and returns the runs the backend created", async () => {
    const fetchMock = stubBackend({ [ANALYSIS_PATHS.run]: successResponse([PENDING_RUN], 202) });

    const runs = await requestAnalysis(REQUEST);

    const [path, init] = fetchMock.mock.calls[0];
    expect(path).toBe(ANALYSIS_PATHS.run);
    expect(init?.method).toBe("POST");
    expect(JSON.parse(String(init?.body))).toEqual(REQUEST);
    expect(runs).toEqual([PENDING_RUN]);
  });

  test("never sends an admin key from the browser", async () => {
    const fetchMock = stubBackend({ [ANALYSIS_PATHS.run]: successResponse([PENDING_RUN], 202) });

    await requestAnalysis(REQUEST);

    const headers = new Headers(fetchMock.mock.calls[0][1]?.headers);
    expect(headers.has("x-api-key")).toBe(false);
    expect(headers.has("authorization")).toBe(false);
  });

  test.each([
    [422, "NO_CANDLES", "BTC-USDT-SWAP 1H 在指定的範圍內沒有已收盤的 K 線，請先同步市場資料"],
    [422, "TOO_MANY_BARS", "BTC-USDT-SWAP 5m 在範圍內有 103305 根 K 線，超過單次分析的上限"],
    [503, "DISPATCH_FAILED", "1 個分析無法派送到背景工作佇列"],
    [401, "UNAUTHORIZED", "缺少或無效的 X-API-Key"],
  ])("raises the backend's %i %s error as it was worded", async (status, code, message) => {
    stubBackend({ [ANALYSIS_PATHS.run]: errorResponse(status, code, message) });

    const error = await requestAnalysis(REQUEST).catch((caught: unknown) => caught);

    expect(error).toBeInstanceOf(ApiError);
    expect(error).toMatchObject({ code, message, status });
  });
});

describe("retryAnalysisRun", () => {
  test("posts to the retry endpoint of the run, without a body, and returns the run", async () => {
    const path = retryPath(FAILED_RUN.id);
    const fetchMock = stubBackend({ [path]: successResponse(RETRIED_RUN, 202) });

    const run = await retryAnalysisRun(FAILED_RUN.id);

    const [requested, init] = fetchMock.mock.calls[0];
    expect(requested).toBe(path);
    expect(init?.method).toBe("POST");
    expect(init?.body).toBeUndefined();
    expect(run).toEqual(RETRIED_RUN);
  });

  test("never sends an admin key from the browser", async () => {
    const fetchMock = stubBackend({
      [retryPath(FAILED_RUN.id)]: successResponse(RETRIED_RUN, 202),
    });

    await retryAnalysisRun(FAILED_RUN.id);

    const headers = new Headers(fetchMock.mock.calls[0][1]?.headers);
    expect(headers.has("x-api-key")).toBe(false);
    expect(headers.has("authorization")).toBe(false);
  });

  test("escapes the run id so it cannot change the path", async () => {
    const fetchMock = stubBackend({
      "/api/v1/analysis/runs/..%2Frun/retry": successResponse(RETRIED_RUN, 202),
    });

    await retryAnalysisRun("../run");

    expect(fetchMock).toHaveBeenCalledOnce();
  });

  test.each([
    [409, "RUN_ALREADY_SUCCEEDED", "這次分析已經完成，不能重新執行"],
    [404, "NOT_FOUND", "找不到分析 33333333-cccc-4ccc-8ccc-333333333333"],
    [503, "DISPATCH_FAILED", "1 個分析無法派送到背景工作佇列"],
    [401, "UNAUTHORIZED", "缺少或無效的 X-API-Key"],
  ])("raises the backend's %i %s error as it was worded", async (status, code, message) => {
    stubBackend({ [retryPath(FAILED_RUN.id)]: errorResponse(status, code, message) });

    const error = await retryAnalysisRun(FAILED_RUN.id).catch((caught: unknown) => caught);

    expect(error).toBeInstanceOf(ApiError);
    expect(error).toMatchObject({ code, message, status });
  });
});

describe("buildResultPath", () => {
  test("asks for the latest completed run when no run is named", () => {
    expect(buildResultPath("fvg", QUERY)).toBe(`/api/v1/analysis/fvg?${BASE_QUERY_STRING}`);
  });

  test("pins the run and the window when they are given", () => {
    const path = buildResultPath("structure", {
      ...QUERY,
      runId: RESULT_META.run_id,
      start: "2026-12-25T12:00:00.000Z",
      end: "2026-12-25T15:00:01.000Z",
    });

    expect(path).toBe(
      `/api/v1/analysis/structure?${BASE_QUERY_STRING}&run_id=${RESULT_META.run_id}` +
        "&start=2026-12-25T12%3A00%3A00.000Z&end=2026-12-25T15%3A00%3A01.000Z",
    );
  });

  test("escapes characters that have a meaning in a query string", () => {
    expect(buildResultPath("liquidity", { ...QUERY, symbol: "A&B=C" })).toContain(
      "symbol=A%26B%3DC",
    );
  });
});

describe("result queries", () => {
  test.each([
    ["structure", getStructure, STRUCTURE],
    ["liquidity", getLiquidity, LIQUIDITY],
    ["order-blocks", getOrderBlocks, ORDER_BLOCKS],
    ["fvg", getFairValueGaps, FAIR_VALUE_GAPS],
    ["premium-discount", getDealingRanges, DEALING_RANGES],
    ["sessions", getSessions, SESSIONS],
  ] as const)("reads %s with the run it was computed by", async (endpoint, request, data) => {
    const path = buildResultPath(endpoint, QUERY);
    const fetchMock = stubBackend({ [path]: resultResponse(data) });

    const result = await request(QUERY);

    expect(fetchMock.mock.calls[0][0]).toBe(path);
    expect(result).toEqual({ data, meta: RESULT_META });
  });

  test("raises the 404 the backend answers while no analysis has completed", async () => {
    stubBackend({ [buildResultPath("fvg", QUERY)]: NO_ANALYSIS_RESPONSE });

    await expect(getFairValueGaps(QUERY)).rejects.toMatchObject({
      code: "NOT_FOUND",
      status: 404,
      message: "BTC-USDT-SWAP 1H 尚未有完成的分析，請先以 POST /analysis/run 建立",
    });
  });

  test("says when the backend returned only the newest results because of the limit", async () => {
    stubBackend({
      [buildResultPath("fvg", QUERY)]: resultResponse(FAIR_VALUE_GAPS, TRUNCATED_META),
    });

    const result = await getFairValueGaps(QUERY);

    expect(result.meta.truncated).toBe(true);
  });

  test("rejects a result that does not say whether it was truncated", async () => {
    const metaWithoutFlag = Object.fromEntries(
      Object.entries(RESULT_META).filter(([field]) => field !== "truncated"),
    );
    const body = { success: true, data: FAIR_VALUE_GAPS, error: null, meta: metaWithoutFlag };
    stubBackend({ [buildResultPath("fvg", QUERY)]: { status: 200, body } });

    await expect(getFairValueGaps(QUERY)).rejects.toMatchObject({ code: "INVALID_RESPONSE" });
  });

  test("rejects a result that does not say which run computed it", async () => {
    stubBackend({ [buildResultPath("fvg", QUERY)]: successResponse(FAIR_VALUE_GAPS) });

    await expect(getFairValueGaps(QUERY)).rejects.toMatchObject({ code: "INVALID_RESPONSE" });
  });

  test("rejects a zone whose time cannot be placed on the time axis", async () => {
    const broken = [{ ...FAIR_VALUE_GAPS[0], candle_time: "yesterday" }];
    stubBackend({ [buildResultPath("fvg", QUERY)]: resultResponse(broken) });

    await expect(getFairValueGaps(QUERY)).rejects.toMatchObject({ code: "INVALID_RESPONSE" });
  });

  test("rejects a structure break of a kind the chart cannot draw", async () => {
    const broken = { ...STRUCTURE, breaks: [{ ...STRUCTURE.breaks[0], kind: "sms" }] };
    stubBackend({ [buildResultPath("structure", QUERY)]: resultResponse(broken) });

    await expect(getStructure(QUERY)).rejects.toMatchObject({ code: "INVALID_RESPONSE" });
  });

  test("rejects a session of a category no layer of the chart draws", async () => {
    const broken = { ...SESSIONS, sessions: [{ ...SESSIONS.sessions[0], category: "overlap" }] };
    stubBackend({ [buildResultPath("sessions", QUERY)]: resultResponse(broken) });

    await expect(getSessions(QUERY)).rejects.toMatchObject({ code: "INVALID_RESPONSE" });
  });

  test("rejects a session whose end cannot be placed on the time axis", async () => {
    const broken = { ...SESSIONS, sessions: [{ ...SESSIONS.sessions[0], end_time: "later" }] };
    stubBackend({ [buildResultPath("sessions", QUERY)]: resultResponse(broken) });

    await expect(getSessions(QUERY)).rejects.toMatchObject({ code: "INVALID_RESPONSE" });
  });

  test("rejects a dealing range without the levels the chart draws", async () => {
    const broken = [{ ...DEALING_RANGES[0], equilibrium: null }];
    stubBackend({ [buildResultPath("premium-discount", QUERY)]: resultResponse(broken) });

    await expect(getDealingRanges(QUERY)).rejects.toMatchObject({ code: "INVALID_RESPONSE" });
  });

  test("passes the abort signal on so an abandoned request can be cancelled", async () => {
    const path = buildResultPath("liquidity", QUERY);
    const fetchMock = stubBackend({ [path]: resultResponse(LIQUIDITY) });
    const controller = new AbortController();

    await getLiquidity(QUERY, controller.signal);

    expect(fetchMock.mock.calls[0][1]?.signal).toBe(controller.signal);
  });
});

describe("getSnapshot", () => {
  test("asks for the snapshot of one symbol on one exchange", async () => {
    const fetchMock = stubBackend({ [ANALYSIS_PATHS.snapshot]: successResponse(SNAPSHOT) });

    const snapshot = await getSnapshot({ exchange: "okx", symbol: "BTC-USDT-SWAP" });

    expect(buildSnapshotPath({ exchange: "okx", symbol: "BTC-USDT-SWAP" })).toBe(
      ANALYSIS_PATHS.snapshot,
    );
    expect(fetchMock.mock.calls[0][0]).toBe(ANALYSIS_PATHS.snapshot);
    expect(snapshot).toEqual(SNAPSHOT);
  });

  test("keeps the as_of of every timeframe as the backend reported it", async () => {
    stubBackend({ [ANALYSIS_PATHS.snapshot]: successResponse(SNAPSHOT) });

    const { timeframes } = await getSnapshot({ exchange: "okx", symbol: "BTC-USDT-SWAP" });

    expect(Object.entries(timeframes).map(([timeframe, summary]) => [timeframe, summary.as_of])).toEqual(
      [
        ["15m", "2026-12-25T16:45:00Z"],
        ["1D", "2026-12-25T00:00:00Z"],
        ["1H", "2026-12-25T16:00:00Z"],
      ],
    );
  });
});
