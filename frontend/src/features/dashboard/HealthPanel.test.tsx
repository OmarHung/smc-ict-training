// @vitest-environment happy-dom
import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, test, vi } from "vitest";

import { BACKEND_UNREACHABLE, HEALTH_REPORT, LAST_SUCCESS_AT } from "@/test/fixtures";
import type { HealthReport } from "@/types/system";

import { HealthPanel } from "./HealthPanel";

function renderReady(data: HealthReport = HEALTH_REPORT) {
  render(<HealthPanel onRetry={vi.fn()} view={{ kind: "ready", data, refreshError: null }} />);
}

function panel(): HTMLElement {
  return screen.getByRole("region", { name: "系統狀態 System Health" });
}

/** 元件表格的資料列（不含表頭）。 */
function componentRows(): HTMLElement[] {
  return screen.getAllByRole("row").slice(1);
}

/** 一列的三個資料欄：狀態、說明、延遲。 */
function cellTexts(row: HTMLElement): (string | null)[] {
  return within(row)
    .getAllByRole("cell")
    .map((cell) => cell.textContent);
}

describe("HealthPanel", () => {
  test("lists every component the backend reports, in the order it reports them", () => {
    renderReady();

    const names = componentRows().map(
      (row) => within(row).getByRole("rowheader").firstElementChild?.textContent,
    );
    expect(names).toEqual(["database", "migrations", "redis", "worker"]);
  });

  test("shows each component's status, detail and latency", () => {
    renderReady();

    const [database, , , worker] = componentRows();
    expect(cellTexts(database)).toEqual(["正常", "PostgreSQL 16.4", "1.2 ms"]);
    expect(cellTexts(worker)).toEqual(["異常", "沒有 Celery worker 回應", "—"]);
  });

  test("shows a dash, not zero, when a component has no latency", () => {
    renderReady();

    const [, migrations] = componentRows();
    expect(cellTexts(migrations)[2]).toBe("—");
  });

  test("renders components it has never seen before", () => {
    const components = {
      ...HEALTH_REPORT.components,
      exchange_gateway: { status: "ok", detail: "connected", latency_ms: 1234.56 },
    } as const;

    renderReady({ ...HEALTH_REPORT, components });

    const added = componentRows()[4];
    expect(within(added).getByRole("rowheader").firstElementChild?.textContent).toBe(
      "exchange_gateway",
    );
    expect(cellTexts(added)).toEqual(["正常", "connected", "1,234.6 ms"]);
  });

  test.each([
    ["ok", "正常"],
    ["degraded", "部分異常"],
    ["down", "異常"],
  ] as const)("shows the overall %s status in the heading", (status, label) => {
    renderReady({ ...HEALTH_REPORT, status, components: {} });

    expect(within(panel()).getByText(label)).toBeTruthy();
  });

  test("says so when the backend reports no components", () => {
    renderReady({ ...HEALTH_REPORT, components: {} });

    expect(screen.getByText("後端沒有回報任何元件。")).toBeTruthy();
    expect(screen.queryByRole("table")).toBeNull();
  });

  test("shows no component values while loading", () => {
    render(<HealthPanel onRetry={vi.fn()} view={{ kind: "loading" }} />);

    expect(panel().getAttribute("aria-busy")).toBe("true");
    expect(within(panel()).getByText("檢查中")).toBeTruthy();
    expect(componentRows()).toHaveLength(0);
    expect(screen.queryByText(/ms/)).toBeNull();
  });

  test("shows the offline error instead of a table when the backend is unreachable", () => {
    render(
      <HealthPanel
        onRetry={vi.fn()}
        view={{ kind: "error", error: BACKEND_UNREACHABLE, lastSuccessAt: LAST_SUCCESS_AT }}
      />,
    );

    expect(within(panel()).getByText("離線")).toBeTruthy();
    expect(screen.getByText("無法取得系統狀態")).toBeTruthy();
    expect(screen.getByText("BACKEND_UNREACHABLE · HTTP 502")).toBeTruthy();
    expect(screen.getByText("2026-12-25 15:29:50 UTC")).toBeTruthy();
    expect(screen.queryByRole("table")).toBeNull();
    expect(panel().getAttribute("aria-busy")).toBe("false");
  });

  test("retries when the retry button is pressed", async () => {
    const user = userEvent.setup();
    const onRetry = vi.fn();
    render(
      <HealthPanel
        onRetry={onRetry}
        view={{ kind: "error", error: BACKEND_UNREACHABLE, lastSuccessAt: null }}
      />,
    );

    await user.click(screen.getByRole("button", { name: "重試" }));

    expect(onRetry).toHaveBeenCalledOnce();
  });
});
