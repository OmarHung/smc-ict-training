import { describe, expect, test } from "vitest";

import {
  LATEST_DEALING_RANGE,
  LONDON_SESSION,
  NEW_YORK_KILLZONE,
  SESSIONS,
} from "@/test/analysisFixtures";
import { CLOSED_CANDLES, UNCLOSED_CANDLE } from "@/test/marketFixtures";

import { toCandleBar } from "../candleBars";
import { EMPTY_OVERLAY_DATA, type OverlayData } from "./overlayItems";
import {
  describeAnalysisGap,
  describeDealingRange,
  describeEmptySessionLayers,
  describeTruncation,
} from "./overlayNotes";

const LIMIT = 5000;
/** 12:00、13:00、14:00 三根已收盤的 1H K 線，最後一根在 15:00 收盤。 */
const BARS = CLOSED_CANDLES.map(toCandleBar);

describe("describeTruncation", () => {
  test("says nothing while every source returned all of its results", () => {
    const sources = [
      { source: "structure", isTruncated: false },
      { source: "fvg", isTruncated: false },
    ] as const;

    expect(describeTruncation(sources, LIMIT)).toBeNull();
  });

  test("says nothing while no source is in use", () => {
    expect(describeTruncation([], LIMIT)).toBeNull();
  });

  test("names the source that was cut off and how many results are shown", () => {
    const sources = [
      { source: "structure", isTruncated: false },
      { source: "fvg", isTruncated: true },
    ] as const;

    expect(describeTruncation(sources, LIMIT)).toBe(
      "FVG 的結果超過筆數上限，每一類只顯示最新的 5,000 筆；較早的 K 線上可能缺少標記。",
    );
  });

  test("names every source that was cut off", () => {
    const sources = [
      { source: "structure", isTruncated: true },
      { source: "orderBlocks", isTruncated: false },
      { source: "liquidity", isTruncated: true },
    ] as const;

    expect(describeTruncation(sources, LIMIT)).toBe(
      "市場結構、流動性 的結果超過筆數上限，每一類只顯示最新的 5,000 筆；較早的 K 線上可能缺少標記。",
    );
  });

  test("names the sessions when their results were cut off", () => {
    const sources = [{ source: "sessions", isTruncated: true }] as const;

    expect(describeTruncation(sources, LIMIT)).toBe(
      "交易時段 的結果超過筆數上限，每一類只顯示最新的 5,000 筆；較早的 K 線上可能缺少標記。",
    );
  });

  test("states the limit that was actually used", () => {
    const sources = [{ source: "orderBlocks", isTruncated: true }] as const;

    expect(describeTruncation(sources, 200)).toContain("只顯示最新的 200 筆");
  });
});

describe("describeAnalysisGap", () => {
  test("says nothing when the analysis covers the last closed candle", () => {
    expect(describeAnalysisGap("2026-12-25T15:00:00Z", BARS)).toBeNull();
    expect(describeAnalysisGap("2026-12-25T16:00:00Z", BARS)).toBeNull();
  });

  test("says up to when the analysis goes when later candles are on the chart", () => {
    expect(describeAnalysisGap("2026-12-25T14:00:00Z", BARS)).toBe(
      "分析只到 2026-12-25 14:00 UTC，之後的 K 線沒有分析結果。",
    );
  });

  test("does not count a candle that has not closed, which no analysis can cover", () => {
    const bars = [...BARS, toCandleBar(UNCLOSED_CANDLE)];

    expect(describeAnalysisGap("2026-12-25T15:00:00Z", bars)).toBeNull();
  });

  test("says nothing when the run does not report how far it went, or no candle has closed", () => {
    expect(describeAnalysisGap(null, BARS)).toBeNull();
    expect(describeAnalysisGap("2026-12-25T14:00:00Z", [toCandleBar(UNCLOSED_CANDLE)])).toBeNull();
    expect(describeAnalysisGap("2026-12-25T14:00:00Z", [])).toBeNull();
  });
});

describe("describeDealingRange", () => {
  test("says only the latest range is drawn and when it was confirmed", () => {
    expect(describeDealingRange(LATEST_DEALING_RANGE)).toBe(
      "Premium / Discount 只畫最新的一筆 Dealing Range，確認於 2026-12-25 15:00 UTC。",
    );
  });

  test("says so when the run has no dealing range yet", () => {
    expect(describeDealingRange(null)).toBe(
      "這次分析還沒有 Dealing Range，Premium / Discount 沒有可以畫的內容。",
    );
  });
});

describe("describeEmptySessionLayers", () => {
  const DATA: OverlayData = { ...EMPTY_OVERLAY_DATA, sessions: SESSIONS };
  const ONLY_KILLZONES: OverlayData = {
    ...EMPTY_OVERLAY_DATA,
    sessions: { sessions: [NEW_YORK_KILLZONE], opens: [] },
  };

  test("says nothing while the layers that are on have sessions to draw", () => {
    expect(describeEmptySessionLayers(DATA, ["sessions", "killzones"])).toBeNull();
  });

  test("says nothing while the session layers are off or their results have not arrived", () => {
    expect(describeEmptySessionLayers(ONLY_KILLZONES, ["fvg"])).toBeNull();
    expect(describeEmptySessionLayers(EMPTY_OVERLAY_DATA, ["sessions", "killzones"])).toBeNull();
  });

  test("says so when a layer is on but the run reported no session of its kind", () => {
    expect(describeEmptySessionLayers(ONLY_KILLZONES, ["sessions", "killzones"])).toBe(
      "交易時段 Session 在載入的 K 線範圍內沒有已經結束的時段。" +
        "時間框架對不上時段的起訖時間時（例如 1D），分析不會回報那個時段。",
    );
  });

  test("names both layers when the run reported no session at all", () => {
    const none: OverlayData = { ...EMPTY_OVERLAY_DATA, sessions: { sessions: [], opens: SESSIONS.opens } };

    expect(describeEmptySessionLayers(none, ["killzones", "sessions"])).toContain(
      "交易時段 Session、Kill Zone / Macro 在載入的 K 線範圍內沒有已經結束的時段。",
    );
  });

  test("counts the sessions the run reported, whether or not their candles are loaded", () => {
    const earlier: OverlayData = {
      ...EMPTY_OVERLAY_DATA,
      sessions: { sessions: [LONDON_SESSION], opens: [] },
    };

    expect(describeEmptySessionLayers(earlier, ["sessions"])).toBeNull();
  });
});
