import { describe, expect, test } from "vitest";

import { FAIL_REPORT, PASS_REPORT, QUALITY_REPORTS, WARN_REPORT } from "@/test/marketFixtures";

import {
  countByQualityStatus,
  hasQualityDetail,
  resolveIssueSeverity,
  toggleExpanded,
} from "./qualityReports";

describe("hasQualityDetail", () => {
  test("is false for a clean report with nothing recorded", () => {
    expect(hasQualityDetail(PASS_REPORT)).toBe(false);
  });

  test.each([
    ["a warning", WARN_REPORT],
    ["a failure", FAIL_REPORT],
    ["a failure whose details were not recorded", { ...FAIL_REPORT, issues: [] }],
    ["a passing report that still lists a gap", { ...PASS_REPORT, gaps: WARN_REPORT.gaps }],
  ])("is true for %s", (_label, report) => {
    expect(hasQualityDetail(report)).toBe(true);
  });
});

describe("countByQualityStatus", () => {
  test("counts the reports in each status", () => {
    expect(countByQualityStatus(QUALITY_REPORTS)).toEqual({ pass: 1, warn: 1, fail: 1 });
  });

  test("reports zero for every status when there are no reports", () => {
    expect(countByQualityStatus([])).toEqual({ pass: 0, warn: 0, fail: 0 });
  });
});

describe("resolveIssueSeverity", () => {
  test("treats a candle that should have closed by now as a warning", () => {
    expect(resolveIssueSeverity("stale_unclosed")).toBe("warning");
  });

  test.each(["out_of_range", "unparsable_row", "high_below_body", "a_code_added_later"])(
    "treats %s as rejected data",
    (code) => {
      expect(resolveIssueSeverity(code)).toBe("rejected");
    },
  );
});

describe("toggleExpanded", () => {
  test("expands a collapsed report", () => {
    expect(toggleExpanded(new Set([1]), 2)).toEqual(new Set([1, 2]));
  });

  test("collapses an expanded report", () => {
    expect(toggleExpanded(new Set([1, 2]), 2)).toEqual(new Set([1]));
  });

  test("returns a new set and leaves the current one untouched", () => {
    const current = new Set([1]);

    const next = toggleExpanded(current, 2);

    expect(next).not.toBe(current);
    expect(current).toEqual(new Set([1]));
  });
});
