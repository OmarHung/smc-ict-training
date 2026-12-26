import { describe, expect, test } from "vitest";

import {
  formatFileSize,
  formatInterval,
  formatMetric,
  formatOptionalCount,
  formatOptionalR,
  formatProbability,
  formatSignedMetric,
} from "./trainingFormat";

describe("formatMetric", () => {
  test("shows four decimals so close losses can be told apart", () => {
    expect(formatMetric(0.7200745263999256)).toBe("0.7201");
  });

  test("shows a dash instead of a number when the report has no value", () => {
    expect(formatMetric(null)).toBe("—");
  });
});

describe("formatSignedMetric", () => {
  test.each([
    [0.03280183374507237, "+0.0328"],
    [-0.0065846032819715725, "-0.0066"],
    [0, "0.0000"],
  ])("marks the direction of %s", (value, expected) => {
    expect(formatSignedMetric(value)).toBe(expected);
  });

  test("shows a dash when there is no value", () => {
    expect(formatSignedMetric(null)).toBe("—");
  });
});

describe("formatProbability", () => {
  test("shows a probability as a percentage with one decimal", () => {
    expect(formatProbability(0.38386932833015047)).toBe("38.4%");
  });

  test("shows a dash when the model does not output that probability", () => {
    expect(formatProbability(null)).toBe("—");
  });
});

describe("formatInterval", () => {
  test("shows the mean followed by the interval, each with its sign", () => {
    const interval = { mean: 0.03280183374507237, low: -0.0065846032819715725, high: 0.08312109383271117 };

    expect(formatInterval(interval)).toBe("+0.0328（-0.0066 ～ +0.0831）");
  });

  test.each([
    ["the interval is missing", null],
    ["the mean is missing", { mean: null, low: -0.1, high: 0.1 }],
    ["a bound is missing", { mean: 0.1, low: null, high: 0.2 }],
  ])("shows a dash when %s", (_label, interval) => {
    expect(formatInterval(interval)).toBe("—");
  });
});

describe("formatOptionalCount", () => {
  test("shows a count with thousands separators, or a dash when it is missing", () => {
    expect(formatOptionalCount(1234)).toBe("1,234");
    expect(formatOptionalCount(null)).toBe("—");
  });
});

describe("formatOptionalR", () => {
  test("shows a result in R with its sign, or a dash when the setup never traded", () => {
    expect(formatOptionalR(-1.9387764779591676)).toBe("-1.94 R");
    expect(formatOptionalR(null)).toBe("—");
  });
});

describe("formatFileSize", () => {
  test.each([
    [512, "512 B"],
    [269_735, "263.4 KB"],
    [5_242_880, "5.0 MB"],
  ])("shows %s bytes in the largest unit that fits", (bytes, expected) => {
    expect(formatFileSize(bytes)).toBe(expected);
  });
});
