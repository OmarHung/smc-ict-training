// @vitest-environment happy-dom
import { afterEach, beforeEach, describe, expect, test, vi } from "vitest";

import { RELEASE_DELAY_MS, saveFile } from "./saveFile";

beforeEach(() => {
  vi.useFakeTimers();
});

afterEach(() => {
  vi.useRealTimers();
  vi.restoreAllMocks();
  document.body.replaceChildren();
});

describe("saveFile", () => {
  test("hands the content to the browser under the given name", () => {
    const blob = new Blob(["setup_id\nabc\n"], { type: "text/csv" });
    const createUrl = vi.spyOn(URL, "createObjectURL").mockReturnValue("blob:test/1");
    vi.spyOn(URL, "revokeObjectURL").mockImplementation(() => undefined);
    const clicked: { href: string; download: string; isInPage: boolean }[] = [];
    vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(function (
      this: HTMLAnchorElement,
    ) {
      clicked.push({ href: this.href, download: this.download, isInPage: this.isConnected });
    });

    saveFile(blob, "btc-eth-2026-v2.csv");

    expect(createUrl).toHaveBeenCalledWith(blob);
    // 有些瀏覽器只處理頁面裡的連結，所以點的時候連結要在頁面上
    expect(clicked).toEqual([
      { href: "blob:test/1", download: "btc-eth-2026-v2.csv", isInPage: true },
    ]);
  });

  test("leaves nothing behind in the page", () => {
    vi.spyOn(URL, "createObjectURL").mockReturnValue("blob:test/1");
    vi.spyOn(URL, "revokeObjectURL").mockImplementation(() => undefined);
    vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(() => undefined);

    saveFile(new Blob(["x"]), "x.csv");

    expect(document.querySelectorAll("a")).toHaveLength(0);
  });

  test("keeps the content available while the browser starts the download, then releases it", () => {
    vi.spyOn(URL, "createObjectURL").mockReturnValue("blob:test/1");
    const revokeUrl = vi.spyOn(URL, "revokeObjectURL").mockImplementation(() => undefined);
    vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(() => undefined);

    saveFile(new Blob(["x"]), "x.csv");

    // 點完立刻撤銷的話，有些瀏覽器還沒開始讀取內容，下載會失敗
    expect(revokeUrl).not.toHaveBeenCalled();
    vi.advanceTimersByTime(RELEASE_DELAY_MS - 1);
    expect(revokeUrl).not.toHaveBeenCalled();
    vi.advanceTimersByTime(1);
    expect(revokeUrl).toHaveBeenCalledExactlyOnceWith("blob:test/1");
  });

  test("releases the content at once when the browser refuses to start the download", () => {
    vi.spyOn(URL, "createObjectURL").mockReturnValue("blob:test/2");
    const revokeUrl = vi.spyOn(URL, "revokeObjectURL").mockImplementation(() => undefined);
    vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(() => {
      throw new Error("blocked");
    });

    expect(() => saveFile(new Blob(["x"]), "x.csv")).toThrow("blocked");

    expect(revokeUrl).toHaveBeenCalledExactlyOnceWith("blob:test/2");
    expect(document.querySelectorAll("a")).toHaveLength(0);
    expect(vi.getTimerCount()).toBe(0);
  });
});
