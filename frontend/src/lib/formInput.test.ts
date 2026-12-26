import { describe, expect, test } from "vitest";

import {
  compactErrors,
  hasErrors,
  parseCountInput,
  parseDecimalInput,
  parseUtcInput,
  validateJobName,
} from "./formInput";

describe("parseUtcInput", () => {
  test("reads a datetime-local value as utc", () => {
    expect(parseUtcInput("2026-11-01T00:00")).toBe("2026-11-01T00:00:00Z");
  });

  test("keeps the seconds some browsers include", () => {
    expect(parseUtcInput("2026-11-01T08:30:15")).toBe("2026-11-01T08:30:15Z");
  });

  test.each(["", "2026-11-01", "2026-13-01T00:00", "yesterday", "2026-11-01T00:00Z"])(
    "returns null for %j",
    (value) => {
      expect(parseUtcInput(value)).toBeNull();
    },
  );
});

describe("parseDecimalInput", () => {
  test.each([
    ["0", 0],
    ["10000", 10000],
    ["0.05", 0.05],
    ["-1.5", -1.5],
    [" 2.5 ", 2.5],
    [".5", 0.5],
  ])("reads the plain decimal %j", (text, expected) => {
    expect(parseDecimalInput(text)).toBe(expected);
  });

  test.each(["", "  ", "abc", "1,5", "0x2710", "1e1", "0b11", "Infinity", "NaN", "1.", "+1", "--1", "1 000"])(
    "returns null for %j, which is not a plain decimal",
    (text) => {
      expect(parseDecimalInput(text)).toBeNull();
    },
  );
});

describe("compactErrors", () => {
  test("drops the fields that have no message", () => {
    expect(compactErrors({ start: undefined, end: "結束時間必須晚於開始時間。" })).toEqual({
      end: "結束時間必須晚於開始時間。",
    });
  });
});

describe("hasErrors", () => {
  test("is false for an empty result and true once a field has a message", () => {
    expect(hasErrors({})).toBe(false);
    expect(hasErrors({ symbols: "請至少選擇一個標的。" })).toBe(true);
  });
});

describe("parseCountInput", () => {
  test("accepts thousands separators and both ends of the range", () => {
    expect(parseCountInput("3,000,000", 1, 3_000_000)).toEqual({ value: 3_000_000 });
    expect(parseCountInput("1", 1, 5)).toEqual({ value: 1 });
  });

  test.each(["", "0", "6", "1.5", "abc"])("explains the range for %j", (text) => {
    expect(parseCountInput(text, 1, 5)).toEqual({ value: null, error: "請填 1 到 5 的整數。" });
  });
});

describe("validateJobName", () => {
  test("follows the rule of the backend", () => {
    expect(validateJobName(" review-1.a_b ")).toBeUndefined();
    for (const name of ["", "-x", "有中文", "a".repeat(65)]) {
      expect(validateJobName(name)).toBeDefined();
    }
  });
});
