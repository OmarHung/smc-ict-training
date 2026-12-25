import { describe, expect, test } from "vitest";

import { CLOSED_CANDLES } from "@/test/marketFixtures";

import { toCandleBar } from "../candleBars";
import {
  createBarLookup,
  findBarAtOpen,
  findEndIndex,
  findLastOpenBefore,
  findStartIndex,
  toEpochSeconds,
} from "./barLookup";

/** 12:00、13:00、14:00 三根 1H K 線。 */
const LOOKUP = createBarLookup(CLOSED_CANDLES.map(toCandleBar));

describe("toEpochSeconds", () => {
  test("turns an iso time into the utc seconds the chart uses", () => {
    expect(toEpochSeconds("2026-12-25T12:00:00Z")).toBe(Date.UTC(2026, 11, 25, 12) / 1000);
  });
});

describe("findBarAtOpen", () => {
  test("finds the bar that opened at the given time", () => {
    expect(findBarAtOpen(LOOKUP, "2026-12-25T13:00:00Z")).toBe(1);
  });

  test.each(["2026-12-25T11:00:00Z", "2026-12-25T13:30:00Z", "2026-12-25T15:00:00Z"])(
    "finds nothing for %s, which is not the open of a loaded bar",
    (time) => {
      expect(findBarAtOpen(LOOKUP, time)).toBeNull();
    },
  );
});

describe("findStartIndex", () => {
  test("starts at the bar that opened at the given time", () => {
    expect(findStartIndex(LOOKUP, "2026-12-25T13:00:00Z")).toBe(1);
  });

  test("starts at the first loaded bar when the time is before the loaded range", () => {
    expect(findStartIndex(LOOKUP, "2026-12-20T00:00:00Z")).toBe(0);
  });

  test("starts at the next loaded bar when no bar opened exactly then", () => {
    expect(findStartIndex(LOOKUP, "2026-12-25T12:30:00Z")).toBe(1);
  });

  test("has no start when the time is after the last loaded bar", () => {
    expect(findStartIndex(LOOKUP, "2026-12-25T15:00:00Z")).toBeNull();
  });
});

describe("findEndIndex", () => {
  test("ends at the bar that closed at the given time", () => {
    expect(findEndIndex(LOOKUP, "2026-12-25T14:00:00Z")).toBe(1);
  });

  test("runs to the last loaded bar when there is no end", () => {
    expect(findEndIndex(LOOKUP, null)).toBe(2);
  });

  test("runs to the last loaded bar when the end is after the loaded range", () => {
    expect(findEndIndex(LOOKUP, "2026-12-26T00:00:00Z")).toBe(2);
  });

  test("ends at the last bar that had closed by then when no bar closed exactly then", () => {
    expect(findEndIndex(LOOKUP, "2026-12-25T14:30:00Z")).toBe(1);
  });

  test("has no end inside the range when it ended before the first loaded bar closed", () => {
    expect(findEndIndex(LOOKUP, "2026-12-25T12:00:00Z")).toBeNull();
  });
});

describe("findLastOpenBefore", () => {
  test("finds the last bar that opened before the given time, which itself is excluded", () => {
    expect(findLastOpenBefore(LOOKUP, "2026-12-25T14:00:00Z")).toBe(1);
    expect(findLastOpenBefore(LOOKUP, "2026-12-25T13:30:00Z")).toBe(1);
  });

  test("is the last loaded bar when the time is after the loaded range", () => {
    expect(findLastOpenBefore(LOOKUP, "2026-12-26T00:00:00Z")).toBe(2);
  });

  test("finds nothing when no loaded bar opened before then", () => {
    expect(findLastOpenBefore(LOOKUP, "2026-12-25T12:00:00Z")).toBeNull();
    expect(findLastOpenBefore(createBarLookup([]), "2026-12-25T14:00:00Z")).toBeNull();
  });
});

describe("createBarLookup", () => {
  test("knows the last index, which is null for an empty series", () => {
    expect(LOOKUP.lastIndex).toBe(2);
    expect(createBarLookup([]).lastIndex).toBeNull();
    expect(findEndIndex(createBarLookup([]), null)).toBeNull();
  });
});
