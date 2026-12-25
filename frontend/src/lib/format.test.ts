import { describe, expect, test } from "vitest";

import { EMPTY_VALUE, formatLatencyMs, formatUtcDateTime, formatUtcTime } from "./format";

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
