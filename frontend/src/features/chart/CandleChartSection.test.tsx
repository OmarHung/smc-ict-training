// @vitest-environment happy-dom
import { act, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, test, vi } from "vitest";

import {
  FAIR_VALUE_GAPS,
  LATEST_DEALING_RANGE,
  LIQUIDITY,
  ORDER_BLOCKS,
  RESULT_META,
  SESSIONS,
  STRUCTURE,
} from "@/test/analysisFixtures";
import { CHART_SETUPS, SETUPS_META } from "@/test/datasetFixtures";
import { BACKEND_UNREACHABLE } from "@/test/fixtures";
import { latestFakeChart, fakeCharts, resetFakeCharts } from "@/test/fakeChartInstance";
import { latestDrawing, resetFakeOverlays } from "@/test/fakeOverlayAttachment";
import {
  BTC_SYMBOL,
  CLOSED_CANDLES,
  UNCLOSED_CANDLE,
  UNSYNCED_SYMBOL,
} from "@/test/marketFixtures";

import { toCandleBar, type CandleBar } from "./candleBars";
import { CandleChartSection } from "./CandleChartSection";
import { EMPTY_OVERLAY_DRAWING } from "./overlay/overlayDrawing";
import { DEFAULT_OVERLAY_LAYERS, OVERLAY_LAYERS } from "./overlay/overlayLayers";
import type { AnalysisOverlay, AnalysisOverlayView } from "./overlay/useAnalysisOverlay";
import type { SetupOverlayView } from "./overlay/useSetupOverlay";
import type { CandleHistory } from "./useCandleHistory";

vi.mock("next/link", () => import("@/test/LinkStub"));
vi.mock("./chartInstance", () => import("@/test/fakeChartInstance"));
vi.mock("./overlay/overlayAttachment", () => import("@/test/fakeOverlayAttachment"));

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

/** 最新完成的分析，四類結果都已經取得。 */
const ANALYSED: AnalysisOverlayView = {
  kind: "ready",
  meta: RESULT_META,
  data: {
    structure: STRUCTURE,
    fairValueGaps: FAIR_VALUE_GAPS,
    orderBlocks: ORDER_BLOCKS,
    liquidity: LIQUIDITY,
    dealingRange: LATEST_DEALING_RANGE,
    sessions: SESSIONS,
  },
  sources: [],
};

const NO_ANALYSIS: AnalysisOverlayView = {
  kind: "missing",
  message: "BTC-USDT-SWAP 1H 尚未有完成的分析，請先以 POST /analysis/run 建立",
};

/** 資料集裡這個時間框架的兩筆有效 Setup。 */
const SETUPS_READY: SetupOverlayView = { kind: "ready", meta: SETUPS_META, setups: CHART_SETUPS };

function makeOverlay(overrides: Partial<AnalysisOverlay> = {}): AnalysisOverlay {
  return {
    view: { kind: "idle" },
    setups: { kind: "off" },
    layers: DEFAULT_OVERLAY_LAYERS,
    toggleLayer: vi.fn(),
    filters: [],
    toggleFilter: vi.fn(),
    showsRates: true,
    toggleRates: vi.fn(),
    reload: vi.fn(),
    ...overrides,
  };
}

function renderSection(
  history: CandleHistory,
  includeUnclosed = false,
  symbol = BTC_SYMBOL,
  overlay = makeOverlay(),
) {
  return render(
    <CandleChartSection
      history={history}
      includeUnclosed={includeUnclosed}
      overlay={overlay}
      symbol={symbol}
      timeframe="1H"
    />,
  );
}

function renderWithOverlay(overrides: Partial<AnalysisOverlay>) {
  return renderSection(makeHistory(), false, BTC_SYMBOL, makeOverlay(overrides));
}

function legendValue(label: string): string | null {
  const term = screen.getAllByRole("term").find((item) => item.textContent === label);
  return term?.nextElementSibling?.textContent ?? null;
}

