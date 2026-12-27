// @vitest-environment happy-dom
import { act, renderHook, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, test, vi } from "vitest";

import { buildResultPath, type ResultEndpoint } from "@/services/analysisApi";
import {
  FAIR_VALUE_GAPS,
  LATEST_DEALING_RANGE,
  LIQUIDITY,
  NO_ANALYSIS_RESPONSE,
  ORDER_BLOCKS,
  RESULT_META,
  resultResponse,
  SESSIONS,
  STRUCTURE,
  SUCCEEDED_RUN,
  TRUNCATED_META,
} from "@/test/analysisFixtures";
import { CANDLES_START_MS, CLOSED_CANDLES, makeHourlyCandles } from "@/test/marketFixtures";
import { createQueryTestContext } from "@/test/renderWithProviders";
import {
  BACKEND_UNREACHABLE_RESPONSE,
  countRequests,
  stubBackend,
  type StubResponse,
} from "@/test/stubBackend";
import type { ResultQuery } from "@/types/analysis";

import { toCandleBar, type CandleBar } from "../candleBars";
import { DEFAULT_OVERLAY_LAYERS } from "./overlayLayers";
import { OVERLAY_RESULT_LIMIT } from "./overlayWindow";
import { useAnalysisOverlay, type OverlaySeries } from "./useAnalysisOverlay";

const SERIES: OverlaySeries = { exchange: "okx", symbol: "BTC-USDT-SWAP", timeframe: "1H" };
/** 12:00、13:00、14:00 三根 1H K 線；最後一根在 15:00 收盤。 */
const BARS: CandleBar[] = CLOSED_CANDLES.map(toCandleBar);

const LATEST_RUN_PATH = buildResultPath("premium-discount", { ...SERIES, limit: 1 });

const WINDOW: ResultQuery = {
  ...SERIES,
  runId: SUCCEEDED_RUN.id,
  start: "2026-12-25T12:00:00.000Z",
  end: "2026-12-25T15:00:01.000Z",
  limit: OVERLAY_RESULT_LIMIT,
};

function sourcePath(endpoint: ResultEndpoint, query: ResultQuery = WINDOW): string {
  return buildResultPath(endpoint, query);
}

function online(extra: Record<string, StubResponse> = {}): Record<string, StubResponse> {
  return {
    [LATEST_RUN_PATH]: resultResponse([LATEST_DEALING_RANGE], TRUNCATED_META),
    [sourcePath("structure")]: resultResponse(STRUCTURE),
    [sourcePath("fvg")]: resultResponse(FAIR_VALUE_GAPS),
    [sourcePath("order-blocks")]: resultResponse(ORDER_BLOCKS),
    [sourcePath("liquidity")]: resultResponse(LIQUIDITY),
    [sourcePath("sessions")]: resultResponse(SESSIONS),
    ...extra,
  };
}

function renderOverlay(series: OverlaySeries | null = SERIES, bars: readonly CandleBar[] = BARS) {
  const { wrapper } = createQueryTestContext();
  return renderHook(({ loaded }) => useAnalysisOverlay(series, loaded), {
    wrapper,
    initialProps: { loaded: bars },
  });
}

type Overlay = ReturnType<typeof renderOverlay>["result"];

