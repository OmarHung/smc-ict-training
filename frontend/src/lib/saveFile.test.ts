// @vitest-environment happy-dom
import { afterEach, describe, expect, test, vi } from "vitest";

import { saveFile } from "./saveFile";

afterEach(() => {
  vi.restoreAllMocks();
});

describe("saveFile", () => {
  test("hands the content to the browser under the given name and releases it afterwards", () => {
    const blob = new Blob(["setup_id\nabc\n"], { type: "text/csv" });
    const createUrl = vi.spyOn(URL, "createObjectURL").mockReturnValue("blob:test/1");
    const revokeUrl = vi.spyOn(URL, "revokeObjectURL").mockImplementation(() => undefined);
    const clicked: { href: string; download: string }[] = [];
    vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(function (
      this: HTMLAnchorElement,
    ) {
      clicked.push({ href: this.href, download: this.download });
    });

    saveFile(blob, "btc-eth-2026-v2.csv");

    expect(createUrl).toHaveBeenCalledWith(blob);
    expect(clicked).toEqual([{ href: "blob:test/1", download: "btc-eth-2026-v2.csv" }]);
    expect(revokeUrl).toHaveBeenCalledWith("blob:test/1");
  });

  test("releases the content even when the browser refuses to start the download", () => {
    vi.spyOn(URL, "createObjectURL").mockReturnValue("blob:test/2");
    const revokeUrl = vi.spyOn(URL, "revokeObjectURL").mockImplementation(() => undefined);
    vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(() => {
      throw new Error("blocked");
    });

    expect(() => saveFile(new Blob(["x"]), "x.csv")).toThrow("blocked");

    expect(revokeUrl).toHaveBeenCalledWith("blob:test/2");
  });
});