beforeEach(() => {
  resetFakeCharts();
  resetFakeOverlays();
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

describe("CandleChartSection analysis overlay", () => {
  test("draws the layers that are switched on, on top of the loaded candles", () => {
    renderWithOverlay({ view: ANALYSED });

    const drawing = latestDrawing();
    expect(drawing.markers.map((marker) => marker.text)).toEqual(["iMSS", "BOS"]);
    expect(drawing.rects.map((rect) => rect.label)).toEqual(["FVG", "IFVG", "FVG", "BRK", "OB 47%"]);
    expect(drawing.segments.map((segment) => segment.label)).toEqual(["", ""]);
  });

  test("draws every kind of marker once all layers are switched on", () => {
    renderWithOverlay({ view: ANALYSED, layers: OVERLAY_LAYERS });

    const drawing = latestDrawing();
    expect(drawing.markers.map((marker) => marker.text)).toEqual(["HL", "HH", "iMSS", "BOS"]);
    expect(drawing.segments.map((segment) => segment.label)).toEqual(
      expect.arrayContaining(["PDL", "HH", "DR High", "DR Low", "EQ"]),
    );
    expect(drawing.rects.map((rect) => rect.label)).toContain("OTE");
  });

  test("draws no analysis shape at all while no analysis has completed, and says so", () => {
    renderWithOverlay({ view: NO_ANALYSIS });

    expect(latestDrawing()).toEqual(EMPTY_OVERLAY_DRAWING);
    expect(screen.getByText("BTC-USDT-SWAP 1H 還沒有完成的分析")).toBeTruthy();
    expect(screen.getByRole("link", { name: "SMC / ICT 分析" }).getAttribute("href")).toBe("/analysis");
    expect(screen.queryByRole("region", { name: "標記明細" })).toBeNull();
    expect(fakeCharts()).toHaveLength(1);
  });

  test("draws no analysis shape while the analysis is still being looked up or failed to load", () => {
    renderWithOverlay({ view: { kind: "error", error: BACKEND_UNREACHABLE } });

    expect(latestDrawing()).toEqual(EMPTY_OVERLAY_DRAWING);
    expect(screen.getByText(/無法取得分析結果/)).toBeTruthy();
  });

  test("shows which run the overlay comes from above the chart", () => {
    renderWithOverlay({ view: ANALYSED });

    const overlay = within(screen.getByRole("region", { name: "分析疊加" }));
    expect(overlay.getByText("Rule Version").nextElementSibling?.textContent).toBe("1.0.0");
    expect(overlay.getByText("設定指紋 config_fingerprint").nextElementSibling?.textContent).toBe(
      "bfbaba9f9b826d9e",
    );
    expect(overlay.getByText("分析到 analysed_until").nextElementSibling?.textContent).toBe(
      "2026-12-25 16:00 UTC",
    );
  });

  test("passes a layer switch on to the overlay", async () => {
    const user = userEvent.setup();
    const overlay = makeOverlay({ view: ANALYSED });
    renderSection(makeHistory(), false, BTC_SYMBOL, overlay);

    await user.click(screen.getByRole("checkbox", { name: "Swing" }));

    expect(overlay.toggleLayer).toHaveBeenCalledExactlyOnceWith("swings");
  });

  test("lists the markers at the clicked candle and price", () => {
    renderWithOverlay({ view: ANALYSED });

    act(() => latestFakeChart().click(BARS[1].time, 49010));

    const details = within(screen.getByRole("list", { name: "這個位置的標記" }));
    expect(details.getAllByRole("heading").map((heading) => heading.textContent)).toEqual([
      "Bearish MSS",
      "Bearish FVG",
      "Bearish Breaker",
      "Bullish Order Block",
    ]);
    expect(screen.getByText(/^點選的位置/).textContent).toBe(
      "點選的位置：2026-12-25 13:00 UTC，價格 49,010.0",
    );
    expect(screen.getByText(/^Rule Version 1\.0\.0/).textContent).toBe(
      "Rule Version 1.0.0 · config_fingerprint bfbaba9f9b826d9e",
    );
  });

  test("boxes the sessions that are over once their layers are switched on, where their candles are", () => {
    renderWithOverlay({ view: ANALYSED, layers: ["sessions", "killzones"] });

    const boxes = latestDrawing().rects.map((rect) => [rect.label, rect.tone, rect.fromIndex, rect.toIndex]);
    expect(boxes).toEqual([
      ["new_york", "session", 0, 1],
      ["silver_bullet_am", "macro", 1, 1],
      ["new_york_killzone", "killzone", 0, 2],
    ]);
    expect(SESSIONS.sessions.map((session) => session.name)).toContain("london");
  });

  test("lists the session under a click with its category, its hours and its high and low", () => {
    renderWithOverlay({ view: ANALYSED, layers: ["sessions"] });

    act(() => latestFakeChart().click(BARS[1].time, 49010));

    const details = within(screen.getByRole("list", { name: "這個位置的標記" }));
    const card = details.getByRole("listitem").textContent;
    expect(details.getByRole("heading").textContent).toBe("交易時段 new_york");
    expect(card).toContain("類別session");
    expect(card).toContain("開始時間2026-12-25 11:00 UTC");
    expect(card).toContain("結束時間2026-12-25 14:00 UTC");
    expect(card).toContain("確認時間2026-12-25 14:00 UTC");
    expect(card).toContain("High49,040.0");
    expect(card).toContain("Low48,980.0");
    expect(screen.getByText(/^Rule Version 1\.0\.0/).textContent).toBe(
      "Rule Version 1.0.0 · config_fingerprint bfbaba9f9b826d9e",
    );
  });

  test("draws only the zones that are still active once tested zones are hidden", () => {
    renderWithOverlay({ view: ANALYSED, filters: ["activeZonesOnly"] });

    const drawing = latestDrawing();
    expect(drawing.rects.map((rect) => rect.label)).toEqual(["IFVG", "FVG", "BRK"]);
    expect(drawing.markers.map((marker) => marker.text)).toEqual(["iMSS", "BOS"]);
  });

  test("leaves a hidden zone out of the details of a click as well", () => {
    renderWithOverlay({ view: ANALYSED, filters: ["activeZonesOnly"] });

    act(() => latestFakeChart().click(BARS[1].time, 49010));

    const details = within(screen.getByRole("list", { name: "這個位置的標記" }));
    expect(details.getAllByRole("heading").map((heading) => heading.textContent)).toEqual([
      "Bearish MSS",
      "Bearish FVG",
      "Bearish Breaker",
    ]);
  });

  test("passes the filter switch on to the overlay", async () => {
    const user = userEvent.setup();
    const overlay = makeOverlay({ view: ANALYSED });
    renderSection(makeHistory(), false, BTC_SYMBOL, overlay);

    await user.click(screen.getByRole("checkbox", { name: "隱藏已回測的區域" }));

    expect(overlay.toggleFilter).toHaveBeenCalledExactlyOnceWith("activeZonesOnly");
  });

  test("lists only the markers of the layers that are switched on", () => {
    renderWithOverlay({ view: ANALYSED, layers: ["fvg"] });

    act(() => latestFakeChart().click(BARS[1].time, 49010));

    const details = within(screen.getByRole("list", { name: "這個位置的標記" }));
    expect(details.getAllByRole("heading").map((heading) => heading.textContent)).toEqual([
      "Bearish FVG",
    ]);
  });

  test("says so when nothing is at the clicked position", () => {
    renderWithOverlay({ view: ANALYSED });

    act(() => latestFakeChart().click(BARS[0].time, 60000));

    const panel = within(screen.getByRole("region", { name: "標記明細" }));
    expect(panel.getByRole("status").textContent).toBe("這個位置沒有已開啟圖層的標記。");
  });

  test("invites a click before anything has been clicked", () => {
    renderWithOverlay({ view: ANALYSED });

    expect(screen.getByRole("region", { name: "標記明細" }).textContent).toBe(
      "點選圖表上的 K 線，查看那個位置的分析標記明細。",
    );
  });

  test("keeps the chart itself from redrawing when only the cursor moves", () => {
    renderWithOverlay({ view: ANALYSED });
    const candleDrawsBefore = latestFakeChart().setCandles.mock.calls.length;

    act(() => latestFakeChart().hover(BARS[0].time));

    expect(latestFakeChart().setCandles).toHaveBeenCalledTimes(candleDrawsBefore);
    expect(fakeCharts()).toHaveLength(1);
  });
});

describe("CandleChartSection setup layer", () => {
  const WITH_SETUPS = [...DEFAULT_OVERLAY_LAYERS, "setups"] as const;

  test("draws no setup while the setup layer is off", () => {
    renderWithOverlay({ view: ANALYSED });

    expect(latestDrawing().segments.map((segment) => segment.label)).not.toContain("Entry");
    expect(screen.getByRole<HTMLInputElement>("checkbox", { name: "Setup" }).checked).toBe(false);
  });

  test("draws the entry zone, the entry, the stop and the target of every setup, even without an analysis", () => {
    renderWithOverlay({ view: NO_ANALYSIS, layers: WITH_SETUPS, setups: SETUPS_READY });

    const drawing = latestDrawing();
    expect(drawing.rects.map((rect) => [rect.label, rect.tone, rect.fromIndex, rect.toIndex])).toEqual([
      ["Long Setup", "entry", 1, 2],
      ["Short Setup", "entry", 2, 2],
    ]);
    expect(drawing.segments.map((segment) => [segment.label, segment.tone, segment.price])).toEqual([
      ["Entry", "entry", 49000],
      ["SL", "stopLoss", 48960],
      ["TP", "takeProfit", 49080],
      ["Entry", "entry", 49060],
      ["SL", "stopLoss", 49100],
      ["TP", "takeProfit", 48980],
    ]);
  });

  test("draws the setups on top of the analysis markers when both are on", () => {
    renderWithOverlay({ view: ANALYSED, layers: WITH_SETUPS, setups: SETUPS_READY });

    const drawing = latestDrawing();
    expect(drawing.markers.map((marker) => marker.text)).toEqual(["iMSS", "BOS"]);
    expect(drawing.rects.map((rect) => rect.label)).toEqual([
      "FVG",
      "IFVG",
      "FVG",
      "BRK",
      "OB 47%",
      "Long Setup",
      "Short Setup",
    ]);
  });

  test("draws no setup while the dataset is missing, and points to the datasets page", () => {
    renderWithOverlay({
      view: NO_ANALYSIS,
      layers: WITH_SETUPS,
      setups: { kind: "missing", message: "沒有任何建好的資料集包含 BTC-USDT-SWAP" },
    });

    expect(latestDrawing()).toEqual(EMPTY_OVERLAY_DRAWING);
    expect(screen.getByRole("link", { name: "資料集" }).getAttribute("href")).toBe("/datasets");
    expect(screen.queryByRole("region", { name: "標記明細" })).toBeNull();
  });

  test("says above the chart which dataset version the setups come from", () => {
    renderWithOverlay({ view: NO_ANALYSIS, layers: WITH_SETUPS, setups: SETUPS_READY });

    const overlay = within(screen.getByRole("region", { name: "分析疊加" }));
    expect(overlay.getByText("資料集").nextElementSibling?.textContent).toBe("btc-eth-2026 v2");
  });

  test("shows the setup under a click with its plan, and its label marked as hindsight", () => {
    renderWithOverlay({ view: NO_ANALYSIS, layers: WITH_SETUPS, setups: SETUPS_READY });

    act(() => latestFakeChart().click(BARS[1].time, 49050));

    const details = within(screen.getByRole("list", { name: "這個位置的標記" }));
    expect(details.getAllByRole("heading").map((heading) => heading.textContent)).toEqual([
      "Setup order_block_retest_1h · 做多 Long",
    ]);
    const card = details.getByRole("listitem").textContent;
    expect(card).toContain("成立時價格 reference_price49,005.0");
    expect(card).toContain("成立之後才發生（事後資訊）");
    expect(screen.getByText(/^資料集 btc-eth-2026 v2/)).toBeTruthy();
  });

  test("lists the analysis markers and the setup that share a clicked position", () => {
    renderWithOverlay({ view: ANALYSED, layers: WITH_SETUPS, setups: SETUPS_READY });

    act(() => latestFakeChart().click(BARS[1].time, 49010));

    const details = within(screen.getByRole("list", { name: "這個位置的標記" }));
    expect(details.getAllByRole("heading").map((heading) => heading.textContent)).toEqual([
      "Bearish MSS",
      "Bearish FVG",
      "Bearish Breaker",
      "Bullish Order Block",
      "Setup order_block_retest_1h · 做多 Long",
    ]);
  });

  test("passes the setup switch on to the overlay", async () => {
    const user = userEvent.setup();
    const overlay = makeOverlay({ view: ANALYSED });
    renderSection(makeHistory(), false, BTC_SYMBOL, overlay);

    await user.click(screen.getByRole("checkbox", { name: "Setup" }));

    expect(overlay.toggleLayer).toHaveBeenCalledExactlyOnceWith("setups");
  });
});
