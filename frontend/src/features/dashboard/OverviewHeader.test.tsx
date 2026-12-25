// @vitest-environment happy-dom
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, test, vi } from "vitest";

import { LAST_SUCCESS_AT } from "@/test/fixtures";

import { OverviewHeader } from "./OverviewHeader";

describe("OverviewHeader", () => {
  test("shows the page title and the current conclusion", () => {
    render(
      <OverviewHeader
        freshness={null}
        onRefresh={vi.fn()}
        summary="4 個元件中有 1 個異常：worker。"
      />,
    );

    expect(screen.getByRole("heading", { level: 1, name: "總覽 Overview" })).toBeTruthy();
    expect(screen.getByText("4 個元件中有 1 個異常：worker。")).toBeTruthy();
  });

  test("shows the backend check time in UTC", () => {
    render(
      <OverviewHeader
        freshness={{ label: "檢查時間", at: "2026-12-25T15:30:00Z" }}
        onRefresh={vi.fn()}
        summary=""
      />,
    );

    const time = screen.getByText("15:30:00 UTC");
    expect(time.parentElement?.textContent).toBe("檢查時間 15:30:00 UTC");
    expect(time.getAttribute("title")).toBe("2026-12-25 15:30:00 UTC");
  });

  test("shows when the data was last good while offline", () => {
    render(
      <OverviewHeader
        freshness={{ label: "上次成功", at: LAST_SUCCESS_AT }}
        onRefresh={vi.fn()}
        summary=""
      />,
    );

    expect(screen.getByText("15:29:50 UTC").parentElement?.textContent).toBe(
      "上次成功 15:29:50 UTC",
    );
  });

  test("shows no time when nothing has been received yet", () => {
    render(<OverviewHeader freshness={null} onRefresh={vi.fn()} summary="" />);

    expect(screen.queryByText(/UTC/)).toBeNull();
  });

  test("calls onRefresh when the re-check button is pressed", async () => {
    const user = userEvent.setup();
    const onRefresh = vi.fn();
    render(<OverviewHeader freshness={null} onRefresh={onRefresh} summary="" />);

    await user.click(screen.getByRole("button", { name: "重新檢查" }));

    expect(onRefresh).toHaveBeenCalledOnce();
  });
});
