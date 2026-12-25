// @vitest-environment happy-dom
import { act, renderHook, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, test, vi } from "vitest";

import { buildResultPath } from "@/services/analysisApi";
import { buildSetupsPath } from "@/services/datasetApi";
import { errorResponse, NO_ANALYSIS_RESPONSE } from "@/test/analysisFixtures";
import {
  CHART_SETUPS,
  CHART_SETUPS_PATH,
  LONG_SETUP,
  metaResponse,
  NO_DATASET_RESPONSE,
  SETUPS_META,
} from "@/test/datasetFixtures";
import { CANDLES_START_MS, CLOSED_CANDLES, makeHourlyCandles } from "@/test/marketFixtures";
import { createQueryTestContext } from "@/test/renderWithProviders";
import {
  BACKEND_UNREACHABLE_RESPONSE,
  countRequests,
  stubBackend,
  type StubResponse,
} from "@/test/stubBackend";
import type { SetupQuery } from "@/types/dataset";

import { toCandleBar, type CandleBar } from "../candleBars";
import { OVERLAY_RESULT_LIMIT } from "./overlayWindow";
import { useAnalysisOverlay, type OverlaySeries } from "./useAnalysisOverlay";

const SERIES: OverlaySeries = { exchange: "okx", symbol: "BTC-USDT-SWAP", timeframe: "1H" };
const FASTER_SERIES: OverlaySeries = { ...SERIES, timeframe: "15m" };
/** 12:00、13:00、14:00 三根 1H K 線；最後一根在 15:00 收盤。 */
const BARS: CandleBar[] = CLOSED_CANDLES.map(toCandleBar);

/** 圖上的 Setup 只看有效的、而且只限已經載入的 K 線。 */
const WINDOW: SetupQuery = {
  ...SERIES,
  status: "valid",
  start: "2026-12-25T12:00:00.000Z",
  end: "2026-12-25T15:00:01.000Z",
  limit: OVERLAY_RESULT_LIMIT,
};

function latestRunPath(series: OverlaySeries): string {
  return buildResultPath("premium-discount", { ...series, limit: 1 });
}

/** 這個標的還沒有完成的分析：Setup 圖層不需要分析也能用。 */
function online(extra: Record<string, StubResponse> = {}): Record<string, StubResponse> {
  return {
    [latestRunPath(SERIES)]: NO_ANALYSIS_RESPONSE,
    [CHART_SETUPS_PATH]: metaResponse(CHART_SETUPS, SETUPS_META),
    ...extra,
  };
}

function renderOverlay(series: OverlaySeries = SERIES, bars: readonly CandleBar[] = BARS) {
  const { wrapper } = createQueryTestContext();
  return renderHook(({ shown, loaded }) => useAnalysisOverlay(shown, loaded), {
    wrapper,
    initialProps: { shown: series, loaded: bars },
  });
}

type Overlay = ReturnType<typeof renderOverlay>["result"];

