import { describe, expect, test } from "vitest";

import { keepWording } from "./wording";

describe("keepWording", () => {
  test("leaves the text exactly as it was written", () => {
    expect(keepWording("回測必須包含手續費")).toBe("回測必須包含手續費");
  });
});
