import { describe, expect, test } from "vitest";

import {
  EMPTY_VALUE,
  formatCount,
  formatDecimal,
  formatFixed,
  formatLatencyMs,
  formatUtcDateTime,
  formatUtcMinute,
  formatUtcTime,
  shortRunId,
} from "./format";

describe("formatLatencyMs", () => {
  test.each([
    [1.2, "1.2"],
    [0.4, "0.4"],
    [0, "0.0"],
    [12, "12.0"],
    [1.25, "1.3"],
    [1234.56, "1,234.6"],
  ])("formats %d with one decimal place", (latency, expected) => {
    expect(formatLatencyMs(latency)).toBe(expected);
  });

  test.each([Number.NaN, Number.POSITIVE_INFINITY])("shows a dash for %d", (latency) => {
    expect(formatLatencyMs(latency)).toBe(EMPTY_VALUE);
  });
});

describe("formatUtcDateTime", () => {
  test("formats an iso timestamp in utc", () => {
    expect(formatUtcDateTime("2026-12-25T15:30:00Z")).toBe("2026-12-25 15:30:00 UTC");
  });

  test("converts a timestamp with an offset to utc", () => {
    expect(formatUtcDateTime("2026-12-25T23:30:00+08:00")).toBe("2026-12-25 15:30:00 UTC");
  });

  test("formats epoch milliseconds", () => {
    expect(formatUtcDateTime(Date.UTC(2026, 11, 25, 15, 30, 5))).toBe("2026-12-25 15:30:05 UTC");
  });

  test.each(["", "not a date", Number.NaN])("shows a dash for the invalid value %j", (value) => {
    expect(formatUtcDateTime(value)).toBe(EMPTY_VALUE);
  });
});

describe("formatUtcTime", () => {
  test("keeps only the time of day", () => {
    expect(formatUtcTime("2026-12-25T15:30:00Z")).toBe("15:30:00 UTC");
  });

  test("shows a dash for an invalid value", () => {
    expect(formatUtcTime("not a date")).toBe(EMPTY_VALUE);
  });
});

describe("formatCount", () => {
  test.each([
    [0, "0"],
    [720, "720"],
    [103295, "103,295"],
    [343015, "343,015"],
  ])("formats %d with thousands separators", (count, expected) => {
    expect(formatCount(count)).toBe(expected);
  });

  test("shows a dash when the count is not a finite number", () => {
    expect(formatCount(Number.NaN)).toBe(EMPTY_VALUE);
  });
});

describe("formatDecimal", () => {
  test.each([
    [0.01, "0.01"],
    [0.1, "0.1"],
    [100, "100"],
    [8828.6651, "8,828.6651"],
    [0.00000001, "0.00000001"],
  ])("shows %d as it is, without padding zeros", (value, expected) => {
    expect(formatDecimal(value)).toBe(expected);
  });

  test("shows a dash when the value is not a finite number", () => {
    expect(formatDecimal(Number.POSITIVE_INFINITY)).toBe(EMPTY_VALUE);
  });
});

describe("formatFixed", () => {
  test("pads to the requested number of decimal places", () => {
    expect(formatFixed(49456.3, 2)).toBe("49,456.30");
    expect(formatFixed(47936, 1)).toBe("47,936.0");
  });

  test("rounds to the requested number of decimal places", () => {
    expect(formatFixed(1.005, 0)).toBe("1");
  });

  test("shows a value that rounds to zero without a minus sign", () => {
    expect(formatFixed(-0.004, 2)).toBe("0.00");
    expect(formatFixed(-0, 2)).toBe("0.00");
    expect(formatFixed(-0.005, 2)).toBe("-0.01");
  });

  test("shows a dash when the value is not a finite number", () => {
    expect(formatFixed(Number.NaN, 2)).toBe(EMPTY_VALUE);
  });
});

describe("formatUtcMinute", () => {
  test("formats an iso timestamp in utc down to the minute", () => {
    expect(formatUtcMinute("2026-12-25T15:30:59Z")).toBe("2026-12-25 15:30 UTC");
  });

  test("converts a timestamp with an offset to utc", () => {
    expect(formatUtcMinute("2026-12-26T00:00:00+08:00")).toBe("2026-12-25 16:00 UTC");
  });

  test("formats epoch milliseconds", () => {
    expect(formatUtcMinute(Date.UTC(2026, 11, 25, 16))).toBe("2026-12-25 16:00 UTC");
  });

  test("shows a dash for an invalid value", () => {
    expect(formatUtcMinute("not a date")).toBe(EMPTY_VALUE);
  });
});

describe("shortRunId", () => {
  test("keeps the first block of the uuid, enough to tell runs apart on screen", () => {
    expect(shortRunId("34b1cd0f-3909-4223-bbe2-a7cbe244be8c")).toBe("34b1cd0f");
  });
});
