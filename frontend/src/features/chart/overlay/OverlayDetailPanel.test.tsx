// @vitest-environment happy-dom
import { render, screen, within } from "@testing-library/react";
import { describe, expect, test } from "vitest";

import { ACTIVE_FVG, BEARISH_MSS, RESULT_META } from "@/test/analysisFixtures";

import { toEpochSeconds } from "./barLookup";
import { OverlayDetailPanel } from "./OverlayDetailPanel";
import { EMPTY_OVERLAY_DATA, type OverlayItem } from "./overlayItems";
import type { AnalysisOverlayView } from "./useAnalysisOverlay";
import type { OverlaySelection } from "./useOverlayScene";

const READY: AnalysisOverlayView = {
  kind: "ready",
  meta: RESULT_META,
  data: EMPTY_OVERLAY_DATA,
  sources: [],
};

const HITS: OverlayItem[] = [
  { kind: "break", layer: "breaks", structureBreak: BEARISH_MSS },
  { kind: "zone", layer: "fvg", zone: ACTIVE_FVG },
];

function selection(hits: readonly OverlayItem[]): OverlaySelection {
  return {
    click: { time: toEpochSeconds("2026-12-25T13:00:00Z"), price: 49010, tolerance: 6 },
    hits,
  };
}

function setup(view: AnalysisOverlayView, picked: OverlaySelection | null) {
  render(<OverlayDetailPanel pricePrecision={1} selection={picked} view={view} />);
}

function facts(container: HTMLElement): string[] {
  return within(container)
    .getAllByRole("term")
    .map((term) => `${term.textContent}：${term.nextElementSibling?.textContent}`);
}

describe("OverlayDetailPanel", () => {
  test("is not shown while there is no analysis on the chart", () => {
    setup({ kind: "missing", message: "尚未有完成的分析" }, null);

    expect(screen.queryByRole("region")).toBeNull();
  });

  test("invites a click before anything has been clicked", () => {
    setup(READY, null);

    expect(screen.getByRole("region", { name: "標記明細" }).textContent).toContain(
      "點選圖表上的 K 線，查看那個位置的分析標記明細。",
    );
  });

  test("says where the click was and that no marker of the layers in use is there", () => {
    setup(READY, selection([]));

    const panel = screen.getByRole("region", { name: "標記明細" });
    expect(within(panel).getByText(/^點選的位置/).textContent).toBe(
      "點選的位置：2026-12-25 13:00 UTC，價格 49,010.0",
    );
    expect(within(panel).getByRole("status").textContent).toBe(
      "這個位置沒有已開啟圖層的標記。",
    );
    expect(within(panel).queryByRole("list")).toBeNull();
  });

  test("lists every marker at the clicked position with its concept, times and price", () => {
    setup(READY, selection(HITS));

    const [shift, gap] = within(screen.getByRole("list", { name: "這個位置的標記" })).getAllByRole(
      "listitem",
    );
    expect(within(shift).getByRole("heading").textContent).toBe("Bearish MSS");
    expect(facts(shift).slice(0, 3)).toEqual([
      "發生時間：2026-12-25 13:00 UTC",
      "確認時間：2026-12-25 14:00 UTC",
      "被突破的價位：48,990.0",
    ]);
    expect(within(gap).getByRole("heading").textContent).toBe("Bearish FVG");
    expect(facts(gap)).toContain("價格區間：49,000.0 – 49,020.0");
  });

  test("shows the flags a marker was judged by and its current state", () => {
    setup(READY, selection(HITS));

    const [shift, gap] = within(screen.getByRole("list", { name: "這個位置的標記" })).getAllByRole(
      "listitem",
    );
    expect(within(shift).getByText("判斷依據")).toBeTruthy();
    expect(facts(shift)).toEqual(
      expect.arrayContaining(["scope：internal", "with_displacement：是", "after_sweep：否"]),
    );
    expect(within(shift).queryByText("狀態")).toBeNull();
    expect(within(gap).getByText("狀態")).toBeTruthy();
    expect(facts(gap)).toEqual(expect.arrayContaining(["status：active", "fill_ratio：0%"]));
  });

  test("states the rule version and the configuration fingerprint the markers were computed with", () => {
    setup(READY, selection(HITS));

    expect(screen.getByText(/^Rule Version/).textContent).toBe(
      "Rule Version 1.0.0 · config_fingerprint bfbaba9f9b826d9e",
    );
  });
});
