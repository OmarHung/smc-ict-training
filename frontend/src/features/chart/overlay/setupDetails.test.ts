import { describe, expect, test } from "vitest";

import { BULLISH_BOS } from "@/test/analysisFixtures";
import { LONG_SETUP, OPEN_SETUP, UNFILLED_SETUP } from "@/test/datasetFixtures";
import type { Setup } from "@/types/dataset";

import { describeOverlayItem, type DetailFact, type OverlayDetail } from "./overlayDetails";

const SCOPE = { symbol: "BTC-USDT-SWAP", timeframe: "1H" } as const;

/** BTC-USDT-SWAP 的 tick size 是 0.1：價格顯示一位小數。 */
const PRECISION = 1;

function describe_(setup: Setup, precision: number | null = PRECISION): OverlayDetail {
  return describeOverlayItem({ kind: "setup", layer: "setups", setup }, precision, SCOPE);
}

function valueOf(facts: readonly DetailFact[] | undefined, label: string): string | undefined {
  return facts?.find((fact) => fact.label === label)?.value;
}

function labels(facts: readonly DetailFact[] | undefined): string[] {
  return (facts ?? []).map((fact) => fact.label);
}

describe("describing a setup", () => {
  test("names the definition that found it and its direction", () => {
    expect(describe_(LONG_SETUP).concept).toBe("Setup order_block_retest_1h · 做多 Long");
    expect(describe_(UNFILLED_SETUP).concept).toBe("Setup ote_entry_1h · 做空 Short");
  });

  test("identifies each setup by its id so two at the same spot stay apart", () => {
    expect(describe_(LONG_SETUP).key).toBe(`setup:${LONG_SETUP.setup_id}`);
    expect(describe_(UNFILLED_SETUP).key).not.toBe(describe_(LONG_SETUP).key);
  });

  test("shows when it formed and the whole plan at the precision of the chart", () => {
    expect(describe_(LONG_SETUP).rows).toEqual([
      { label: "成立時間 detected_at", value: "2026-12-25 13:00 UTC" },
      { label: "到期 expires_at", value: "2026-12-26 13:00 UTC" },
      { label: "進場區域 Entry Zone", value: "48,990.0 – 49,010.0" },
      { label: "進場 Entry", value: "49,000.0" },
      { label: "停損 Stop Loss", value: "48,960.0" },
      { label: "停利 Take Profit", value: "49,080.0" },
      { label: "成立時價格 reference_price", value: "49,005.0" },
      { label: "風報比 RR", value: "2" },
    ]);
  });

  test("shows prices as received when the contract specification was never synced", () => {
    expect(valueOf(describe_(LONG_SETUP, null).rows, "成立時價格 reference_price")).toBe("49,005");
  });

  test("shows the bias, the sessions and the conditions it was judged by", () => {
    const { basis } = describe_(LONG_SETUP);

    expect(valueOf(basis, "定義")).toBe("order_block_retest_1h（v1.0.0）");
    expect(valueOf(basis, "方向")).toBe("做多 Long");
    expect(valueOf(basis, "HTF Bias")).toBe("bullish");
    expect(valueOf(basis, "時段 Sessions")).toBe("new_york、new_york_killzone");
    expect(valueOf(basis, "未通過的必要條件 failed_required")).toBe("無");
    expect(valueOf(basis, "碰到的排除條件 hit_exclusions")).toBe("無");
    expect(valueOf(basis, "成立的加分條件 optional_met")).toBe("in_killzone");
  });

  test("says so when the bias is unknown and no session was open", () => {
    const { basis } = describe_(UNFILLED_SETUP);

    expect(valueOf(basis, "HTF Bias")).toBe("—");
    expect(valueOf(basis, "時段 Sessions")).toBe("無");
  });

  test("keeps the label apart from what was known when the setup formed", () => {
    const detail = describe_(LONG_SETUP);

    expect(valueOf(detail.hindsight, "結果 outcome")).toBe("先到停利 TP first");
    expect(valueOf(detail.hindsight, "R realized_r")).toBe("+2.00 R");
    expect(valueOf(detail.hindsight, "出場價 exit_price")).toBe("49,080.0");
    expect(valueOf(detail.hindsight, "判定依據 resolution")).toBe("單根 K 線");
    const known = [...labels(detail.rows), ...labels(detail.basis), ...labels(detail.status)];
    expect(known.filter((label) => labels(detail.hindsight).includes(label))).toEqual([]);
  });

  test("puts a later invalidation with the hindsight, never with the plan", () => {
    const detail = describe_(OPEN_SETUP);

    expect(valueOf(detail.hindsight, "失效時間 invalidated_at")).toBe("2026-12-25 15:00 UTC");
    expect(valueOf(detail.hindsight, "失效原因 invalidation_reason")).toBe("entry_zone_invalidated");
    expect(valueOf(detail.hindsight, "結果 outcome")).toBe("結果未知 Incomplete");
    expect(labels(detail.rows)).not.toContain("失效時間 invalidated_at");
    expect(labels(detail.basis)).not.toContain("失效時間 invalidated_at");
  });

  test("has no hindsight for a setup that has neither a label nor an invalidation", () => {
    expect(describe_({ ...LONG_SETUP, label: null }).hindsight).toEqual([]);
  });

  test("has no state of its own: what happened later is hindsight", () => {
    expect(describe_(LONG_SETUP).status).toEqual([]);
  });
});

describe("describing an analysis marker", () => {
  test("has no hindsight section", () => {
    const detail = describeOverlayItem(
      { kind: "break", layer: "breaks", structureBreak: BULLISH_BOS },
      PRECISION,
      SCOPE,
    );

    expect(detail.hindsight).toBeUndefined();
  });
});