/** 打開 Setup 圖層，等到它不再讀取。 */
async function switchOnSetups(result: Overlay) {
  act(() => result.current.toggleLayer("setups"));
  await waitFor(() => expect(result.current.setups.kind).not.toBe("loading"));
  return result.current.setups;
}

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("the setup layer of useAnalysisOverlay", () => {
  test("is off at first and asks the backend for no setups", async () => {
    const fetchMock = stubBackend(online());

    const { result } = renderOverlay();
    await waitFor(() => expect(result.current.view.kind).toBe("missing"));

    expect(result.current.layers).not.toContain("setups");
    expect(result.current.setups).toEqual({ kind: "off" });
    expect(countRequests(fetchMock, CHART_SETUPS_PATH)).toBe(0);
  });

  test("the fixture path is what the client asks for: valid setups of this timeframe, loaded candles only", () => {
    expect(buildSetupsPath(WINDOW)).toBe(CHART_SETUPS_PATH);
  });

  test("says it is loading once the layer is switched on, until the setups arrive", () => {
    stubBackend(online());
    const { result } = renderOverlay();

    act(() => result.current.toggleLayer("setups"));

    expect(result.current.setups).toEqual({ kind: "loading" });
  });

  test("reads the setups once and says which dataset version they come from", async () => {
    const fetchMock = stubBackend(online());
    const { result } = renderOverlay();

    const setups = await switchOnSetups(result);

    expect(setups).toEqual({ kind: "ready", meta: SETUPS_META, setups: CHART_SETUPS });
    expect(countRequests(fetchMock, CHART_SETUPS_PATH)).toBe(1);
  });

  test("does not need a completed analysis", async () => {
    stubBackend(online());
    const { result } = renderOverlay();

    const setups = await switchOnSetups(result);

    expect(result.current.view.kind).toBe("missing");
    expect(setups.kind).toBe("ready");
  });

  test("asks for nothing while no candles are loaded, even with the layer on", () => {
    const fetchMock = stubBackend(online());
    const { result } = renderOverlay(SERIES, []);

    act(() => result.current.toggleLayer("setups"));

    expect(result.current.setups).toEqual({ kind: "off" });
    expect(fetchMock).not.toHaveBeenCalled();
  });

  test("says no built dataset includes the symbol, in the backend's words, instead of reporting an error", async () => {
    stubBackend(online({ [CHART_SETUPS_PATH]: NO_DATASET_RESPONSE }));
    const { result } = renderOverlay();

    const setups = await switchOnSetups(result);

    expect(setups).toEqual({
      kind: "missing",
      message: "沒有任何建好的資料集包含 BTC-USDT-SWAP，請先以 POST /datasets/build 建立",
    });
  });

  test.each([
    ["the symbol itself is unknown", errorResponse(404, "NOT_FOUND", "找不到標的 BTC-USDT-SWAP"), "NOT_FOUND"],
    ["the backend cannot be reached", BACKEND_UNREACHABLE_RESPONSE, "BACKEND_UNREACHABLE"],
  ])("reports an error, not a missing dataset, when %s", async (_label, response, code) => {
    stubBackend(online({ [CHART_SETUPS_PATH]: response }));
    const { result } = renderOverlay();

    const setups = await switchOnSetups(result);

    expect(setups).toMatchObject({ kind: "error", error: { code } });
  });

  test("says when the setups were cut off at the limit", async () => {
    const truncated = { ...SETUPS_META, truncated: true };
    stubBackend(online({ [CHART_SETUPS_PATH]: metaResponse(CHART_SETUPS, truncated) }));
    const { result } = renderOverlay();

    const setups = await switchOnSetups(result);

    expect(setups).toMatchObject({ kind: "ready", meta: { truncated: true } });
  });

  test("stops showing the setups, without asking again, when the layer is switched off and on", async () => {
    const fetchMock = stubBackend(online());
    const { result } = renderOverlay();
    await switchOnSetups(result);

    act(() => result.current.toggleLayer("setups"));
    expect(result.current.setups).toEqual({ kind: "off" });
    act(() => result.current.toggleLayer("setups"));

    expect(result.current.setups.kind).toBe("ready");
    expect(countRequests(fetchMock, CHART_SETUPS_PATH)).toBe(1);
  });

  test("reads the wider window once earlier candles are loaded, and keeps the setups meanwhile", async () => {
    const earlier = makeHourlyCandles(2, CANDLES_START_MS - 2 * 3_600_000).map(toCandleBar);
    const widerPath = buildSetupsPath({ ...WINDOW, start: "2026-12-25T10:00:00.000Z" });
    const fetchMock = stubBackend(online({ [widerPath]: metaResponse([LONG_SETUP], SETUPS_META) }));
    const { result, rerender } = renderOverlay();
    await switchOnSetups(result);

    rerender({ shown: SERIES, loaded: [...earlier, ...BARS] });
    const whileLoading = result.current.setups;
    await waitFor(() => expect(result.current.setups).toMatchObject({ setups: [LONG_SETUP] }));

    expect(whileLoading).toMatchObject({ kind: "ready", setups: CHART_SETUPS });
    expect(countRequests(fetchMock, widerPath)).toBe(1);
  });

  test("never shows the setups of one timeframe on the chart of another", async () => {
    const fasterPath = buildSetupsPath({ ...WINDOW, timeframe: "15m" });
    stubBackend(
      online({
        [latestRunPath(FASTER_SERIES)]: NO_ANALYSIS_RESPONSE,
        [fasterPath]: metaResponse([], SETUPS_META),
      }),
    );
    const { result, rerender } = renderOverlay();
    await switchOnSetups(result);

    rerender({ shown: FASTER_SERIES, loaded: BARS });
    const whileLoading = result.current.setups;
    await waitFor(() => expect(result.current.setups.kind).toBe("ready"));

    expect(whileLoading).toEqual({ kind: "loading" });
    expect(result.current.setups).toMatchObject({ setups: [] });
  });

  test("asks the backend again for the setups when the overlay is reloaded", async () => {
    const fetchMock = stubBackend(online());
    const { result } = renderOverlay();
    await switchOnSetups(result);

    act(() => result.current.reload());

    await waitFor(() => expect(countRequests(fetchMock, CHART_SETUPS_PATH)).toBe(2));
  });

  test("shows the dataset that was built since, once reloaded", async () => {
    const routes = online({ [CHART_SETUPS_PATH]: NO_DATASET_RESPONSE });
    stubBackend(routes);
    const { result } = renderOverlay();
    await switchOnSetups(result);
    routes[CHART_SETUPS_PATH] = metaResponse(CHART_SETUPS, SETUPS_META);

    act(() => result.current.reload());

    await waitFor(() => expect(result.current.setups.kind).toBe("ready"));
  });
});
