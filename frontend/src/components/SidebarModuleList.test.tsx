// @vitest-environment happy-dom
import { render, screen } from "@testing-library/react";
import { describe, expect, test } from "vitest";

import { BACKEND_UNREACHABLE, SYSTEM_INFO } from "@/test/fixtures";

import { SidebarModuleList } from "./SidebarModuleList";

describe("SidebarModuleList", () => {
  test("lists every module with its phase and status, ordered by phase", () => {
    render(
      <SidebarModuleList view={{ kind: "ready", data: SYSTEM_INFO.modules, refreshError: null }} />,
    );

    const rows = screen.getAllByRole("listitem").map((row) => row.textContent);
    expect(rows).toEqual([
      "Project FoundationPhase 1 · 可用",
      "Market Data EnginePhase 2 · 規劃中",
      "SMC / ICT Rule EnginePhase 3 · 開發中",
    ]);
  });

  test("renders modules without a registered page as plain text, not links", () => {
    render(
      <SidebarModuleList view={{ kind: "ready", data: SYSTEM_INFO.modules, refreshError: null }} />,
    );

    expect(screen.queryAllByRole("link")).toHaveLength(0);
  });

  test("shows no module names while loading", () => {
    render(<SidebarModuleList view={{ kind: "loading" }} />);

    expect(screen.queryByText(/Phase/)).toBeNull();
  });

  test("says the list could not be loaded and shows the error code", () => {
    render(
      <SidebarModuleList
        view={{ kind: "error", error: BACKEND_UNREACHABLE, lastSuccessAt: null }}
      />,
    );

    expect(screen.getByRole("status").textContent).toBe("無法載入模組清單 (BACKEND_UNREACHABLE)");
    expect(screen.queryByText(/Phase/)).toBeNull();
  });

  test("says so when the backend reports no modules", () => {
    render(<SidebarModuleList view={{ kind: "ready", data: [], refreshError: null }} />);

    expect(screen.getByText("後端沒有回報任何模組。")).toBeTruthy();
  });
});
