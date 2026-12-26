// @vitest-environment happy-dom
import { render, screen } from "@testing-library/react";
import { expect, test, vi } from "vitest";

import ResearchPage, { metadata } from "./page";

// 這一頁只負責把內容放上來；內容本身在 ResearchDashboard 的測試裡驗證。
vi.mock("@/features/research/ResearchDashboard", () => ({
  ResearchDashboard: () => <h1>策略研究 Research</h1>,
}));

test("names the page and shows its content", () => {
  render(<ResearchPage />);

  expect(metadata.title).toBe("策略研究 Research");
  expect(screen.getByRole("heading", { level: 1, name: "策略研究 Research" })).toBeTruthy();
});
