// @vitest-environment happy-dom
import { act, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, test, vi } from "vitest";

import { buildResultPath, type ResultEndpoint } from "@/services/analysisApi";
import { buildCandlesPath } from "@/services/marketApi";
import {
  FAIR_VALUE_GAPS,
  LATEST_DEALING_RANGE,
  LIQUIDITY,
  NO_ANALYSIS_RESPONSE,
  ORDER_BLOCKS,
  resultResponse,
  SESSIONS,
  STRUCTURE,
  SUCCEEDED_RUN,
  TRUNCATED_META,
} from "@/test/analysisFixtures";
import {
  CHART_SETUPS,
  CHART_SETUPS_PATH,
  metaResponse,
  NO_DATASET_RESPONSE,
  SETUPS_META,
} from "@/test/datasetFixtures";
import { fakeCharts, latestFakeChart, resetFakeCharts } from "@/test/fakeChartInstance";
import { latestDrawing, resetFakeOverlays } from "@/test/fakeOverlayAttachment";
import {
  CANDLES_START_MS,
  CLOSED_CANDLES,
  makeHourlyCandles,
  MARKET_PATHS,
  MARKET_SYMBOLS,
  UNCLOSED_CANDLE,
} from "@/test/marketFixtures";
import { renderWithProviders } from "@/test/renderWithProviders";
import {
  BACKEND_UNREACHABLE_RESPONSE,
  countRequests,
  stubBackend,
  successResponse,
  type StubResponse,
} from "@/test/stubBackend";
import type { ResultQuery } from "@/types/analysis";
import type { CandleQuery, Timeframe } from "@/types/market";

import { MarketChart } from "./MarketChart";
import { EMPTY_OVERLAY_DRAWING } from "./overlay/overlayDrawing";
import { OVERLAY_RESULT_LIMIT } from "./overlay/overlayWindow";
import { CANDLE_PAGE_SIZE } from "./useCandleHistory";

vi.mock("next/link", () => import("@/test/LinkStub"));
vi.mock("./chartInstance", () => import("@/test/fakeChartInstance"));
vi.mock("./overlay/overlayAttachment", () => import("@/test/fakeOverlayAttachment"));

const BTC_HOURLY: CandleQuery = {
  exchange: "okx",
  symbol: "BTC-USDT-SWAP",
  timeframe: "1H",
  limit: CANDLE_PAGE_SIZE,
  includeUnclosed: false,
};

const BTC_HOURLY_PATH = buildCandlesPath(BTC_HOURLY);
const LOADED_SUMMARY = "已載入 3 根 K 線：2026-12-25 12:00 UTC → 2026-12-25 14:00 UTC。";

const MARKET_PREFIX = "/api/v1/market/";

/** 「這個標的 × 時間框架最新完成的分析是哪一次」的查詢。 */
function latestRunPath(symbol = "BTC-USDT-SWAP", timeframe: Timeframe = "1H"): string {
  return buildResultPath("premium-discount", { exchange: "okx", symbol, timeframe, limit: 1 });
}

/** 三根已收盤 K 線（12:00–15:00）的範圍內、指定那一次分析的結果查詢。 */
const LOADED_WINDOW: ResultQuery = {
  exchange: "okx",
  symbol: "BTC-USDT-SWAP",
  timeframe: "1H",
  runId: SUCCEEDED_RUN.id,
  start: "2026-12-25T12:00:00.000Z",
  end: "2026-12-25T15:00:01.000Z",
  limit: OVERLAY_RESULT_LIMIT,
};

function resultPath(endpoint: ResultEndpoint): string {
  return buildResultPath(endpoint, LOADED_WINDOW);
}

/** 後端在線上、但這個標的還沒有完成的分析。 */
function online(extra: Record<string, StubResponse> = {}): Record<string, StubResponse> {
  return {
    [MARKET_PATHS.symbols]: successResponse(MARKET_SYMBOLS),
    [BTC_HOURLY_PATH]: successResponse(CLOSED_CANDLES),
    [latestRunPath()]: NO_ANALYSIS_RESPONSE,
    ...extra,
  };
}

