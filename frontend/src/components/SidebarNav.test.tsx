// @vitest-environment happy-dom
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, test, vi } from "vitest";

import { SidebarNav, SidebarNavView } from "./SidebarNav";

vi.mock("next/link", () => import("@/test/LinkStub"));
vi.mock("next/navigation", () => ({ usePathname: () => "/market/chart" }));

const OVERVIEW = "總覽 Overview";
const COLLECTION = "資料收集 Collection";
const CHART = "K 線圖 Chart";
const ANALYSIS = "SMC / ICT 分析 Analysis";
const DATASETS = "資料集 Datasets";
const TRAINING = "訓練與模型 Models";
const BACKTESTS = "回測與績效 Backtests";
const PAPER_TRADING = "模擬交易帳戶 Paper Trading";

function currentPages(): (string | null)[] {
  return screen
    .getAllByRole("link")
    .filter((link) => link.getAttribute("aria-current") === "page")
    .map((link) => link.textContent);
}

describe("SidebarNavView", () => {
  test("offers only the pages that exist", () => {
    render(<SidebarNavView activePath="/" />);

    const links = screen.getAllByRole("link");
    expect(links.map((link) => [link.textContent, link.getAttribute("href")])).toEqual([
      [OVERVIEW, "/"],
      ["監控 Monitoring", "/monitoring"],
      [COLLECTION, "/market"],
      [CHART, "/market/chart"],
      [ANALYSIS, "/analysis"],
      [DATASETS, "/datasets"],
      [TRAINING, "/training"],
      ["策略研究 Research", "/research"],
      [BACKTESTS, "/backtests"],
      [PAPER_TRADING, "/paper-trading"],
      ["旁觀 Observations", "/agents/observations"],
      ["審查 Reviews", "/agents/reviews"],
      ["題庫評估 Evaluations", "/agents/evaluations"],
      ["知識庫 Knowledge", "/knowledge"],
      ["交易記憶 Memory", "/memory"],
    ]);
  });

  test("groups the market data pages under a section heading", () => {
    render(<SidebarNavView activePath="/" />);

    expect(screen.getByRole("heading", { name: "市場資料 Market Data" })).toBeTruthy();
  });

  test("puts the datasets page under the training data heading", () => {
    render(<SidebarNavView activePath="/" />);

    expect(screen.getByRole("heading", { name: "訓練資料 Training Data" })).toBeTruthy();
  });

  test("puts the training page under the model training heading", () => {
    render(<SidebarNavView activePath="/" />);

    expect(screen.getByRole("heading", { name: "模型訓練 Model Training" })).toBeTruthy();
  });

  test("puts the backtests page under the backtesting heading", () => {
    render(<SidebarNavView activePath="/" />);

    expect(screen.getByRole("heading", { name: "回測 Backtesting" })).toBeTruthy();
  });

  test("puts the paper trading page under the paper trading heading", () => {
    render(<SidebarNavView activePath="/" />);

    expect(screen.getByRole("heading", { name: "模擬交易 Paper Trading" })).toBeTruthy();
  });

  test.each([
    ["/", OVERVIEW],
    ["/market", COLLECTION],
    ["/market/chart", CHART],
    ["/analysis", ANALYSIS],
    ["/datasets", DATASETS],
    ["/training", TRAINING],
    ["/backtests", BACKTESTS],
    ["/backtests/4a29195b-10bb-4fb4-a106-939f2b25c50f", BACKTESTS],
    ["/paper-trading", PAPER_TRADING],
  ])("marks only the page that is open for %s", (activePath, expected) => {
    render(<SidebarNavView activePath={activePath} />);

    expect(currentPages()).toEqual([expected]);
  });

  test.each([
    ["another page is open", "/live-trading"],
    ["the path is not known yet", null],
  ])("marks nothing as current when %s", (_label, activePath) => {
    render(<SidebarNavView activePath={activePath} />);

    expect(currentPages()).toEqual([]);
  });

  test("reports a navigation so the mobile menu can close", async () => {
    const user = userEvent.setup();
    const onNavigate = vi.fn();
    render(<SidebarNavView activePath="/" onNavigate={onNavigate} />);

    await user.click(screen.getByRole("link", { name: CHART }));

    expect(onNavigate).toHaveBeenCalledOnce();
  });
});

describe("SidebarNav", () => {
  test("marks the page for the current pathname", () => {
    render(<SidebarNav />);

    expect(currentPages()).toEqual([CHART]);
  });
});
