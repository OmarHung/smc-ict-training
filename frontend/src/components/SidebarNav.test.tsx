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
      [COLLECTION, "/market"],
      [CHART, "/market/chart"],
      [ANALYSIS, "/analysis"],
      [DATASETS, "/datasets"],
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

  test.each([
    ["/", OVERVIEW],
    ["/market", COLLECTION],
    ["/market/chart", CHART],
    ["/analysis", ANALYSIS],
    ["/datasets", DATASETS],
  ])("marks only the page that is open for %s", (activePath, expected) => {
    render(<SidebarNavView activePath={activePath} />);

    expect(currentPages()).toEqual([expected]);
  });

  test.each([
    ["another page is open", "/backtests"],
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
