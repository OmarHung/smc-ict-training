import { describe, expect, test } from "vitest";

import {
  formatDuration,
  formatMoney,
  formatOptionalCount,
  formatOptionalR,
  formatPercent,
  formatRate,
  formatRateRange,
  formatRatio,
  formatRInterval,
  formatRRange,
  formatScore,
  formatSignedMoney,
  formatSignedPercent,
} from "./backtestFormat";

const FORMATTERS = [
  ["formatMoney", formatMoney],
  ["formatSignedMoney", formatSignedMoney],
  ["formatPercent", formatPercent],
  ["formatSignedPercent", formatSignedPercent],
  ["formatRate", formatRate],
  ["formatRatio", formatRatio],
  ["formatOptionalR", formatOptionalR],
  ["formatOptionalCount", formatOptionalCount],
  ["formatScore", formatScore],
  ["formatDuration", formatDuration],
] as const;

describe("missing values", () => {
  test.each(FORMATTERS)("%s shows a dash for a value the report does not have", (_name, format) => {
    expect(format(null)).toBe("—");
    expect(format(undefined)).toBe("—");
  });

  test.each(FORMATTERS)("%s shows a dash for a value that is not a finite number", (_name, format) => {
    expect(format(Number.NaN)).toBe("—");
    expect(format(Number.POSITIVE_INFINITY)).toBe("—");
  });

  test.each(FORMATTERS)("%s shows a real zero as zero, not as a dash", (_name, format) => {
    expect(format(0)).not.toBe("—");
  });
});

describe("formatMoney", () => {
  test("keeps two decimals and groups thousands", () => {
    expect(formatMoney(10000)).toBe("10,000.00");
    expect(formatMoney(8408.531479634881)).toBe("8,408.53");
  });
});

describe("formatSignedMoney", () => {
  test("marks a profit with a plus sign and a loss with a minus sign", () => {
    expect(formatSignedMoney(23017.104395731472)).toBe("+23,017.10");
    expect(formatSignedMoney(-1591.47)).toBe("-1,591.47");
  });

  test("gives zero no sign", () => {
    expect(formatSignedMoney(0)).toBe("0.00");
  });

  test("gives an amount that rounds to zero no sign either", () => {
    expect(formatSignedMoney(0.004)).toBe("0.00");
    expect(formatSignedMoney(-0.004)).toBe("0.00");
  });
});

describe("formatPercent", () => {
  test("shows a value that is already a percentage with two decimals", () => {
    expect(formatPercent(20.828818388830133)).toBe("20.83%");
  });
});

describe("formatSignedPercent", () => {
  test("marks the direction of a return", () => {
    expect(formatSignedPercent(230.17104395731508)).toBe("+230.17%");
    expect(formatSignedPercent(-15.91)).toBe("-15.91%");
    expect(formatSignedPercent(0)).toBe("0.00%");
  });

  test("gives a return that rounds to zero no sign", () => {
    expect(formatSignedPercent(0.004)).toBe("0.00%");
    expect(formatSignedPercent(-0.004)).toBe("0.00%");
    expect(formatSignedPercent(0.005)).toBe("+0.01%");
  });
});

describe("formatRate", () => {
  test("turns a share between zero and one into a percentage with one decimal", () => {
    expect(formatRate(0.3538461538461538)).toBe("35.4%");
    expect(formatRate(0)).toBe("0.0%");
  });
});

describe("formatRatio", () => {
  test("keeps two decimals", () => {
    expect(formatRatio(2.527397200125521)).toBe("2.53");
    expect(formatRatio(-1.2218)).toBe("-1.22");
  });
});

describe("formatOptionalR", () => {
  test("shows the value in units of risk with its sign", () => {
    expect(formatOptionalR(0.9480264348146208)).toBe("+0.95 R");
    expect(formatOptionalR(-0.2009)).toBe("-0.20 R");
  });
});

describe("formatOptionalCount", () => {
  test("groups thousands", () => {
    expect(formatOptionalCount(5002)).toBe("5,002");
  });
});

describe("formatScore", () => {
  test("keeps four decimals so close scores can be told apart", () => {
    expect(formatScore(0.526765559300033)).toBe("0.5268");
  });
});

describe("formatRateRange", () => {
  test("shows both ends of the interval", () => {
    expect(formatRateRange({ low: 0.6351732069518317, high: 0.7662366325633647 })).toBe(
      "63.5% ～ 76.6%",
    );
  });

  test.each([
    ["there is no interval", null],
    ["the lower end is missing", { low: null, high: 0.5 }],
    ["the upper end is missing", { low: 0.1, high: null }],
  ])("shows a dash when %s", (_label, range) => {
    expect(formatRateRange(range)).toBe("—");
  });
});

describe("formatRRange", () => {
  test("shows both ends in units of risk", () => {
    expect(formatRRange({ low: 0.5863112526841315, high: 1.2888999158629226 })).toBe(
      "+0.59 R ～ +1.29 R",
    );
  });

  test("shows a dash when there is no interval", () => {
    expect(formatRRange(null)).toBe("—");
  });
});

describe("formatRInterval", () => {
  test("shows the mean followed by the interval around it", () => {
    const lift = { mean: 0.0827, low: -0.499, high: 0.675 };

    expect(formatRInterval(lift)).toBe("+0.08 R（-0.50 R ～ +0.68 R）");
  });

  test.each([
    ["there is no interval", null],
    ["the mean is missing", { mean: null, low: -0.5, high: 0.7 }],
    ["an end is missing", { mean: 0.1, low: null, high: 0.7 }],
  ])("shows a dash when %s", (_label, interval) => {
    expect(formatRInterval(interval)).toBe("—");
  });
});

describe("formatDuration", () => {
  test.each([
    [45, "45 秒"],
    [2700, "45 分"],
    [6300, "1 小時 45 分"],
    [26021.590909090908, "7 小時 14 分"],
    [183600, "2 天 3 小時"],
  ])("describes %d seconds as %s", (seconds, expected) => {
    expect(formatDuration(seconds)).toBe(expected);
  });

  test("shows a dash for a negative duration instead of inventing one", () => {
    expect(formatDuration(-60)).toBe("—");
  });
});
