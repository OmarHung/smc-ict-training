// @vitest-environment happy-dom
import { act, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, test, vi } from "vitest";

import { buildCandlesPath } from "@/services/marketApi";
import { fakeCharts, latestFakeChart, resetFakeCharts } from "@/test/fakeChartInstance";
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
import type { CandleQuery } from "@/types/market";

import { MarketChart } from "./MarketChart";
import { CANDLE_PAGE_SIZE } from "./useCandleHistory";

vi.mock("next/link", () => import("@/test/LinkStub"));
vi.mock("./chartInstance", () => import("@/test/fakeChartInstance"));

const BTC_HOURLY: CandleQuery = {
  exchange: "okx",
  symbol: "BTC-USDT-SWAP",
  timeframe: "1H",
  limit: CANDLE_PAGE_SIZE,
  includeUnclosed: false,
};

const BTC_HOURLY_PATH = buildCandlesPath(BTC_HOURLY);
const LOADED_SUMMARY = "已載入 3 根 K 線：2026-12-25 12:00 UTC → 2026-12-25 14:00 UTC。";

function online(extra: Record<string, StubResponse> = {}): Record<string, StubResponse> {
  return {
    [MARKET_PATHS.symbols]: successResponse(MARKET_SYMBOLS),
    [BTC_HOURLY_PATH]: successResponse(CLOSED_CANDLES),
    ...extra,
  };
}

function drawnCandleCount(): number {
  return latestFakeChart().setCandles.mock.lastCall?.[0].length ?? 0;
}

beforeEach(() => {
  resetFakeCharts();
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
    expect(fetchMock.mock.calls.map(([path]) => path)).toEqual([
      MARKET_PATHS.symbols,
      BTC_HOURLY_PATH,
    ]);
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
    const fetchMock = stubBackend(online({ [dailyPath]: successResponse(CLOSED_CANDLES.slice(0, 2)) }));
    renderWithProviders(<MarketChart />);
    await screen.findByText(LOADED_SUMMARY);

    await user.click(screen.getByRole("radio", { name: "1D" }));

    await waitFor(() => expect(drawnCandleCount()).toBe(2));
    expect(countRequests(fetchMock, dailyPath)).toBe(1);
  });

  test("loads another symbol when one is picked", async () => {
    const user = userEvent.setup();
    const ethPath = buildCandlesPath({ ...BTC_HOURLY, symbol: "ETH-USDT-SWAP" });
    const fetchMock = stubBackend(online({ [ethPath]: successResponse(CLOSED_CANDLES.slice(0, 1)) }));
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