/** 後端在線上，而且 BTC-USDT-SWAP 1H 有一次完成的分析。 */
function analysed(extra: Record<string, StubResponse> = {}): Record<string, StubResponse> {
  return online({
    [latestRunPath()]: resultResponse([LATEST_DEALING_RANGE], TRUNCATED_META),
    [resultPath("structure")]: resultResponse(STRUCTURE),
    [resultPath("fvg")]: resultResponse(FAIR_VALUE_GAPS),
    [resultPath("order-blocks")]: resultResponse(ORDER_BLOCKS),
    [resultPath("liquidity")]: resultResponse(LIQUIDITY),
    [resultPath("sessions")]: resultResponse(SESSIONS),
    ...extra,
  });
}

function marketRequests(fetchMock: ReturnType<typeof stubBackend>): string[] {
  return fetchMock.mock.calls.map(([path]) => path).filter((path) => path.startsWith(MARKET_PREFIX));
}

function drawnCandleCount(): number {
  return latestFakeChart().setCandles.mock.lastCall?.[0].length ?? 0;
}

beforeEach(() => {
  resetFakeCharts();
  resetFakeOverlays();
});

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("MarketChart", () => {
  test("draws nothing before the backend answers", () => {
    stubBackend(online());

    renderWithProviders(<MarketChart />);

    expect(screen.getByText("選擇標的與時間框架來檢視 K 線。")).toBeTruthy();
    expect(screen.getByRole<HTMLButtonElement>("button", { name: "重新整理" }).disabled).toBe(true);
    expect(fakeCharts()).toHaveLength(0);
  });

  test("opens on the first symbol and the hourly timeframe, with closed candles only", async () => {
    const fetchMock = stubBackend(online());

    renderWithProviders(<MarketChart />);

    expect(await screen.findByText(LOADED_SUMMARY)).toBeTruthy();
    expect(drawnCandleCount()).toBe(3);
    expect(marketRequests(fetchMock)).toEqual([MARKET_PATHS.symbols, BTC_HOURLY_PATH]);
    expect(BTC_HOURLY_PATH).not.toContain("include_unclosed");
    expect(screen.getByRole<HTMLInputElement>("checkbox", { name: "顯示尚未收盤的 K 線" }).checked).toBe(
      false,
    );
  });

  test("states on screen that the time axis is utc", async () => {
    stubBackend(online());

    renderWithProviders(<MarketChart />);
    await screen.findByText(LOADED_SUMMARY);

    expect(screen.getByText(/^時間軸/).textContent).toBe("時間軸 UTC");
  });

  test("loads and marks the unclosed candle only after the toggle is turned on", async () => {
    const user = userEvent.setup();
    const unclosedPath = buildCandlesPath({ ...BTC_HOURLY, includeUnclosed: true });
    const fetchMock = stubBackend(
      online({ [unclosedPath]: successResponse([...CLOSED_CANDLES, UNCLOSED_CANDLE]) }),
    );
    renderWithProviders(<MarketChart />);
    await screen.findByText(LOADED_SUMMARY);
    expect(latestFakeChart().setMarkers).toHaveBeenLastCalledWith([]);

    await user.click(screen.getByRole("checkbox", { name: "顯示尚未收盤的 K 線" }));

    expect(await screen.findByText(/後續的分析一律只使用已收盤的 K 線/)).toBeTruthy();
    expect(countRequests(fetchMock, unclosedPath)).toBe(1);
    expect(drawnCandleCount()).toBe(4);
    expect(latestFakeChart().setMarkers.mock.lastCall?.[0]).toEqual([
      expect.objectContaining({ text: "未收盤" }),
    ]);
    expect(screen.getAllByText("未收盤").length).toBeGreaterThan(0);
  });

  test("loads another timeframe when one is picked", async () => {
    const user = userEvent.setup();
    const dailyPath = buildCandlesPath({ ...BTC_HOURLY, timeframe: "1D" });
    const fetchMock = stubBackend(
      online({
        [dailyPath]: successResponse(CLOSED_CANDLES.slice(0, 2)),
        [latestRunPath("BTC-USDT-SWAP", "1D")]: NO_ANALYSIS_RESPONSE,
      }),
    );
    renderWithProviders(<MarketChart />);
    await screen.findByText(LOADED_SUMMARY);

    await user.click(screen.getByRole("radio", { name: "1D" }));

    await waitFor(() => expect(drawnCandleCount()).toBe(2));
    expect(countRequests(fetchMock, dailyPath)).toBe(1);
  });

  test("loads another symbol when one is picked", async () => {
    const user = userEvent.setup();
    const ethPath = buildCandlesPath({ ...BTC_HOURLY, symbol: "ETH-USDT-SWAP" });
    const fetchMock = stubBackend(
      online({
        [ethPath]: successResponse(CLOSED_CANDLES.slice(0, 1)),
        [latestRunPath("ETH-USDT-SWAP")]: NO_ANALYSIS_RESPONSE,
      }),
    );
    renderWithProviders(<MarketChart />);
    await screen.findByText(LOADED_SUMMARY);

    await user.selectOptions(screen.getByRole("combobox", { name: "標的" }), "ETH-USDT-SWAP");

    await waitFor(() => expect(drawnCandleCount()).toBe(1));
    expect(countRequests(fetchMock, ethPath)).toBe(1);
  });

  test("loads the candles before the oldest one when the chart is scrolled to its left edge", async () => {
    const newest = makeHourlyCandles(CANDLE_PAGE_SIZE);
    const earlier = makeHourlyCandles(4, CANDLES_START_MS - 4 * 3_600_000);
    const earlierPath = buildCandlesPath({ ...BTC_HOURLY, end: newest[0].open_time });
    const fetchMock = stubBackend(
      online({
        [BTC_HOURLY_PATH]: successResponse(newest),
        [earlierPath]: successResponse(earlier),
      }),
    );
    renderWithProviders(<MarketChart />);
    await waitFor(() => expect(fakeCharts()).toHaveLength(1));
    await waitFor(() => expect(drawnCandleCount()).toBe(CANDLE_PAGE_SIZE));

    act(() => latestFakeChart().scrollTo(0));

    await waitFor(() => expect(drawnCandleCount()).toBe(CANDLE_PAGE_SIZE + 4));
    expect(countRequests(fetchMock, earlierPath)).toBe(1);
    expect(fakeCharts()).toHaveLength(1);
    expect(await screen.findByText(/已經是最早的資料/)).toBeTruthy();
  });

  test("fetches the newest candles again when refresh is pressed", async () => {
    const user = userEvent.setup();
    const fetchMock = stubBackend(online());
    renderWithProviders(<MarketChart />);
    await screen.findByText(LOADED_SUMMARY);

    await user.click(screen.getByRole("button", { name: "重新整理" }));

    await waitFor(() => expect(countRequests(fetchMock, BTC_HOURLY_PATH)).toBe(2));
  });

  test("says the series is empty instead of drawing an empty chart", async () => {
    stubBackend(online({ [BTC_HOURLY_PATH]: successResponse([]) }));

    renderWithProviders(<MarketChart />);

    expect(await screen.findByText("這個標的與時間框架還沒有 K 線資料。")).toBeTruthy();
    expect(screen.getByText(/還沒有 K 線資料$/)).toBeTruthy();
    expect(fakeCharts()).toHaveLength(0);
  });

  test("explains the failure when the candles cannot be read", async () => {
    stubBackend(online({ [BTC_HOURLY_PATH]: BACKEND_UNREACHABLE_RESPONSE }));

    renderWithProviders(<MarketChart />);

    expect(await screen.findByText("無法取得 K 線")).toBeTruthy();
    expect(screen.getByText("目前無法取得 K 線。")).toBeTruthy();
    expect(fakeCharts()).toHaveLength(0);
  });

  test("shows the backend's message when it rejects the request", async () => {
    const body = {
      success: false,
      data: null,
      error: { code: "NOT_FOUND", message: "找不到標的 BTC-USDT-SWAP", details: null },
      meta: null,
    };
    stubBackend(online({ [BTC_HOURLY_PATH]: { status: 404, body } }));

    renderWithProviders(<MarketChart />);

    expect(await screen.findByText("找不到標的 BTC-USDT-SWAP")).toBeTruthy();
    expect(screen.getByText("NOT_FOUND · HTTP 404")).toBeTruthy();
  });

  test("offers no choices and requests no candles when the symbols cannot be read", async () => {
    const fetchMock = stubBackend({ [MARKET_PATHS.symbols]: BACKEND_UNREACHABLE_RESPONSE });

    renderWithProviders(<MarketChart />);

    expect(await screen.findByText("無法取得標的清單")).toBeTruthy();
    expect(screen.queryByRole("combobox")).toBeNull();
    expect(fetchMock.mock.calls.map(([path]) => path)).toEqual([MARKET_PATHS.symbols]);
    expect(fakeCharts()).toHaveLength(0);
  });

  test("says there is nothing to chart when the backend lists no symbols", async () => {
    stubBackend({ [MARKET_PATHS.symbols]: successResponse([]) });

    renderWithProviders(<MarketChart />);

    expect(await screen.findByText(/後端沒有任何標的，還不能畫圖/)).toBeTruthy();
    expect(screen.getByRole("link", { name: "資料收集" }).getAttribute("href")).toBe("/market");
  });
});

