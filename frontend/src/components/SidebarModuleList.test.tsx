// @vitest-environment happy-dom
import { render, screen } from "@testing-library/react";
import { describe, expect, test, vi } from "vitest";

import { BACKEND_UNREACHABLE, SYSTEM_INFO } from "@/test/fixtures";
import type { ModuleInfo } from "@/types/system";

import { SidebarModuleList } from "./SidebarModuleList";

vi.mock("next/link", () => import("@/test/LinkStub"));

const MARKET_DATA: ModuleInfo = {
  key: "market_data",
  name: "Market Data Engine",
  phase: 2,
  status: "available",
};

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

  test("links the market data module to its page once the backend reports it available", () => {
    render(<SidebarModuleList view={{ kind: "ready", data: [MARKET_DATA], refreshError: null }} />);

    const link = screen.getByRole("link", { name: /Market Data Engine/ });
    expect(link.getAttribute("href")).toBe("/market");
  });

  test("links the rule engine module to the analysis page once the backend reports it available", () => {
    const rules: ModuleInfo = {
      key: "smc_ict_rules",
      name: "SMC / ICT Rule Engine",
      phase: 3,
      status: "available",
    };

    render(<SidebarModuleList view={{ kind: "ready", data: [rules], refreshError: null }} />);

    const link = screen.getByRole("link", { name: /SMC \/ ICT Rule Engine/ });
    expect(link.getAttribute("href")).toBe("/analysis");
  });

  test("links the setup and dataset module to the datasets page once the backend reports it available", () => {
    const datasets: ModuleInfo = {
      key: "setup_dataset",
      name: "Setup & Dataset Engine",
      phase: 4,
      status: "available",
    };

    render(<SidebarModuleList view={{ kind: "ready", data: [datasets], refreshError: null }} />);

    const link = screen.getByRole("link", { name: /Setup & Dataset Engine/ });
    expect(link.getAttribute("href")).toBe("/datasets");
  });

  test("links the model training module to the training page once the backend reports it available", () => {
    const training: ModuleInfo = {
      key: "ml_training",
      name: "ML Training Engine",
      phase: 5,
      status: "available",
    };

    render(<SidebarModuleList view={{ kind: "ready", data: [training], refreshError: null }} />);

    const link = screen.getByRole("link", { name: /ML Training Engine/ });
    expect(link.getAttribute("href")).toBe("/training");
  });

  test("links the backtesting module to the backtests page once the backend reports it available", () => {
    const backtesting: ModuleInfo = {
      key: "backtesting",
      name: "Backtesting",
      phase: 6,
      status: "available",
    };

    render(<SidebarModuleList view={{ kind: "ready", data: [backtesting], refreshError: null }} />);

    const link = screen.getByRole("link", { name: /Backtesting/ });
    expect(link.getAttribute("href")).toBe("/backtests");
  });

  test("links the paper trading module to the paper trading page once the backend reports it available", () => {
    const paperTrading: ModuleInfo = {
      key: "paper_trading",
      name: "Paper Trading",
      phase: 7,
      status: "available",
    };

    render(<SidebarModuleList view={{ kind: "ready", data: [paperTrading], refreshError: null }} />);

    const link = screen.getByRole("link", { name: /Paper Trading/ });
    expect(link.getAttribute("href")).toBe("/paper-trading");
  });

  test("does not link a module that has a page but is not available yet", () => {
    const planned: ModuleInfo = { ...MARKET_DATA, status: "planned" };

    render(<SidebarModuleList view={{ kind: "ready", data: [planned], refreshError: null }} />);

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
