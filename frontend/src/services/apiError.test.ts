import { describe, expect, test } from "vitest";

import { ApiError, toApiError } from "./apiError";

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
