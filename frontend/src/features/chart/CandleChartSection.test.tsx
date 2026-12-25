// @vitest-environment happy-dom
import { act, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, test, vi } from "vitest";

import { BACKEND_UNREACHABLE } from "@/test/fixtures";
import { latestFakeChart, fakeCharts, resetFakeCharts } from "@/test/fakeChartInstance";
import {
  BTC_SYMBOL,
  CLOSED_CANDLES,
  UNCLOSED_CANDLE,
  UNSYNCED_SYMBOL,
} from "@/test/marketFixtures";

import { toCandleBar, type CandleBar } from "./candleBars";
import { CandleChartSection } from "./CandleChartSection";
import type { CandleHistory } from "./useCandleHistory";

vi.mock("next/link", () => import("@/test/LinkStub"));
vi.mock("./chartInstance", () => import("@/test/fakeChartInstance"));

const BARS: CandleBar[] = CLOSED_CANDLES.map(toCandleBar);
const UNCLOSED_BAR = toCandleBar(UNCLOSED_CANDLE);

function makeHistory(overrides: Partial<CandleHistory> = {}): CandleHistory {
  return {
    view: { kind: "ready", data: BARS, refreshError: null },
    hasEarlier: true,
    isLoadingEarlier: false,
    loadEarlier: vi.fn(),
    retryLoadEarlier: vi.fn(),
    reload: vi.fn(),
    ...overrides,
  };
}

function renderSection(history: CandleHistory, includeUnclosed = false, symbol = BTC_SYMBOL) {
  return render(
    <CandleChartSection
      history={history}
      includeUnclosed={includeUnclosed}
      symbol={symbol}
      timeframe="1H"
    />,
  );
}

function legendValue(label: string): string | null {
  const term = screen.getAllByRole("term").find((item) => item.textContent === label);
  return term?.nextElementSibling?.textContent ?? null;
}

beforeEach(() => {
  resetFakeCharts();
});

describe("CandleChartSection", () => {
  test("shows a placeholder, and neither values nor a chart, while loading", () => {
    renderSection(makeHistory({ view: { kind: "loading" } }));

    expect(screen.queryByRole("term")).toBeNull();
    expect(fakeCharts()).toHaveLength(0);
  });

  test("explains the failure and reloads on retry when the candles cannot be read", async () => {
    const user = userEvent.setup();
    const history = makeHistory({
      view: { kind: "error", error: BACKEND_UNREACHABLE, lastSuccessAt: null },
    });
    renderSection(history);

    await user.click(screen.getByRole("button", { name: "重試" }));

    expect(screen.getByText("無法取得 K 線")).toBeTruthy();
    expect(screen.getByText("BACKEND_UNREACHABLE · HTTP 502")).toBeTruthy();
    expect(history.reload).toHaveBeenCalledOnce();
    expect(fakeCharts()).toHaveLength(0);
  });

  test("says the series has no candles and points to the collection page", () => {
    renderSection(makeHistory({ view: { kind: "ready", data: [], refreshError: null } }));

    expect(screen.getByText(/還沒有 K 線資料/).textContent).toBe("BTC-USDT-SWAP 的 1H 還沒有 K 線資料");
    expect(screen.getByRole("link", { name: "資料收集" }).getAttribute("href")).toBe("/market");
    expect(fakeCharts()).toHaveLength(0);
  });

  test("draws the loaded bars and shows the latest one above the chart", () => {
    renderSection(makeHistory());

    expect(latestFakeChart().setCandles.mock.lastCall?.[0]).toHaveLength(BARS.length);
    expect(legendValue("最新")).toBe("2026-12-25 14:00 UTC");
    expect(legendValue("C")).toBe("49,025.0");
    expect(legendValue("成交量")).toBe("102 BTC");
  });

  test("names the chart for assistive technology, including that the axis is utc", () => {
    renderSection(makeHistory());

    expect(
      screen.getByRole("group", { name: "BTC-USDT-SWAP 1H K 線與成交量（時間軸為 UTC）" }),
    ).toBeTruthy();
  });

  test("shows the bar under the cursor, then the latest again when the cursor leaves", () => {
    renderSection(makeHistory());

    act(() => latestFakeChart().hover(BARS[0].time));
    expect(legendValue("游標")).toBe("2026-12-25 12:00 UTC");
    expect(legendValue("O")).toBe("49,000.0");

    act(() => latestFakeChart().hover(undefined));
    expect(legendValue("最新")).toBe("2026-12-25 14:00 UTC");
  });

  test("shows prices as received and no unit when the specification was never synced", () => {
    renderSection(makeHistory(), false, UNSYNCED_SYMBOL);

    expect(legendValue("C")).toBe("49,025");
    expect(legendValue("成交量")).toBe("102");
    expect(latestFakeChart().applyCandleOptions).not.toHaveBeenCalled();
  });

  test("asks for earlier candles when the chart reaches its left edge", () => {
    const history = makeHistory();
    renderSection(history);

    act(() => latestFakeChart().scrollTo(0));

    expect(history.loadEarlier).toHaveBeenCalledOnce();
  });

  test.each([
    ["more can be loaded", {}, /往左捲動/, "往左捲動會載入更早的 K 線。"],
    ["earlier candles are loading", { isLoadingEarlier: true }, /正在載入/, "正在載入更早的 K 線…"],
    [
      "the first candle is reached",
      { hasEarlier: false },
      /已經是最早的資料/,
      "已經是最早的資料：2026-12-25 12:00 UTC",
    ],
  ])("says what scrolling left will do when %s", (_label, overrides, pattern, expected) => {
    renderSection(makeHistory(overrides));

    expect(screen.getByText(pattern).textContent).toBe(expected);
  });

  test("keeps the chart and offers a retry when earlier candles fail to load", async () => {
    const user = userEvent.setup();
    const history = makeHistory({
      view: { kind: "ready", data: BARS, refreshError: BACKEND_UNREACHABLE },
    });
    renderSection(history);

    await user.click(screen.getByRole("button", { name: "重試" }));

    expect(screen.getByText(/無法載入更早的 K 線/).textContent).toBe(
      "無法載入更早的 K 線 (BACKEND_UNREACHABLE)",
    );
    expect(history.retryLoadEarlier).toHaveBeenCalledOnce();
    expect(fakeCharts()).toHaveLength(1);
  });

  test("says nothing about unclosed candles while they are not shown", () => {
    renderSection(makeHistory());

    expect(screen.queryByText(/未收盤/)).toBeNull();
  });

  test("explains the unclosed candle in words when it is shown", () => {
    const bars = [...BARS, UNCLOSED_BAR];
    renderSection(makeHistory({ view: { kind: "ready", data: bars, refreshError: null } }), true);

    const note = screen.getByText(/後續的分析一律只使用已收盤的 K 線/);
    expect(note.textContent).toContain("標示「未收盤」的 K 線在最近一次同步時還沒收盤");
    expect(note.textContent).toContain("收盤時間 2026-12-25 16:00 UTC");
    expect(latestFakeChart().setMarkers.mock.lastCall?.[0]).toHaveLength(1);
  });

  test("says there is no unclosed candle when the toggle is on but every candle has closed", () => {
    renderSection(makeHistory(), true);

    expect(screen.getByText("目前沒有尚未收盤的 K 線。")).toBeTruthy();
  });
});
