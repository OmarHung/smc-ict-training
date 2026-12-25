import { describe, expect, test } from "vitest";

import { ApiError } from "@/services/apiError";

import { toResourceView } from "./resourceView";

const DATA = { value: 1 };
const UPDATED_AT = 1_800_000_000_000;
const UNREACHABLE = new ApiError({
  code: "BACKEND_UNREACHABLE",
  message: "無法連線到後端",
  status: 502,
});

describe("toResourceView", () => {
  test.each(["discard", "keep"] as const)(
    "is loading before the first response arrives (%s)",
    (policy) => {
      const view = toResourceView({ data: undefined, error: null, dataUpdatedAt: 0 }, policy);

      expect(view).toEqual({ kind: "loading" });
    },
  );

  test.each(["discard", "keep"] as const)("is ready once data has arrived (%s)", (policy) => {
    const view = toResourceView({ data: DATA, error: null, dataUpdatedAt: UPDATED_AT }, policy);

    expect(view).toEqual({ kind: "ready", data: DATA, refreshError: null });
  });

  test("is an error with no last success time when the first request fails", () => {
    const view = toResourceView(
      { data: undefined, error: UNREACHABLE, dataUpdatedAt: 0 },
      "discard",
    );

    expect(view).toEqual({ kind: "error", error: UNREACHABLE, lastSuccessAt: null });
  });

  test("discards stale data and reports when it was last good", () => {
    const view = toResourceView(
      { data: DATA, error: UNREACHABLE, dataUpdatedAt: UPDATED_AT },
      "discard",
    );

    expect(view).toEqual({ kind: "error", error: UNREACHABLE, lastSuccessAt: UPDATED_AT });
  });

  test("keeps stale data and exposes the refresh error when asked to", () => {
    const view = toResourceView(
      { data: DATA, error: UNREACHABLE, dataUpdatedAt: UPDATED_AT },
      "keep",
    );

    expect(view).toEqual({ kind: "ready", data: DATA, refreshError: UNREACHABLE });
  });

  test("is an error under the keep policy when there is no data to keep", () => {
    const view = toResourceView({ data: undefined, error: UNREACHABLE, dataUpdatedAt: 0 }, "keep");

    expect(view.kind).toBe("error");
  });

  test("normalises a non-ApiError failure", () => {
    const view = toResourceView(
      { data: undefined, error: new Error("boom"), dataUpdatedAt: 0 },
      "discard",
    );

    expect(view).toMatchObject({ kind: "error", error: { code: "UNKNOWN_ERROR", message: "boom" } });
  });
});
