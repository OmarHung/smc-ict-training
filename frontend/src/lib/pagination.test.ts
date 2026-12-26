import { describe, expect, test } from "vitest";

import { describePage, hasNextPage } from "./pagination";

describe("describePage", () => {
  test("says which rows the page holds and how many match in total", () => {
    expect(describePage({ total: 120, limit: 25, offset: 25 }, 25)).toBe("第 26–50 筆，共 120 筆");
  });

  test("counts the rows actually on a short last page", () => {
    expect(describePage({ total: 52, limit: 25, offset: 50 }, 2)).toBe("第 51–52 筆，共 52 筆");
  });

  test("only gives the total when the page is empty", () => {
    expect(describePage({ total: 0, limit: 25, offset: 0 }, 0)).toBe("共 0 筆");
  });
});

describe("hasNextPage", () => {
  test("is true while rows remain after this page", () => {
    expect(hasNextPage({ total: 52, limit: 25, offset: 25 })).toBe(true);
  });

  test("is false on the last page", () => {
    expect(hasNextPage({ total: 50, limit: 25, offset: 25 })).toBe(false);
    expect(hasNextPage({ total: 2, limit: 25, offset: 0 })).toBe(false);
  });
});
