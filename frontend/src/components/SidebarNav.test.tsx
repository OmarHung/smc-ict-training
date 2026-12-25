// @vitest-environment happy-dom
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, test, vi } from "vitest";

import { SidebarNav, SidebarNavView } from "./SidebarNav";

vi.mock("next/link", () => import("@/test/LinkStub"));
vi.mock("next/navigation", () => ({ usePathname: () => "/" }));

const OVERVIEW = "總覽 Overview";

describe("SidebarNavView", () => {
  test("offers only the pages that exist", () => {
    render(<SidebarNavView activePath="/" />);

    const links = screen.getAllByRole("link");
    expect(links.map((link) => link.textContent)).toEqual([OVERVIEW]);
    expect(links[0].getAttribute("href")).toBe("/");
  });

  test("marks the current page", () => {
    render(<SidebarNavView activePath="/" />);

    expect(screen.getByRole("link", { name: OVERVIEW }).getAttribute("aria-current")).toBe("page");
  });

  test.each([
    ["another page is open", "/backtests"],
    ["the path is not known yet", null],
  ])("marks nothing as current when %s", (_label, activePath) => {
    render(<SidebarNavView activePath={activePath} />);

    expect(screen.getByRole("link", { name: OVERVIEW }).hasAttribute("aria-current")).toBe(false);
  });

  test("reports a navigation so the mobile menu can close", async () => {
    const user = userEvent.setup();
    const onNavigate = vi.fn();
    render(<SidebarNavView activePath="/" onNavigate={onNavigate} />);

    await user.click(screen.getByRole("link", { name: OVERVIEW }));

    expect(onNavigate).toHaveBeenCalledOnce();
  });
});

describe("SidebarNav", () => {
  test("marks the page for the current pathname", () => {
    render(<SidebarNav />);

    expect(screen.getByRole("link", { name: OVERVIEW }).getAttribute("aria-current")).toBe("page");
  });
});
