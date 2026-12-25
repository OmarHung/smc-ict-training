import { describe, expect, test } from "vitest";

import {
  buildSampleQuery,
  describePage,
  hasActiveFilters,
  hasNextPage,
  INITIAL_SAMPLE_FILTERS,
  SAMPLE_PAGE_SIZE,
} from "./sampleQuery";

describe("INITIAL_SAMPLE_FILTERS", () => {
  test("starts without any filter", () => {
    expect(INITIAL_SAMPLE_FILTERS).toEqual({ split: "", outcome: "", direction: "", definition: "" });
    expect(hasActiveFilters(INITIAL_SAMPLE_FILTERS)).toBe(false);
  });
});

describe("hasActiveFilters", () => {
  test("is true as soon as one filter is set", () => {
    expect(hasActiveFilters({ ...INITIAL_SAMPLE_FILTERS, outcome: "tp_first" })).toBe(true);
  });
});

describe("buildSampleQuery", () => {
  test("asks for one page and leaves out the filters that are not set", () => {
    expect(buildSampleQuery(INITIAL_SAMPLE_FILTERS, 0)).toEqual({
      limit: SAMPLE_PAGE_SIZE,
      offset: 0,
    });
  });

  test("passes on the filters that are set and the offset of the page", () => {
    const filters = {
      split: "train",
      outcome: "sl_first",
      direction: "short",
      definition: "sweep_mss_fvg_15m",
    } as const;

    expect(buildSampleQuery(filters, 50)).toEqual({
      limit: SAMPLE_PAGE_SIZE,
      offset: 50,
      split: "train",
      outcome: "sl_first",
      direction: "short",
      definition: "sweep_mss_fvg_15m",
    });
  });
});

describe("describePage", () => {
  test("says which rows are on the page and how many match in total", () => {
    expect(describePage({ total: 120, limit: 25, offset: 25 }, 25)).toBe("第 26–50 筆，共 120 筆");
  });

  test("counts the rows actually returned on the last page", () => {
    expect(describePage({ total: 52, limit: 25, offset: 50 }, 2)).toBe("第 51–52 筆，共 52 筆");
  });

  test("only gives the total when nothing matches", () => {
    expect(describePage({ total: 0, limit: 25, offset: 0 }, 0)).toBe("共 0 筆");
  });
});

describe("hasNextPage", () => {
  test("is true while rows remain beyond this page", () => {
    expect(hasNextPage({ total: 52, limit: 25, offset: 25 })).toBe(true);
  });

  test("is false on the last page", () => {
    expect(hasNextPage({ total: 50, limit: 25, offset: 25 })).toBe(false);
    expect(hasNextPage({ total: 2, limit: 25, offset: 0 })).toBe(false);
  });
});
