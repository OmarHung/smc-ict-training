// @vitest-environment happy-dom
import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, test, vi } from "vitest";

import {
  FAIR_VALUE_GAPS,
  LATEST_DEALING_RANGE,
  NEW_YORK_KILLZONE,
  ORDER_BLOCKS,
  RESULT_META,
  SESSIONS,
  STRUCTURE,
} from "@/test/analysisFixtures";
import { CHART_SETUPS, SETUPS_META } from "@/test/datasetFixtures";
import { BACKEND_UNREACHABLE } from "@/test/fixtures";
import { CLOSED_CANDLES } from "@/test/marketFixtures";

import { toCandleBar, type CandleBar } from "../candleBars";
import { OverlayControls } from "./OverlayControls";
import type { OverlayFilter } from "./overlayFilters";
import { DEFAULT_OVERLAY_LAYERS, type OverlayLayer } from "./overlayLayers";
import type {
  AnalysisOverlay,
  AnalysisOverlayView,
  OverlaySourceState,
} from "./useAnalysisOverlay";
import type { SetupOverlayView } from "./useSetupOverlay";

vi.mock("next/link", () => import("@/test/LinkStub"));

/** 12:00、13:00、14:00 三根 1H K 線；最後一根在 15:00 收盤，分析到 16:00。 */
const BARS: CandleBar[] = CLOSED_CANDLES.map(toCandleBar);

const SETTLED: OverlaySourceState[] = [
  { source: "structure", isLoading: false, error: null, isTruncated: false },
  { source: "fvg", isLoading: false, error: null, isTruncated: false },
  { source: "orderBlocks", isLoading: false, error: null, isTruncated: false },
];

function readyView(patch: Partial<Extract<AnalysisOverlayView, { kind: "ready" }>> = {}): AnalysisOverlayView {
  return {
    kind: "ready",
    meta: RESULT_META,
    data: {
      structure: STRUCTURE,
      fairValueGaps: FAIR_VALUE_GAPS,
      orderBlocks: ORDER_BLOCKS,
      liquidity: null,
      dealingRange: LATEST_DEALING_RANGE,
      sessions: null,
    },
    sources: SETTLED,
    ...patch,
  };
}

const SETUPS_OFF: SetupOverlayView = { kind: "off" };
const SETUPS_READY: SetupOverlayView = { kind: "ready", meta: SETUPS_META, setups: CHART_SETUPS };

function setup(
  view: AnalysisOverlayView,
  layers: readonly OverlayLayer[] = DEFAULT_OVERLAY_LAYERS,
  filters: readonly OverlayFilter[] = [],
  setups: SetupOverlayView = SETUPS_OFF,
) {
  const overlay: AnalysisOverlay = {
    view,
    setups,
    layers,
    toggleLayer: vi.fn(),
    filters,
    toggleFilter: vi.fn(),
    showsRates: true,
    toggleRates: vi.fn(),
    reload: vi.fn(),
  };
  render(<OverlayControls bars={BARS} overlay={overlay} symbol="BTC-USDT-SWAP" timeframe="1H" />);
  return overlay;
}

function notes(): string[] {
  const list = screen.queryByRole("list", { name: "分析疊加的說明" });
  return list === null ? [] : within(list).getAllByRole("listitem").map((item) => item.textContent ?? "");
}

function legend(): string[] {
  const list = screen.queryByRole("list", { name: "圖例" });
  return list === null ? [] : within(list).getAllByRole("listitem").map((item) => item.textContent ?? "");
}

describe("OverlayControls layers", () => {
  test("offers one switch per layer, with only the default ones on", () => {
    setup(readyView());

    const group = screen.getByRole("group", { name: "分析圖層 Overlay" });
    const switches = within(group).getAllByRole<HTMLInputElement>("checkbox");
    expect(switches.map((input) => [input.labels?.[0]?.textContent, input.checked])).toEqual([
      ["Swing", false],
      ["BOS / CHoCH / MSS", true],
      ["FVG", true],
      ["Order Block / Breaker", true],
      ["流動性", false],
      ["Premium / Discount", false],
      ["交易時段 Session", false],
      ["Kill Zone / Macro", false],
    ]);
  });

  test("switches the session layers one at a time", async () => {
    const user = userEvent.setup();
    const overlay = setup(readyView());

    await user.click(screen.getByRole("checkbox", { name: "交易時段 Session" }));
    await user.click(screen.getByRole("checkbox", { name: "Kill Zone / Macro" }));

    expect(vi.mocked(overlay.toggleLayer).mock.calls).toEqual([["sessions"], ["killzones"]]);
  });

  test("switches a single layer when its switch is pressed", async () => {
    const user = userEvent.setup();
    const overlay = setup(readyView());

    await user.click(screen.getByRole("checkbox", { name: "流動性" }));

    expect(overlay.toggleLayer).toHaveBeenCalledExactlyOnceWith("liquidity");
  });
});

