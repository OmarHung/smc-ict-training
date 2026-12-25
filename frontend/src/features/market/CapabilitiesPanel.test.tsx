// @vitest-environment happy-dom
import { render, screen, within } from "@testing-library/react";
import { describe, expect, test, vi } from "vitest";

import type { ResourceView } from "@/lib/resourceView";
import { BACKEND_UNREACHABLE } from "@/test/fixtures";
import { CAPABILITIES } from "@/test/marketFixtures";
import type { Capability } from "@/types/market";

import { CapabilitiesPanel, countSupported } from "./CapabilitiesPanel";

function renderPanel(view: ResourceView<readonly Capability[]>) {
  return render(<CapabilitiesPanel onRetry={vi.fn()} view={view} />);
}

function ready(data: readonly Capability[]): ResourceView<readonly Capability[]> {
  return { kind: "ready", data, refreshError: null };
}

describe("countSupported", () => {
  test("counts the supported data types", () => {
    expect(countSupported(CAPABILITIES)).toBe(2);
    expect(countSupported([])).toBe(0);
  });
});

describe("CapabilitiesPanel", () => {
  test("shows a supported data type with its limitation", () => {
    renderPanel(ready(CAPABILITIES));

    const [candles] = screen.getAllByRole("listitem");
    expect(within(candles).getByText("K 線")).toBeTruthy();
    expect(within(candles).getByText("candles")).toBeTruthy();
    expect(within(candles).getByText("支援")).toBeTruthy();
    expect(within(candles).getByText("單次最多 300 根")).toBeTruthy();
  });

  test("shows an unsupported data type together with the reason", () => {
    renderPanel(ready(CAPABILITIES));

    const liquidations = screen.getAllByRole("listitem")[2];
    expect(within(liquidations).getByText("強制平倉")).toBeTruthy();
    expect(within(liquidations).getByText("不支援")).toBeTruthy();
    expect(within(liquidations).getByText("原因：adapter 尚未實作")).toBeTruthy();
  });

  test("adds no empty note when the backend gives none", () => {
    renderPanel(ready(CAPABILITIES));

    const ticker = screen.getAllByRole("listitem")[1];
    expect(ticker.querySelector("p")).toBeNull();
  });

  test("shows the code itself for a data type added later", () => {
    renderPanel(ready([{ capability: "basis", supported: true, note: "" }]));

    expect(screen.getAllByText("basis")).toHaveLength(2);
  });

  test("counts the supported types beside the title", () => {
    renderPanel(ready(CAPABILITIES));

    expect(screen.getByText(/支援$/, { selector: "p" }).textContent).toBe("2 / 3 支援");
  });

  test("says so when the backend reports no data types", () => {
    renderPanel(ready([]));

    expect(screen.getByText("後端沒有回報任何資料類型。")).toBeTruthy();
  });

  test("lists nothing while loading or when the backend is unreachable", () => {
    const { unmount } = renderPanel({ kind: "loading" });
    expect(screen.queryByText("支援")).toBeNull();
    unmount();

    renderPanel({ kind: "error", error: BACKEND_UNREACHABLE, lastSuccessAt: null });

    expect(screen.getByText("無法取得資料來源能力")).toBeTruthy();
    expect(screen.queryByText("支援")).toBeNull();
  });
});
