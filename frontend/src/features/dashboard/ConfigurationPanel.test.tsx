// @vitest-environment happy-dom
import { render, screen, within } from "@testing-library/react";
import { describe, expect, test, vi } from "vitest";

import type { ResourceView } from "@/lib/resourceView";
import { BACKEND_UNREACHABLE, SYSTEM_INFO } from "@/test/fixtures";
import type { SystemInfo } from "@/types/system";

import { ConfigurationPanel } from "./ConfigurationPanel";

const LABELS = ["預設交易所", "預設標的", "預設時間框架"] as const;

function renderPanel(view: ResourceView<SystemInfo>) {
  render(<ConfigurationPanel onRetry={vi.fn()} view={view} />);
}

function ready(overrides: Partial<SystemInfo> = {}): ResourceView<SystemInfo> {
  return { kind: "ready", data: { ...SYSTEM_INFO, ...overrides }, refreshError: null };
}

/** 某個設定項目的值（dt 旁邊的 dd）。 */
function valueOf(label: string): HTMLElement {
  const value = screen.getByText(label).nextElementSibling;
  if (!(value instanceof HTMLElement)) {
    throw new Error(`value for "${label}" not found`);
  }
  return value;
}

function codesOf(label: string): (string | null)[] {
  return within(valueOf(label))
    .getAllByRole("listitem")
    .map((item) => item.textContent);
}

describe("ConfigurationPanel", () => {
  test("shows the default exchange, symbols and timeframes from the backend", () => {
    renderPanel(ready());

    expect(valueOf("預設交易所").textContent).toBe("okx");
    expect(codesOf("預設標的")).toEqual(["BTC-USDT-SWAP", "ETH-USDT-SWAP"]);
    expect(codesOf("預設時間框架")).toEqual(["1m", "5m", "15m", "1H", "4H", "1D"]);
  });

  test("shows a dash when the backend reports an empty list", () => {
    renderPanel(ready({ default_symbols: [], default_timeframes: [] }));

    expect(valueOf("預設標的").textContent).toBe("—");
    expect(valueOf("預設時間框架").textContent).toBe("—");
  });

  test("keeps the labels but shows no values while loading", () => {
    renderPanel({ kind: "loading" });

    const panel = screen.getByRole("region", { name: "設定 Configuration" });
    expect(panel.getAttribute("aria-busy")).toBe("true");
    for (const label of LABELS) {
      expect(valueOf(label).textContent).toBe("");
    }
  });

  test("shows the error instead of any setting when the backend is unreachable", () => {
    renderPanel({ kind: "error", error: BACKEND_UNREACHABLE, lastSuccessAt: null });

    expect(screen.getByText("無法取得系統設定")).toBeTruthy();
    expect(screen.getByText("BACKEND_UNREACHABLE · HTTP 502")).toBeTruthy();
    for (const label of LABELS) {
      expect(screen.queryByText(label)).toBeNull();
    }
  });

  test("keeps the earlier settings and flags them as stale when a refresh fails", () => {
    renderPanel({ kind: "ready", data: SYSTEM_INFO, refreshError: BACKEND_UNREACHABLE });

    expect(valueOf("預設交易所").textContent).toBe("okx");
    expect(screen.getByRole("status").textContent).toBe(
      "無法更新，顯示的是先前取得的資料 (BACKEND_UNREACHABLE)",
    );
  });

  test("shows no stale notice when the data is current", () => {
    renderPanel(ready());

    expect(screen.queryByRole("status")).toBeNull();
  });
});
