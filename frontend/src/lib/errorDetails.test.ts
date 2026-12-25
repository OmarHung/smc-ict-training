import { describe, expect, test } from "vitest";

import { describeErrorDetails } from "./errorDetails";

describe("describeErrorDetails", () => {
  test("names the field without the part of the request it came from", () => {
    const details = [
      { loc: ["body", "symbols"], msg: "List should have at least 1 item", type: "too_short" },
    ];

    expect(describeErrorDetails(details)).toEqual(["symbols：List should have at least 1 item"]);
  });

  test("keeps the index of a list item in the field path", () => {
    const details = [{ loc: ["body", "timeframes", 2], msg: "不支援的時間框架", type: "value" }];

    expect(describeErrorDetails(details)).toEqual(["timeframes.2：不支援的時間框架"]);
  });

  test.each([
    ["start 不可以晚於現在"],
    ["增量同步（incremental）的起點由系統決定，不接受 start"],
  ])("shows only the reason for the request-level rule %j", (reason) => {
    const details = [{ loc: ["body"], msg: `Value error, ${reason}`, type: "value_error" }];

    expect(describeErrorDetails(details)).toEqual([reason]);
  });

  test("names a query parameter", () => {
    const details = [{ loc: ["query", "limit"], msg: "Input should be less than 5001" }];

    expect(describeErrorDetails(details)).toEqual(["limit：Input should be less than 5001"]);
  });

  test.each([
    ["nothing", undefined],
    ["null", null],
    ["a plain string", "boom"],
    ["an object", { cause: "ECONNREFUSED" }],
    ["a list in another shape", [{ field: "symbols" }]],
  ])("returns no lines when the details are %s", (_label, details) => {
    expect(describeErrorDetails(details)).toEqual([]);
  });
});
