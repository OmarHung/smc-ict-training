// @vitest-environment happy-dom
import { render, screen } from "@testing-library/react";
import { describe, expect, test, vi } from "vitest";

import PaperTradingPage, { metadata } from "./page";

// 這一頁只負責把模擬交易頁的內容放上來；內容本身在 PaperTradingDashboard 的測試裡驗證。
vi.mock("@/features/paperTrading/PaperTradingDashboard", () => ({
  PaperTradingDashboard: () => <h1>模擬交易 Paper Trading</h1>,
}));

describe("PaperTradingPage", () => {
  test("names the page in the browser tab", () => {
    expect(metadata.title).toBe("模擬交易 Paper Trading");
  });

  test("shows the paper trading dashboard", () => {
    render(<PaperTradingPage />);

    expect(screen.getByRole("heading", { level: 1, name: "模擬交易 Paper Trading" })).toBeTruthy();
  });
});
