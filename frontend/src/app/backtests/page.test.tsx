// @vitest-environment happy-dom
import { render, screen } from "@testing-library/react";
import { describe, expect, test, vi } from "vitest";

import BacktestsPage, { metadata } from "./page";

// 這一頁只負責把回測頁的內容放上來；內容本身在 BacktestsDashboard 的測試裡驗證。
vi.mock("@/features/backtesting/BacktestsDashboard", () => ({
  BacktestsDashboard: () => <h1>回測 Backtests</h1>,
}));

describe("BacktestsPage", () => {
  test("names the page in the browser tab", () => {
    expect(metadata.title).toBe("回測 Backtests");
  });

  test("shows the backtests dashboard", () => {
    render(<BacktestsPage />);

    expect(screen.getByRole("heading", { level: 1, name: "回測 Backtests" })).toBeTruthy();
  });
});
