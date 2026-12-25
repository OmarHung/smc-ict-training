import { describe, expect, test } from "vitest";

import { ApiError, isNotFoundError, toApiError } from "./apiError";

describe("toApiError", () => {
  test("returns an ApiError unchanged", () => {
    const original = new ApiError({ code: "NOT_FOUND", message: "找不到資料", status: 404 });

    expect(toApiError(original)).toBe(original);
  });

  test("wraps a plain Error and keeps its message and cause", () => {
    const original = new Error("boom");

    const error = toApiError(original);

    expect(error).toBeInstanceOf(ApiError);
    expect(error.code).toBe("UNKNOWN_ERROR");
    expect(error.message).toBe("boom");
    expect(error.status).toBe(0);
    expect(error.cause).toBe(original);
  });

  test.each([["a string"], [null], [undefined], [new Error("")]])(
    "uses a generic message for the non-descriptive value %j",
    (value) => {
      const error = toApiError(value);

      expect(error.code).toBe("UNKNOWN_ERROR");
      expect(error.message).toBe("發生未預期的錯誤。");
    },
  );
});

describe("isNotFoundError", () => {
  test("recognises the backend saying the thing asked for does not exist", () => {
    const error = new ApiError({ code: "NOT_FOUND", message: "尚未有完成的分析", status: 404 });

    expect(isNotFoundError(error)).toBe(true);
  });

  test.each([
    ["another code on a 404", new ApiError({ code: "INVALID_RESPONSE", message: "x", status: 404 })],
    ["an outage", new ApiError({ code: "BACKEND_UNREACHABLE", message: "x", status: 502 })],
    ["a NOT_FOUND code without the 404 status", new ApiError({ code: "NOT_FOUND", message: "x", status: 200 })],
  ])("does not mistake %s for a missing resource", (_label, error) => {
    expect(isNotFoundError(error)).toBe(false);
  });
});