describe("MarketChart analysis overlay", () => {
  async function renderAnalysedChart(routes = analysed()) {
    const fetchMock = stubBackend(routes);
    renderWithProviders(<MarketChart />);
    await screen.findByText(LOADED_SUMMARY);
    await waitFor(() => expect(latestDrawing().rects.length).toBeGreaterThan(0));
    return fetchMock;
  }

  test("overlays the latest completed analysis, read for the loaded candles and from that one run", async () => {
    const fetchMock = await renderAnalysedChart();

    const analysisRequests = fetchMock.mock.calls
      .map(([path]) => path)
      .filter((path) => !path.startsWith(MARKET_PREFIX));
    expect(analysisRequests.sort()).toEqual(
      [latestRunPath(), resultPath("structure"), resultPath("fvg"), resultPath("order-blocks")].sort(),
    );
    expect(latestDrawing().rects.map((rect) => rect.label)).toEqual(["IFVG", "FVG", "BRK", "OB 47%"]);
    await waitFor(() =>
      expect(latestDrawing().markers.map((marker) => marker.text)).toEqual(["iMSS", "BOS"]),
    );
    const overlay = within(screen.getByRole("region", { name: "分析疊加" }));
    expect(overlay.getByText("Rule Version").nextElementSibling?.textContent).toBe("1.0.0");
    expect(overlay.getByText("Run").nextElementSibling?.textContent).toBe("34b1cd0f");
  });

  test("only reads analysis results, never writes", async () => {
    const fetchMock = await renderAnalysedChart();

    expect(fetchMock.mock.calls.every(([, init]) => init?.method === "GET")).toBe(true);
  });

  test("draws no analysis shape and points to the analysis page while no analysis has completed", async () => {
    const fetchMock = stubBackend(online());

    renderWithProviders(<MarketChart />);

    expect(await screen.findByText("BTC-USDT-SWAP 1H 還沒有完成的分析")).toBeTruthy();
    expect(screen.getByRole("link", { name: "SMC / ICT 分析" }).getAttribute("href")).toBe("/analysis");
    expect(latestDrawing()).toEqual(EMPTY_OVERLAY_DRAWING);
    expect(drawnCandleCount()).toBe(3);
    expect(countRequests(fetchMock, resultPath("fvg"))).toBe(0);
  });

  test("reads and draws a layer once it is switched on, and removes it when switched off", async () => {
    const user = userEvent.setup();
    const fetchMock = await renderAnalysedChart();
    expect(countRequests(fetchMock, resultPath("liquidity"))).toBe(0);

    await user.click(screen.getByRole("checkbox", { name: "流動性" }));
    await waitFor(() =>
      expect(latestDrawing().segments.map((segment) => segment.label)).toEqual(
        expect.arrayContaining(["PDL", "HH"]),
      ),
    );
    await user.click(screen.getByRole("checkbox", { name: "FVG" }));

    expect(countRequests(fetchMock, resultPath("liquidity"))).toBe(1);
    await waitFor(() =>
      expect(latestDrawing().rects.map((rect) => rect.label)).toEqual(["BRK", "OB 47%"]),
    );
  });

  test("draws the latest dealing range and says when it was confirmed once premium and discount is on", async () => {
    const user = userEvent.setup();
    await renderAnalysedChart();

    await user.click(screen.getByRole("checkbox", { name: "Premium / Discount" }));

    await waitFor(() =>
      expect(latestDrawing().segments.map((segment) => segment.label)).toEqual(
        expect.arrayContaining(["DR High", "DR Low", "EQ"]),
      ),
    );
    expect(latestDrawing().rects.map((rect) => rect.label)).toContain("OTE");
    expect(
      screen.getByText("Premium / Discount 只畫最新的一筆 Dealing Range，確認於 2026-12-25 15:00 UTC。"),
    ).toBeTruthy();
  });

  test("shows the details of the markers under a click", async () => {
    await renderAnalysedChart();
    await waitFor(() => expect(latestDrawing().markers).toHaveLength(2));
    const clickedTime = Date.UTC(2026, 11, 25, 13) / 1000;

    act(() => latestFakeChart().click(clickedTime, 49010));

    const details = within(await screen.findByRole("list", { name: "這個位置的標記" }));
    expect(details.getAllByRole("heading").map((heading) => heading.textContent)).toEqual([
      "Bearish MSS",
      "Bearish FVG",
      "Bearish Breaker",
      "Bullish Order Block",
    ]);
  });

  test("reads the sessions only once a session layer is switched on, then boxes the ones that are over", async () => {
    const user = userEvent.setup();
    const fetchMock = await renderAnalysedChart();
    expect(countRequests(fetchMock, resultPath("sessions"))).toBe(0);

    await user.click(screen.getByRole("checkbox", { name: "交易時段 Session" }));
    await user.click(screen.getByRole("checkbox", { name: "Kill Zone / Macro" }));

    await waitFor(() =>
      expect(latestDrawing().rects.map((rect) => rect.label)).toEqual(
        expect.arrayContaining(["new_york", "silver_bullet_am", "new_york_killzone"]),
      ),
    );
    expect(latestDrawing().rects.map((rect) => rect.label)).not.toContain("london");
    expect(countRequests(fetchMock, resultPath("sessions"))).toBe(1);
    expect(screen.getByText(/^交易時段是淡色的方框/).textContent).toContain("只畫已經結束的時段");
  });

  test("hides the zones that were already tested while the filter is on, and shows them again after", async () => {
    const user = userEvent.setup();
    const fetchMock = await renderAnalysedChart();
    const requestsBefore = fetchMock.mock.calls.length;

    await user.click(screen.getByRole("checkbox", { name: "隱藏已回測的區域" }));
    const filtered = latestDrawing().rects.map((rect) => rect.label);
    await user.click(screen.getByRole("checkbox", { name: "隱藏已回測的區域" }));

    expect(filtered).toEqual(["IFVG", "FVG", "BRK"]);
    expect(latestDrawing().rects.map((rect) => rect.label)).toEqual(["IFVG", "FVG", "BRK", "OB 47%"]);
    expect(fetchMock.mock.calls).toHaveLength(requestsBefore);
  });

  test("draws every zone of the loaded candles once the nearby filter is switched off", async () => {
    const user = userEvent.setup();
    await renderAnalysedChart();

    await user.click(screen.getByRole("checkbox", { name: "只看現價附近的區域" }));

    expect(latestDrawing().rects.map((rect) => rect.label)).toEqual(["FVG", "IFVG", "FVG", "BRK", "OB 47%"]);
  });

  test("says when the backend returned only the newest results of a layer", async () => {
    await renderAnalysedChart(
      analysed({ [resultPath("fvg")]: resultResponse(FAIR_VALUE_GAPS, TRUNCATED_META) }),
    );

    expect(
      await screen.findByText(
        "FVG 的結果超過筆數上限，每一類只顯示最新的 5,000 筆；較早的 K 線上可能缺少標記。",
      ),
    ).toBeTruthy();
  });

  test("looks for the latest completed analysis again when refresh is pressed", async () => {
    const user = userEvent.setup();
    const fetchMock = await renderAnalysedChart();

    await user.click(screen.getByRole("button", { name: "重新整理" }));

    await waitFor(() => expect(countRequests(fetchMock, latestRunPath())).toBe(2));
    await waitFor(() => expect(countRequests(fetchMock, BTC_HOURLY_PATH)).toBe(2));
  });

  test("forgets the clicked marker when another timeframe is picked", async () => {
    const user = userEvent.setup();
    const dailyPath = buildCandlesPath({ ...BTC_HOURLY, timeframe: "1D" });
    await renderAnalysedChart(
      analysed({
        [dailyPath]: successResponse(CLOSED_CANDLES.slice(0, 2)),
        [latestRunPath("BTC-USDT-SWAP", "1D")]: NO_ANALYSIS_RESPONSE,
      }),
    );
    act(() => latestFakeChart().click(Date.UTC(2026, 11, 25, 13) / 1000, 49010));
    await screen.findByRole("list", { name: "這個位置的標記" });

    await user.click(screen.getByRole("radio", { name: "1D" }));

    expect(await screen.findByText("BTC-USDT-SWAP 1D 還沒有完成的分析")).toBeTruthy();
    expect(screen.queryByRole("list", { name: "這個位置的標記" })).toBeNull();
    expect(latestDrawing()).toEqual(EMPTY_OVERLAY_DRAWING);
  });
});

