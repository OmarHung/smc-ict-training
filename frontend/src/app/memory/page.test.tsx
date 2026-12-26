// @vitest-environment happy-dom
import { render, screen } from "@testing-library/react";
import { expect, test, vi } from "vitest";

import MemoryPage, { metadata } from "./page";

// 這一頁只負責把內容放上來；內容本身在 MemoryDashboard 的測試裡驗證。
vi.mock("@/features/memory/MemoryDashboard", () => ({
  MemoryDashboard: () => <h1>交易記憶 Memory</h1>,
}));

test("names the page and shows its content", () => {
  render(<MemoryPage />);

  expect(metadata.title).toBe("交易記憶 Memory");
  expect(screen.getByRole("heading", { level: 1, name: "交易記憶 Memory" })).toBeTruthy();
});
