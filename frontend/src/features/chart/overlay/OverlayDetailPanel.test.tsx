// @vitest-environment happy-dom
import { render, screen, within } from "@testing-library/react";
import { describe, expect, test } from "vitest";

import { ACTIVE_FVG, BEARISH_MSS, RESULT_META } from "@/test/analysisFixtures";
import { CHART_SETUPS, LONG_SETUP, OPEN_SETUP, SETUPS_META } from "@/test/datasetFixtures";

import { toEpochSeconds } from "./barLookup";
import { OverlayDetailPanel } from "./OverlayDetailPanel";
import { EMPTY_OVERLAY_DATA, type OverlayItem } from "./overlayItems";
import type { AnalysisOverlayView } from "./useAnalysisOverlay";
import type { OverlaySelection } from "./useOverlayScene";
import type { SetupOverlayView } from "./useSetupOverlay";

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

const NO_ANALYSIS: AnalysisOverlayView = { kind: "missing", message: "尚未有完成的分析" };
const SETUPS_OFF: SetupOverlayView = { kind: "off" };
const SETUPS_READY: SetupOverlayView = { kind: "ready", meta: SETUPS_META, setups: CHART_SETUPS };

const SETUP_HIT: OverlayItem = { kind: "setup", layer: "setups", setup: LONG_SETUP };

function setup(
  view: AnalysisOverlayView,
  picked: OverlaySelection | null,
  setups: SetupOverlayView = SETUPS_OFF,
) {
  render(
    <OverlayDetailPanel
      pricePrecision={1}
      scope={{ symbol: "BTC-USDT-SWAP", timeframe: "1H" }}
      selection={picked}
      setups={setups}
      view={view}
    />,
  );
}

/** 卡片裡某一組欄位（例如「判斷依據」）的內容。 */
function groupFacts(card: HTMLElement, title: string): string[] {
  const group = within(card).getByText(title).parentElement;
  if (group === null) {
    throw new Error(`找不到「${title}」這一組`);
  }
  return facts(group);
}

function facts(container: HTMLElement): string[] {
  return within(container)
    .getAllByRole("term")
    .map((term) => `${term.textContent}：${term.nextElementSibling?.textContent}`);
}

describe("OverlayDetailPanel evidence", () => {
  test("gives the verdict, the numbers and the warning of a tested pattern", () => {
    setup(READY, selection([{ kind: "zone", layer: "fvg", zone: { ...ACTIVE_FVG, with_displacement: true } }]));

    const block = screen.getByRole("region", { name: "歷史證據" });
    expect(block.textContent).toContain("沒有證據比隨便挑一個時間進場好。扣成本：過去平均是賠的。");
    expect(block.textContent).toContain("這是過去的統計，不是這一次會成立的機率。");
    expect(block.textContent).toContain("成立率從價格第一次回到區域、那根收盤時起算");
    expect(facts(block)).toEqual([
      "成立率：48.9%",
      "隨機：46.7%",
      "打平約需：55.0%",
      "比隨機（百分點）：+2.1（-0.5～+4.9）",
      "扣成本平均：-0.13R（-0.19R～-0.07R）",
      "次數：1,893 次",
    ]);
  });

  test("says there is no number for a pattern that was never tested", () => {
    setup(READY, selection([{ kind: "zone", layer: "fvg", zone: ACTIVE_FVG }]));

    expect(screen.queryByRole("region", { name: "歷史證據" })).toBeNull();
    expect(screen.getByText(/歷史證據：沒有數字/)).toBeTruthy();
  });
});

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