describe("OverlayControls evidence", () => {
  test("shows the historical rates by default and switches them when pressed", async () => {
    const user = userEvent.setup();
    const overlay = setup(readyView());
    const input = screen.getByRole<HTMLInputElement>("checkbox", { name: "顯示歷史成立率" });

    expect(input.checked).toBe(true);
    await user.click(input);

    expect(overlay.toggleRates).toHaveBeenCalledOnce();
  });
});

describe("OverlayControls filters", () => {
  function filterSwitch(): HTMLInputElement {
    const group = screen.getByRole("group", { name: "標記篩選 Filter" });
    return within(group).getByRole<HTMLInputElement>("checkbox", { name: "隱藏已回測的區域" });
  }

  test("offers to hide the zones that were already tested, off by default", () => {
    setup(readyView());

    expect(filterSwitch().checked).toBe(false);
  });

  test("says exactly which zones are left once the filter is on", () => {
    setup(readyView());

    const group = screen.getByRole("group", { name: "標記篩選 Filter" });
    expect(group.textContent).toContain("只畫還沒被回測的區域（status = active）");
    expect(group.textContent).toContain("已回測（mitigated）、失效（invalidated）與過期（expired）的都不畫");
  });

  test("shows the filter as on and switches it when pressed", async () => {
    const user = userEvent.setup();
    const overlay = setup(readyView(), DEFAULT_OVERLAY_LAYERS, ["activeZonesOnly"]);

    await user.click(filterSwitch());

    expect(filterSwitch().checked).toBe(true);
    expect(overlay.toggleFilter).toHaveBeenCalledExactlyOnceWith("activeZonesOnly");
  });

  test("disables the filter while there is no analysis to show", () => {
    setup({ kind: "missing", message: "尚未有完成的分析" });

    expect(filterSwitch().disabled).toBe(true);
  });
});

describe("OverlayControls status", () => {
  test("says nothing about the analysis before a series is chosen", () => {
    setup({ kind: "idle" });

    expect(screen.queryByRole("status")).toBeNull();
    expect(screen.queryByRole("term")).toBeNull();
  });

  test("says it is looking for the latest completed analysis", () => {
    setup({ kind: "loading" });

    expect(screen.getByRole("status").textContent).toBe("正在讀取最新完成的分析…");
  });

  test("says no analysis has completed, that nothing is drawn, and where to create one", () => {
    setup({ kind: "missing", message: "BTC-USDT-SWAP 1H 尚未有完成的分析，請先以 POST /analysis/run 建立" });

    const status = screen.getByRole("status");
    expect(within(status).getByText("BTC-USDT-SWAP 1H 還沒有完成的分析")).toBeTruthy();
    expect(
      within(status).getByText("BTC-USDT-SWAP 1H 尚未有完成的分析，請先以 POST /analysis/run 建立"),
    ).toBeTruthy();
    expect(status.textContent).toContain("圖上沒有畫任何分析標記");
    expect(screen.getByRole("link", { name: "SMC / ICT 分析" }).getAttribute("href")).toBe("/analysis");
  });

  test("disables the analysis layer switches while there is no analysis to show", () => {
    setup({ kind: "missing", message: "尚未有完成的分析" });

    const group = screen.getByRole("group", { name: "分析圖層 Overlay" });
    const switches = within(group).getAllByRole<HTMLInputElement>("checkbox");
    expect(switches).toHaveLength(8);
    expect(switches.every((input) => input.disabled)).toBe(true);
  });

  test("explains the failure and reads again on request when the analysis cannot be read", async () => {
    const user = userEvent.setup();
    const overlay = setup({ kind: "error", error: BACKEND_UNREACHABLE });

    await user.click(screen.getByRole("button", { name: "重新讀取分析" }));

    const status = screen.getByRole("status");
    expect(status.textContent).toContain("無法取得分析結果");
    expect(status.textContent).toContain(BACKEND_UNREACHABLE.message);
    expect(status.textContent).toContain("(BACKEND_UNREACHABLE)");
    expect(overlay.reload).toHaveBeenCalledOnce();
  });

  test("shows which run the overlay comes from: rule version, fingerprint and analysed-until", () => {
    setup(readyView());

    const values = screen
      .getAllByRole("term")
      .map((term) => [term.textContent, term.nextElementSibling?.textContent]);
    expect(values).toEqual([
      ["Rule Version", "1.0.0"],
      ["設定指紋 config_fingerprint", "bfbaba9f9b826d9e"],
      ["分析到 analysed_until", "2026-12-25 16:00 UTC"],
      ["Run", "34b1cd0f"],
    ]);
  });

  test("shows a dash when the run does not report how far it went", () => {
    setup(readyView({ meta: { ...RESULT_META, analysed_until: null } }));

    const term = screen.getByText("分析到 analysed_until");
    expect(term.nextElementSibling?.textContent).toBe("—");
  });
});