describe("MarketChart setup layer", () => {
  /** 後端在線上、沒有完成的分析，Setup 查詢回應指定的內容。 */
  async function renderWithSetups(setups: StubResponse, routes = online()) {
    const fetchMock = stubBackend({ ...routes, [CHART_SETUPS_PATH]: setups });
    renderWithProviders(<MarketChart />);
    await screen.findByText(LOADED_SUMMARY);
    return fetchMock;
  }

  const SETUPS_RESPONSE = metaResponse(CHART_SETUPS, SETUPS_META);

  test("asks for no setups and draws none until the setup layer is switched on", async () => {
    const fetchMock = stubBackend(analysed());
    renderWithProviders(<MarketChart />);
    await screen.findByText(LOADED_SUMMARY);
    await waitFor(() => expect(latestDrawing().rects.length).toBeGreaterThan(0));

    expect(countRequests(fetchMock, CHART_SETUPS_PATH)).toBe(0);
    expect(latestDrawing().rects.map((rect) => rect.label)).not.toContain("Long Setup");
    expect(screen.getByRole<HTMLInputElement>("checkbox", { name: "Setup" }).checked).toBe(false);
  });

  test("reads the valid setups of the loaded candles and draws them once switched on, without any analysis", async () => {
    const user = userEvent.setup();
    const fetchMock = await renderWithSetups(SETUPS_RESPONSE);

    await user.click(screen.getByRole("checkbox", { name: "Setup" }));

    await waitFor(() =>
      expect(latestDrawing().rects.map((rect) => rect.label)).toEqual(["Long Setup", "Short Setup"]),
    );
    expect(latestDrawing().segments.map((segment) => segment.label)).toEqual([
      "Entry",
      "SL",
      "TP",
      "Entry",
      "SL",
      "TP",
    ]);
    expect(countRequests(fetchMock, CHART_SETUPS_PATH)).toBe(1);
    const overlay = within(screen.getByRole("region", { name: "分析疊加" }));
    expect(overlay.getByText("資料集").nextElementSibling?.textContent).toBe("btc-eth-2026 v2");
  });

  test("only reads the setups, never writes", async () => {
    const user = userEvent.setup();
    const fetchMock = await renderWithSetups(SETUPS_RESPONSE);

    await user.click(screen.getByRole("checkbox", { name: "Setup" }));
    await waitFor(() => expect(latestDrawing().rects).toHaveLength(2));

    expect(fetchMock.mock.calls.every(([, init]) => init?.method === "GET")).toBe(true);
  });

  test("points to the datasets page, and draws nothing, while no built dataset includes the symbol", async () => {
    const user = userEvent.setup();
    await renderWithSetups(NO_DATASET_RESPONSE);

    await user.click(screen.getByRole("checkbox", { name: "Setup" }));

    expect(await screen.findByText("還沒有任何建好的資料集包含 BTC-USDT-SWAP")).toBeTruthy();
    expect(screen.getByRole("link", { name: "資料集" }).getAttribute("href")).toBe("/datasets");
    expect(latestDrawing()).toEqual(EMPTY_OVERLAY_DRAWING);
  });

  test("shows the setup under a click, with what happened afterwards marked as hindsight", async () => {
    const user = userEvent.setup();
    await renderWithSetups(SETUPS_RESPONSE);
    await user.click(screen.getByRole("checkbox", { name: "Setup" }));
    await waitFor(() => expect(latestDrawing().rects).toHaveLength(2));

    act(() => latestFakeChart().click(Date.UTC(2026, 11, 25, 13) / 1000, 49050));

    const details = within(await screen.findByRole("list", { name: "這個位置的標記" }));
    expect(details.getAllByRole("heading").map((heading) => heading.textContent)).toEqual([
      "Setup order_block_retest_1h · 做多 Long",
    ]);
    expect(details.getByRole("listitem").textContent).toContain("成立之後才發生（事後資訊）");
  });

  test("removes the setups again when the setup layer is switched off", async () => {
    const user = userEvent.setup();
    await renderWithSetups(SETUPS_RESPONSE);
    await user.click(screen.getByRole("checkbox", { name: "Setup" }));
    await waitFor(() => expect(latestDrawing().rects).toHaveLength(2));

    await user.click(screen.getByRole("checkbox", { name: "Setup" }));

    await waitFor(() => expect(latestDrawing()).toEqual(EMPTY_OVERLAY_DRAWING));
  });
});
