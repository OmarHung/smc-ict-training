// @vitest-environment happy-dom
import { render, screen } from "@testing-library/react";
import { expect, test, vi } from "vitest";

import ObservationsPage, { metadata } from "./page";

// 這一頁只負責把內容放上來；內容本身在 ObservationsDashboard 的測試裡驗證。
vi.mock("@/features/observations/ObservationsDashboard", () => ({
  ObservationsDashboard: () => <h1>AI 旁觀模擬交易</h1>,
}));

test("names the page and shows its content", () => {
  render(<ObservationsPage />);

  expect(metadata.title).toBe("AI 旁觀模擬交易");
  expect(screen.getByRole("heading", { level: 1, name: "AI 旁觀模擬交易" })).toBeTruthy();
});