describe("OverlayControls notes", () => {
  test("has nothing to add while every layer is complete and up to date", () => {
    setup(readyView());

    expect(notes()).toEqual([]);
  });

  test("says which results are still being read", () => {
    const sources = SETTLED.map((state) => ({ ...state, isLoading: state.source !== "structure" }));

    setup(readyView({ sources }));

    expect(notes()).toEqual(["正在讀取 FVG、Order Block / Breaker 的結果…"]);
  });

  test("says when a result was cut off at the limit instead of silently showing part of it", () => {
    const sources = SETTLED.map((state) => ({ ...state, isTruncated: state.source === "fvg" }));

    setup(readyView({ sources }));

    expect(notes()).toEqual([
      "FVG 的結果超過筆數上限，每一類只顯示最新的 5,000 筆；較早的 K 線上可能缺少標記。",
    ]);
  });

  test("names the results that could not be read and reads them again on request", async () => {
    const user = userEvent.setup();
    const sources = SETTLED.map((state) => ({
      ...state,
      error: state.source === "fvg" ? BACKEND_UNREACHABLE : null,
    }));
    const overlay = setup(readyView({ sources }));

    await user.click(screen.getByRole("button", { name: "重新讀取分析" }));

    expect(notes()).toEqual([
      `無法取得 FVG 的結果：${BACKEND_UNREACHABLE.message} (BACKEND_UNREACHABLE)重新讀取分析`,
    ]);
    expect(overlay.reload).toHaveBeenCalledOnce();
  });

  test("names the sessions when they are still being read or were cut off", () => {
    const sources: OverlaySourceState[] = [
      { source: "structure", isLoading: true, error: null, isTruncated: false },
      { source: "sessions", isLoading: true, error: null, isTruncated: true },
    ];

    setup(readyView({ sources }), ["breaks", "sessions"]);

    expect(notes()).toEqual([
      "正在讀取 市場結構、交易時段 的結果…",
      "交易時段 的結果超過筆數上限，每一類只顯示最新的 5,000 筆；較早的 K 線上可能缺少標記。",
    ]);
  });

  test("says so when a session layer is on but the run reported no session of that kind", () => {
    const view = readyView();
    const sessions = { sessions: [NEW_YORK_KILLZONE], opens: [] };
    const data = view.kind === "ready" ? { ...view.data, sessions } : undefined;

    setup(readyView({ data }), ["sessions", "killzones"]);

    expect(notes()).toEqual([
      "交易時段 Session 在載入的 K 線範圍內沒有已經結束的時段。" +
        "時間框架對不上時段的起訖時間時（例如 1D），分析不會回報那個時段。",
    ]);
  });

  test("has nothing to add about the sessions while there are some to draw", () => {
    const view = readyView();
    const data = view.kind === "ready" ? { ...view.data, sessions: SESSIONS } : undefined;

    setup(readyView({ data }), ["sessions", "killzones"]);

    expect(notes()).toEqual([]);
  });

  test("says up to when the analysis goes when the chart has later candles", () => {
    setup(readyView({ meta: { ...RESULT_META, analysed_until: "2026-12-25T14:00:00Z" } }));

    expect(notes()).toEqual(["分析只到 2026-12-25 14:00 UTC，之後的 K 線沒有分析結果。"]);
  });

  test("says which dealing range is drawn once premium and discount is switched on", () => {
    setup(readyView(), ["premiumDiscount"]);

    expect(notes()).toEqual([
      "Premium / Discount 只畫最新的一筆 Dealing Range，確認於 2026-12-25 15:00 UTC。",
    ]);
  });

  test("says so when premium and discount is on but the run has no dealing range", () => {
    const view = readyView();
    const data = view.kind === "ready" ? { ...view.data, dealingRange: null } : undefined;

    setup(readyView({ data }), ["premiumDiscount"]);

    expect(notes()).toEqual(["這次分析還沒有 Dealing Range，Premium / Discount 沒有可以畫的內容。"]);
  });
});