async function waitUntilSettled(result: Overlay) {
  await waitFor(() => {
    const { view } = result.current;
    expect(view.kind === "ready" && view.sources.every((source) => !source.isLoading)).toBe(true);
  });
  const { view } = result.current;
  if (view.kind !== "ready") {
    throw new Error("疊加還沒有準備好");
  }
  return view;
}

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("useAnalysisOverlay", () => {
  test("starts with the default layers and asks for nothing while no series is chosen", () => {
    const fetchMock = stubBackend(online());

    const { result } = renderOverlay(null);

    expect(result.current.view).toEqual({ kind: "idle" });
    expect(result.current.layers).toEqual(DEFAULT_OVERLAY_LAYERS);
    expect(fetchMock).not.toHaveBeenCalled();
  });

  test("asks for nothing while no candles are loaded", () => {
    const fetchMock = stubBackend(online());

    const { result } = renderOverlay(SERIES, []);

    expect(result.current.view).toEqual({ kind: "idle" });
    expect(fetchMock).not.toHaveBeenCalled();
  });

  test("says it is loading until the latest completed run is known", () => {
    stubBackend(online());

    const { result } = renderOverlay();

    expect(result.current.view).toEqual({ kind: "loading" });
  });

  test("finds the latest completed run, then reads the default layers for the loaded candles only", async () => {
    const fetchMock = stubBackend(online());

    const { result } = renderOverlay();
    const view = await waitUntilSettled(result);

    expect(fetchMock.mock.calls.map(([path]) => path).sort()).toEqual(
      [LATEST_RUN_PATH, sourcePath("structure"), sourcePath("fvg"), sourcePath("order-blocks")].sort(),
    );
    expect(view.meta).toEqual(TRUNCATED_META);
    expect(view.data).toEqual({
      structure: STRUCTURE,
      fairValueGaps: FAIR_VALUE_GAPS,
      orderBlocks: ORDER_BLOCKS,
      liquidity: null,
      dealingRange: LATEST_DEALING_RANGE,
      sessions: null,
    });
  });

  test("reads every source from the run it found, not from whichever run is latest by then", async () => {
    stubBackend(online());

    const { result } = renderOverlay();
    await waitUntilSettled(result);

    expect(sourcePath("fvg")).toContain(`run_id=${SUCCEEDED_RUN.id}`);
    expect(sourcePath("fvg")).toContain("limit=5000");
  });

  test("reads a layer only once it is switched on, and not again when it is switched back on", async () => {
    const fetchMock = stubBackend(online());
    const { result } = renderOverlay();
    await waitUntilSettled(result);
    const requestsBefore = countRequests(fetchMock, sourcePath("liquidity"));

    act(() => result.current.toggleLayer("liquidity"));
    const withLiquidity = await waitUntilSettled(result);
    act(() => result.current.toggleLayer("liquidity"));
    const withoutLiquidity = await waitUntilSettled(result);
    act(() => result.current.toggleLayer("liquidity"));
    await waitUntilSettled(result);

    expect(requestsBefore).toBe(0);
    expect(withLiquidity.data.liquidity).toEqual(LIQUIDITY);
    expect(withoutLiquidity.data.liquidity).toBeNull();
    expect(result.current.layers).toEqual([...DEFAULT_OVERLAY_LAYERS, "liquidity"]);
    expect(countRequests(fetchMock, sourcePath("liquidity"))).toBe(1);
  });

  test("leaves the session layers off at first and asks for no sessions until one is switched on", async () => {
    const fetchMock = stubBackend(online());
    const { result } = renderOverlay();
    await waitUntilSettled(result);

    expect(result.current.layers).not.toContain("sessions");
    expect(result.current.layers).not.toContain("killzones");
    expect(countRequests(fetchMock, sourcePath("sessions"))).toBe(0);
  });

  test("reads the sessions of the same run and window once, for both of the layers that draw them", async () => {
    const fetchMock = stubBackend(online());
    const { result } = renderOverlay();
    await waitUntilSettled(result);

    act(() => result.current.toggleLayer("sessions"));
    const withSessions = await waitUntilSettled(result);
    act(() => result.current.toggleLayer("killzones"));
    const withBoth = await waitUntilSettled(result);

    expect(withSessions.data.sessions).toEqual(SESSIONS);
    expect(withBoth.data.sessions).toEqual(SESSIONS);
    expect(withBoth.sources.map((source) => source.source)).toContain("sessions");
    expect(countRequests(fetchMock, sourcePath("sessions"))).toBe(1);
    expect(sourcePath("sessions")).toContain(`run_id=${SUCCEEDED_RUN.id}`);
    expect(sourcePath("sessions")).toContain("start=2026-12-25T12%3A00%3A00.000Z");
  });

  test("says when the sessions were cut off at the limit", async () => {
    stubBackend(online({ [sourcePath("sessions")]: resultResponse(SESSIONS, TRUNCATED_META) }));
    const { result } = renderOverlay();
    await waitUntilSettled(result);

    act(() => result.current.toggleLayer("killzones"));
    const view = await waitUntilSettled(result);

    expect(view.sources.filter((source) => source.isTruncated)).toEqual([
      { source: "sessions", isLoading: false, error: null, isTruncated: true },
    ]);
  });

  test("names the sessions as the source that failed and keeps the other layers", async () => {
    stubBackend(online({ [sourcePath("sessions")]: BACKEND_UNREACHABLE_RESPONSE }));
    const { result } = renderOverlay();
    await waitUntilSettled(result);

    act(() => result.current.toggleLayer("sessions"));
    const view = await waitUntilSettled(result);

    expect(view.data.sessions).toBeNull();
    expect(view.data.fairValueGaps).toEqual(FAIR_VALUE_GAPS);
    expect(view.sources.find((source) => source.source === "sessions")?.error).toMatchObject({
      code: "BACKEND_UNREACHABLE",
    });
  });

  test("starts with only the zones near the price and switches the tested-zone filter on and off without a request", async () => {
    const fetchMock = stubBackend(online());
    const { result } = renderOverlay();
    await waitUntilSettled(result);
    const requestsBefore = fetchMock.mock.calls.length;

    const initial = result.current.filters;
    act(() => result.current.toggleFilter("activeZonesOnly"));
    const switchedOn = result.current.filters;
    act(() => result.current.toggleFilter("activeZonesOnly"));

    expect(initial).toEqual(["nearbyZonesOnly"]);
    expect(switchedOn).toEqual(expect.arrayContaining(["nearbyZonesOnly", "activeZonesOnly"]));
    expect(result.current.filters).toEqual(["nearbyZonesOnly"]);
    expect(fetchMock.mock.calls).toHaveLength(requestsBefore);
  });

  test("needs no further request for premium and discount, which come with the run lookup", async () => {
    const fetchMock = stubBackend(online());
    const { result } = renderOverlay();
    await waitUntilSettled(result);
    const requestsBefore = fetchMock.mock.calls.length;

    act(() => result.current.toggleLayer("premiumDiscount"));

    expect(result.current.layers).toContain("premiumDiscount");
    expect(fetchMock.mock.calls).toHaveLength(requestsBefore);
  });

  test("has no dealing range when the run has not produced one", async () => {
    stubBackend(online({ [LATEST_RUN_PATH]: resultResponse([]) }));

    const { result } = renderOverlay();
    const view = await waitUntilSettled(result);

    expect(view.data.dealingRange).toBeNull();
  });

  test("says no analysis has completed, in the backend's words, and reads no results", async () => {
    const fetchMock = stubBackend(online({ [LATEST_RUN_PATH]: NO_ANALYSIS_RESPONSE }));

    const { result } = renderOverlay();
    await waitFor(() => expect(result.current.view.kind).toBe("missing"));

    expect(result.current.view).toEqual({
      kind: "missing",
      message: "BTC-USDT-SWAP 1H 尚未有完成的分析，請先以 POST /analysis/run 建立",
    });
    expect(fetchMock.mock.calls.map(([path]) => path)).toEqual([LATEST_RUN_PATH]);
  });

  test("reports an error, not a missing analysis, when the backend cannot be reached", async () => {
    stubBackend(online({ [LATEST_RUN_PATH]: BACKEND_UNREACHABLE_RESPONSE }));

    const { result } = renderOverlay();
    await waitFor(() => expect(result.current.view.kind).toBe("error"));

    expect(result.current.view).toMatchObject({
      kind: "error",
      error: { code: "BACKEND_UNREACHABLE", status: 502 },
    });
  });

  test("keeps the other layers and names the source that could not be read", async () => {
    stubBackend(online({ [sourcePath("fvg")]: BACKEND_UNREACHABLE_RESPONSE }));

    const { result } = renderOverlay();
    const view = await waitUntilSettled(result);

    expect(view.data.fairValueGaps).toBeNull();
    expect(view.data.orderBlocks).toEqual(ORDER_BLOCKS);
    expect(view.sources).toEqual([
      { source: "structure", isLoading: false, error: null, isTruncated: false },
      {
        source: "fvg",
        isLoading: false,
        error: expect.objectContaining({ code: "BACKEND_UNREACHABLE" }),
        isTruncated: false,
      },
      { source: "orderBlocks", isLoading: false, error: null, isTruncated: false },
    ]);
  });

  test("marks the source the backend cut off at the limit, but not the single-row run lookup", async () => {
    stubBackend(
      online({ [sourcePath("fvg")]: resultResponse(FAIR_VALUE_GAPS, TRUNCATED_META) }),
    );

    const { result } = renderOverlay();
    const view = await waitUntilSettled(result);

    expect(view.sources.filter((source) => source.isTruncated)).toEqual([
      { source: "fvg", isLoading: false, error: null, isTruncated: true },
    ]);
  });

  test("reads the wider window once earlier candles are loaded, and keeps drawing meanwhile", async () => {
    const earlier = makeHourlyCandles(2, CANDLES_START_MS - 2 * 3_600_000).map(toCandleBar);
    const widerWindow = { ...WINDOW, start: "2026-12-25T10:00:00.000Z" };
    const fetchMock = stubBackend(
      online({
        [sourcePath("structure", widerWindow)]: resultResponse({ ...STRUCTURE, swings: [] }),
        [sourcePath("fvg", widerWindow)]: resultResponse(FAIR_VALUE_GAPS),
        [sourcePath("order-blocks", widerWindow)]: resultResponse(ORDER_BLOCKS),
      }),
    );
    const { result, rerender } = renderOverlay();
    await waitUntilSettled(result);

    rerender({ loaded: [...earlier, ...BARS] });
    const whileLoading = result.current.view;
    const view = await waitUntilSettled(result);

    expect(whileLoading).toMatchObject({ kind: "ready", data: { structure: STRUCTURE } });
    expect(view.data.structure?.swings).toEqual([]);
    expect(countRequests(fetchMock, sourcePath("fvg", widerWindow))).toBe(1);
    expect(countRequests(fetchMock, LATEST_RUN_PATH)).toBe(1);
  });

  test("asks the backend again for the run and its results when reloaded", async () => {
    const fetchMock = stubBackend(online());
    const { result } = renderOverlay();
    await waitUntilSettled(result);

    act(() => result.current.reload());

    await waitFor(() => expect(countRequests(fetchMock, LATEST_RUN_PATH)).toBe(2));
    await waitFor(() => expect(countRequests(fetchMock, sourcePath("fvg"))).toBe(2));
  });

  test("follows a newer run once the reload finds one", async () => {
    const newerMeta = { ...RESULT_META, run_id: "99999999-eeee-4eee-8eee-999999999999" };
    const newerWindow = { ...WINDOW, runId: newerMeta.run_id };
    const routes = online({
      [sourcePath("structure", newerWindow)]: resultResponse(STRUCTURE, newerMeta),
      [sourcePath("fvg", newerWindow)]: resultResponse([], newerMeta),
      [sourcePath("order-blocks", newerWindow)]: resultResponse(ORDER_BLOCKS, newerMeta),
    });
    stubBackend(routes);
    const { result } = renderOverlay();
    await waitUntilSettled(result);
    routes[LATEST_RUN_PATH] = resultResponse([LATEST_DEALING_RANGE], newerMeta);

    act(() => result.current.reload());
    await waitFor(() =>
      expect(result.current.view).toMatchObject({ meta: { run_id: newerMeta.run_id } }),
    );
    const view = await waitUntilSettled(result);

    expect(view.data.fairValueGaps).toEqual([]);
  });
});
