import { describe, expect, test } from "vitest";

import { decimalOrEmpty, momentOrEmpty, utcDayOrEmpty } from "./paperFormat";

describe("decimalOrEmpty", () => {
  test("keeps the decimals the value has", () => {
    expect(decimalOrEmpty(98450.5)).toBe("98,450.5");
  });

  test("shows a dash, not a zero, when there is no value", () => {
    expect(decimalOrEmpty(null)).toBe("—");
  });
});

describe("momentOrEmpty", () => {
  test("shows the time to the minute in UTC", () => {
    expect(momentOrEmpty("2026-12-26T05:04:30Z")).toBe("2026-12-26 05:04 UTC");
  });

  test("shows a dash for a time that is not there", () => {
    expect(momentOrEmpty(null)).toBe("—");
  });
});

describe("utcDayOrEmpty", () => {
  test("says the day is a UTC day", () => {
    expect(utcDayOrEmpty("2026-12-26")).toBe("2026-12-26 UTC");
  });

  test("shows a dash for a day that is not there", () => {
    expect(utcDayOrEmpty(null)).toBe("—");
  });
});
