import { TickMarkType, type Time } from "lightweight-charts";
import { describe, expect, test } from "vitest";

import {
  decimalPlaces,
  formatCrosshairTime,
  formatPrice,
  formatTickMark,
  resolvePricePrecision,
  toPriceFormat,
} from "./chartFormat";

/** 2026-12-25 15:04:09 UTC */
const TIME = (Date.UTC(2026, 11, 25, 15, 4, 9) / 1000) as Time;

describe("formatTickMark", () => {
  test.each([
    [TickMarkType.Year, "2026"],
    [TickMarkType.Month, "2026-12"],
    [TickMarkType.DayOfMonth, "12-25"],
    [TickMarkType.Time, "15:04"],
    [TickMarkType.TimeWithSeconds, "15:04:09"],
  ])("labels tick mark type %s in utc", (tickMarkType, expected) => {
    expect(formatTickMark(TIME, tickMarkType)).toBe(expected);
  });

  test("does not shift the day for a time just after midnight utc", () => {
    const midnight = (Date.UTC(2026, 11, 25, 0, 0, 0) / 1000) as Time;

    expect(formatTickMark(midnight, TickMarkType.DayOfMonth)).toBe("12-25");
    expect(formatTickMark(midnight, TickMarkType.Time)).toBe("00:00");
  });

  test("leaves other kinds of time to the chart's own formatter", () => {
    expect(formatTickMark("2026-12-25", TickMarkType.DayOfMonth)).toBeNull();
    expect(formatTickMark({ year: 2026, month: 12, day: 25 }, TickMarkType.Year)).toBeNull();
  });
});

describe("formatCrosshairTime", () => {
  test("labels a utc timestamp down to the minute", () => {
    expect(formatCrosshairTime(TIME)).toBe("2026-12-25 15:04");
  });

  test("passes a date string through and pads a business day", () => {
    expect(formatCrosshairTime("2026-12-25")).toBe("2026-12-25");
    expect(formatCrosshairTime({ year: 2026, month: 3, day: 5 })).toBe("2026-03-05");
  });
});

describe("decimalPlaces", () => {
  test.each([
    [5, 0],
    [1, 0],
    [0.5, 1],
    [0.1, 1],
    [0.01, 2],
    [0.25, 2],
    [0.0001, 4],
    [0.00000001, 8],
    [0.000000000001, 12],
  ])("needs %d → %d decimal places", (step, expected) => {
    expect(decimalPlaces(step)).toBe(expected);
  });
});

describe("resolvePricePrecision", () => {
  test("follows the tick size of the symbol", () => {
    expect(resolvePricePrecision(0.1)).toBe(1);
    expect(resolvePricePrecision(0.01)).toBe(2);
  });

  test.each([null, 0, -0.1, Number.NaN, Number.POSITIVE_INFINITY])(
    "is unknown for the tick size %j",
    (tickSize) => {
      expect(resolvePricePrecision(tickSize)).toBeNull();
    },
  );
});

describe("toPriceFormat", () => {
  test("uses the tick size as the minimum price move", () => {
    expect(toPriceFormat(0.1)).toEqual({ type: "price", precision: 1, minMove: 0.1 });
  });

  test("keeps the chart's own format when the specification was never synced", () => {
    expect(toPriceFormat(null)).toBeNull();
  });
});

describe("formatPrice", () => {
  test("shows the decimals of the tick size when it is known", () => {
    expect(formatPrice(49025, 1)).toBe("49,025.0");
    expect(formatPrice(49002.92, 1)).toBe("49,002.9");
  });

  test("shows the value as received when the tick size is unknown", () => {
    expect(formatPrice(49025, null)).toBe("49,025");
    expect(formatPrice(0.0123, null)).toBe("0.0123");
  });
});