describe("OverlayControls legend", () => {
  test("explains the shapes of the layers that are switched on, and only those", () => {
    setup(readyView(), ["liquidity", "breaks"]);

    const entries = legend();
    expect(entries).toHaveLength(2);
    expect(entries[0]).toContain("BOS 是箭頭、CHoCH 是圓點、MSS 是方塊");
    expect(entries[1]).toContain("流動性價位是點狀的水平線");
  });

  test("says that only the sessions that are over are drawn, and where their names are", () => {
    setup(readyView(), ["killzones", "sessions"]);

    const entries = legend();
    expect(entries).toHaveLength(2);
    expect(entries[0]).toContain("交易時段是淡色的方框");
    expect(entries[0]).toContain("只畫已經結束的時段；進行中的時段要等結束後才會出現");
    expect(entries[1]).toContain("Kill Zone 與 Macro 時間窗也是方框");
    expect(entries[1]).toContain("同樣只畫已經結束的");
  });

  test("has no legend while every layer is off or nothing can be drawn", () => {
    setup(readyView(), []);
    expect(legend()).toEqual([]);
  });

  test("has no legend while there is no analysis", () => {
    setup({ kind: "missing", message: "尚未有完成的分析" });

    expect(legend()).toEqual([]);
  });
});

describe("OverlayControls setups", () => {
  const WITH_SETUPS: readonly OverlayLayer[] = [...DEFAULT_OVERLAY_LAYERS, "setups"];

  function setupSwitch(): HTMLInputElement {
    const group = screen.getByRole("group", { name: "Setup 圖層 Setup" });
    return within(group).getByRole<HTMLInputElement>("checkbox", { name: "Setup" });
  }

  function setupNotes(): string[] {
    const list = screen.queryByRole("list", { name: "Setup 圖層的說明" });
    return list === null ? [] : within(list).getAllByRole("listitem").map((item) => item.textContent ?? "");
  }

  function terms(): (string | null | undefined)[][] {
    return screen.getAllByRole("term").map((term) => [term.textContent, term.nextElementSibling?.textContent]);
  }

  test("offers the setup layer as a switch of its own, off at first", () => {
    setup(readyView());

    expect(setupSwitch().checked).toBe(false);
    expect(screen.getByRole("group", { name: "Setup 圖層 Setup" }).textContent).toContain(
      "Setup 來自資料集",
    );
  });

  test("switches the setup layer when its switch is pressed", async () => {
    const user = userEvent.setup();
    const overlay = setup(readyView());

    await user.click(setupSwitch());

    expect(overlay.toggleLayer).toHaveBeenCalledExactlyOnceWith("setups");
  });

  test("keeps the setup switch usable while there is no analysis: setups do not come from it", () => {
    setup({ kind: "missing", message: "尚未有完成的分析" });

    expect(setupSwitch().disabled).toBe(false);
  });

  test("says nothing about setups while the layer is off", () => {
    setup({ kind: "idle" });

    expect(screen.queryByRole("status")).toBeNull();
    expect(screen.queryByText(/資料集/, { selector: "dt" })).toBeNull();
    expect(setupNotes()).toEqual([]);
  });

  test("says it is reading the setups", () => {
    setup({ kind: "idle" }, WITH_SETUPS, [], { kind: "loading" });

    expect(setupSwitch().checked).toBe(true);
    expect(screen.getByRole("status").textContent).toBe("正在讀取 Setup…");
  });

  test("says no built dataset includes the symbol, that nothing is drawn, and where to build one", () => {
    const message = "沒有任何建好的資料集包含 BTC-USDT-SWAP，請先以 POST /datasets/build 建立";

    setup({ kind: "idle" }, WITH_SETUPS, [], { kind: "missing", message });

    const status = screen.getByRole("status");
    expect(within(status).getByText("還沒有任何建好的資料集包含 BTC-USDT-SWAP")).toBeTruthy();
    expect(within(status).getByText(message)).toBeTruthy();
    expect(status.textContent).toContain("圖上沒有畫任何 Setup");
    expect(screen.getByRole("link", { name: "資料集" }).getAttribute("href")).toBe("/datasets");
  });

  test("explains the failure and reads again on request when the setups cannot be read", async () => {
    const user = userEvent.setup();
    const overlay = setup({ kind: "idle" }, WITH_SETUPS, [], {
      kind: "error",
      error: BACKEND_UNREACHABLE,
    });

    await user.click(screen.getByRole("button", { name: "重新讀取 Setup" }));

    const status = screen.getByRole("status");
    expect(status.textContent).toContain("無法取得 Setup");
    expect(status.textContent).toContain(BACKEND_UNREACHABLE.message);
    expect(status.textContent).toContain("(BACKEND_UNREACHABLE)");
    expect(overlay.reload).toHaveBeenCalledOnce();
  });

  test("shows which dataset version the setups come from, and how many are drawn", () => {
    setup({ kind: "idle" }, WITH_SETUPS, [], SETUPS_READY);

    expect(terms()).toEqual([
      ["資料集", "btc-eth-2026 v2"],
      ["資料集範圍", "2026-06-01 00:00 UTC – 2026-12-26 00:00 UTC"],
      ["Setup Version", "1.1.0"],
      ["Label Version", "1.2.0"],
      ["配方指紋 recipe_fingerprint", "9f2c41d07ab35e68"],
      ["有效 Setup", "2 筆"],
    ]);
    expect(setupNotes()).toEqual([]);
  });

  test("shows the dataset beside the run of the analysis when both are on the chart", () => {
    setup(readyView(), WITH_SETUPS, [], SETUPS_READY);

    const labels = terms().map(([label]) => label);
    expect(labels).toEqual(expect.arrayContaining(["Rule Version", "Run", "資料集", "有效 Setup"]));
  });

  test("says when the setups were cut off at the limit instead of silently showing part of them", () => {
    const meta = { ...SETUPS_META, truncated: true };

    setup({ kind: "idle" }, WITH_SETUPS, [], { kind: "ready", meta, setups: CHART_SETUPS });

    expect(setupNotes()).toEqual([
      "Setup 超過筆數上限，只顯示最新的 5,000 筆；較早的 K 線上可能缺少 Setup。",
    ]);
  });

  test("says so when the dataset has no valid setup of this timeframe on the loaded candles", () => {
    setup({ kind: "idle" }, WITH_SETUPS, [], { kind: "ready", meta: SETUPS_META, setups: [] });

    expect(terms()).toContainEqual(["有效 Setup", "0 筆"]);
    expect(setupNotes()).toEqual([
      "這個資料集版本在載入的 K 線範圍內沒有 1H 的有效 Setup：" +
        "可能是 K 線不在資料集的範圍內，或這個版本的 Setup 定義不在 1H 上偵測。",
    ]);
  });

  test("explains what the setup lines mean, and that where they end is hindsight", () => {
    setup({ kind: "idle" }, WITH_SETUPS, [], SETUPS_READY);

    const legendText = screen.getByText(/^Setup：淡色的色塊是進場區域/).textContent;
    expect(legendText).toContain("紅色虛線是停損（SL），綠色虛線是停利（TP）");
    expect(legendText).toContain("線畫到哪裡為止是成立之後才知道的事");
  });

  test("leaves the setup legend out of the analysis legend", () => {
    setup(readyView(), ["breaks", "setups"], [], SETUPS_READY);

    expect(legend()).toHaveLength(1);
    expect(legend()[0]).toContain("BOS 是箭頭");
  });
});
