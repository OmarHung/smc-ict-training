// @vitest-environment happy-dom
import { render, screen } from "@testing-library/react";
import { expect, test, vi } from "vitest";

import ObservationsPage, { metadata } from "./page";

// 這一頁只負責把內容放上來；內容本身在 ObservationsDashboard 的測試裡驗證。
vi.mock("@/features/observations/ObservationsDashboard", () => ({
  ObservationsDashboard: () => <h1>LLM 旁觀 Observations</h1>,
}));

test("names the page and shows its content", () => {
  render(<ObservationsPage />);

  expect(metadata.title).toBe("LLM 旁觀 Observations");
  expect(screen.getByRole("heading", { level: 1, name: "LLM 旁觀 Observations" })).toBeTruthy();
});
