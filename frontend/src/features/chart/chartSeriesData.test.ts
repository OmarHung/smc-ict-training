import { describe, expect, test } from "vitest";

import { FAKE_CHART_COLORS as COLORS } from "@/test/fakeChartInstance";
import { CLOSED_CANDLES, UNCLOSED_CANDLE } from "@/test/marketFixtures";

import { toCandleBar, type CandleBar } from "./candleBars";
import {
  toCandlestickData,
  toUnclosedMarkers,
  toVolumeData,
  UNCLOSED_MARKER_TEXT,
} from "./chartSeriesData";

const CLOSED_BAR = toCandleBar(CLOSED_CANDLES[0]);
const UNCLOSED_BAR = toCandleBar(UNCLOSED_CANDLE);
const FALLING_BAR: CandleBar = { ...CLOSED_BAR, close: CLOSED_BAR.open - 1 };

describe("toCandlestickData", () => {
  test("draws a closed candle with the series colours", () => {
    expect(toCandlestickData(CLOSED_BAR, COLORS)).toEqual({
      time: CLOSED_BAR.time,
      open: 49_000,
      high: 49_030,
      low: 48_980,
      close: 49_005,
    });
  });

  test("draws an unclosed candle in translucent amber so it cannot pass for a closed one", () => {
    const point = toCandlestickData(UNCLOSED_BAR, COLORS);

    expect(point).toMatchObject({
      time: UNCLOSED_BAR.time,
      color: `${COLORS.unclosed}59`,
      borderColor: COLORS.unclosed,
      wickColor: COLORS.unclosed,
    });
    expect([COLORS.up, COLORS.down]).not.toContain(point.borderColor);
  });
});

describe("toVolumeData", () => {
  test.each([
    ["a rising candle", CLOSED_BAR, COLORS.up],
    ["a flat candle", { ...CLOSED_BAR, close: CLOSED_BAR.open }, COLORS.up],
    ["a falling candle", FALLING_BAR, COLORS.down],
    ["an unclosed candle", UNCLOSED_BAR, COLORS.unclosed],
  ])("colours the volume of %s", (_label, bar, color) => {
    expect(toVolumeData(bar, COLORS)).toEqual({
      time: bar.time,
      value: bar.volume,
      color: `${color}80`,
    });
  });
});

describe("toUnclosedMarkers", () => {
  test("labels each unclosed candle in words, not by colour alone", () => {
    const markers = toUnclosedMarkers([CLOSED_BAR, UNCLOSED_BAR], COLORS);

    expect(markers).toEqual([
      {
        time: UNCLOSED_BAR.time,
        position: "aboveBar",
        shape: "arrowDown",
        color: COLORS.unclosed,
        text: "未收盤",
      },
    ]);
    expect(UNCLOSED_MARKER_TEXT).toBe("未收盤");
  });

  test("adds no marker when every candle has closed", () => {
    expect(toUnclosedMarkers([CLOSED_BAR, FALLING_BAR], COLORS)).toEqual([]);
  });
});
