import { describe, expect, test } from "vitest";

import { isActivePath } from "./navigation";

describe("isActivePath", () => {
  test("matches the home page only on an exact path", () => {
    expect(isActivePath("/", "/")).toBe(true);
    expect(isActivePath("/backtests", "/")).toBe(false);
  });

  test("matches a section and the pages beneath it", () => {
    expect(isActivePath("/backtests", "/backtests")).toBe(true);
    expect(isActivePath("/backtests/42", "/backtests")).toBe(true);
  });

  test("does not match a different section with the same prefix", () => {
    expect(isActivePath("/backtests-archive", "/backtests")).toBe(false);
  });

  test("matches nothing while the pathname is unknown", () => {
    expect(isActivePath(null, "/")).toBe(false);
  });
});