describe("OverlayDetailPanel with setups", () => {
  function cards(): HTMLElement[] {
    return within(screen.getByRole("list", { name: "這個位置的標記" })).getAllByRole("listitem");
  }

  test("is not shown while neither an analysis nor a setup is on the chart", () => {
    setup(NO_ANALYSIS, null, { kind: "missing", message: "沒有任何建好的資料集" });

    expect(screen.queryByRole("region")).toBeNull();
  });

  test("is shown for the setups alone, without any analysis on the chart", () => {
    setup(NO_ANALYSIS, null, SETUPS_READY);

    expect(screen.getByRole("region", { name: "標記明細" }).textContent).toContain(
      "點選圖表上的 K 線",
    );
  });

  test("lists a setup under the click with its plan and the price at the moment it formed", () => {
    setup(NO_ANALYSIS, selection([SETUP_HIT]), SETUPS_READY);

    const [card] = cards();
    expect(within(card).getByRole("heading").textContent).toBe(
      "Setup order_block_retest_1h · 做多 Long",
    );
    expect(facts(card)).toEqual(
      expect.arrayContaining([
        "成立時間 detected_at：2026-12-25 13:00 UTC",
        "進場區域 Entry Zone：48,990.0 – 49,010.0",
        "進場 Entry：49,000.0",
        "停損 Stop Loss：48,960.0",
        "停利 Take Profit：49,080.0",
        "成立時價格 reference_price：49,005.0",
        "風報比 RR：2",
      ]),
    );
  });

  test("shows the bias, the sessions and the conditions the setup was judged by", () => {
    setup(NO_ANALYSIS, selection([SETUP_HIT]), SETUPS_READY);

    expect(groupFacts(cards()[0], "判斷依據")).toEqual(
      expect.arrayContaining([
        "定義：order_block_retest_1h（v1.0.0）",
        "方向：做多 Long",
        "HTF Bias：bullish",
        "時段 Sessions：new_york、new_york_killzone",
        "未通過的必要條件 failed_required：無",
        "碰到的排除條件 hit_exclusions：無",
        "成立的加分條件 optional_met：in_killzone",
      ]),
    );
  });

  test("marks the label as something that happened after the setup formed, apart from the rest", () => {
    setup(NO_ANALYSIS, selection([SETUP_HIT]), SETUPS_READY);

    const [card] = cards();
    const hindsight = groupFacts(card, "成立之後才發生（事後資訊）");
    expect(hindsight).toEqual(
      expect.arrayContaining([
        "結果 outcome：先到停利 TP first",
        "R realized_r：+2.00 R",
        "判定依據 resolution：單根 K 線",
      ]),
    );
    expect(groupFacts(card, "判斷依據").some((fact) => fact.startsWith("結果 outcome"))).toBe(false);
    expect(card.textContent).toContain("不是成立當下已知的條件");
  });

  test("marks a later invalidation as hindsight too", () => {
    const hit: OverlayItem = { kind: "setup", layer: "setups", setup: OPEN_SETUP };

    setup(NO_ANALYSIS, selection([hit]), SETUPS_READY);

    expect(groupFacts(cards()[0], "成立之後才發生（事後資訊）")).toEqual(
      expect.arrayContaining([
        "失效時間 invalidated_at：2026-12-25 15:00 UTC",
        "失效原因 invalidation_reason：entry_zone_invalidated",
      ]),
    );
  });

  test("has no hindsight section on an analysis marker", () => {
    setup(READY, selection(HITS));

    expect(screen.queryByText("成立之後才發生（事後資訊）")).toBeNull();
  });

  test("states which dataset version the setups come from, and no rule version of an analysis that is not there", () => {
    setup(NO_ANALYSIS, selection([SETUP_HIT]), SETUPS_READY);

    expect(screen.getByText(/^資料集 /).textContent).toBe(
      "資料集 btc-eth-2026 v2 · Setup Version 1.1.0 · Label Version 1.2.0 · recipe_fingerprint 9f2c41d07ab35e68",
    );
    expect(screen.queryByText(/^Rule Version/)).toBeNull();
  });

  test("states both sources when the click lands on an analysis marker and a setup", () => {
    setup(READY, selection([...HITS, SETUP_HIT]), SETUPS_READY);

    expect(screen.getByText(/^Rule Version/)).toBeTruthy();
    expect(screen.getByText(/^資料集 /)).toBeTruthy();
    expect(cards()).toHaveLength(3);
  });

  test("states only the analysis when no setup is under the click", () => {
    setup(READY, selection(HITS), SETUPS_READY);

    expect(screen.getByText(/^Rule Version/)).toBeTruthy();
    expect(screen.queryByText(/^資料集 /)).toBeNull();
  });
});
