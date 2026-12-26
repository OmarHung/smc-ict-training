// @vitest-environment happy-dom
import { render, screen } from "@testing-library/react";
import { expect, test, vi } from "vitest";

import ReviewsPage, { metadata } from "./page";

// 這一頁只負責把內容放上來；內容本身在 ReviewsDashboard 的測試裡驗證。
vi.mock("@/features/reviews/ReviewsDashboard", () => ({
  ReviewsDashboard: () => <h1>LLM 審查 Reviews</h1>,
}));

test("names the page and shows its content", () => {
  render(<ReviewsPage />);

  expect(metadata.title).toBe("LLM 審查 Reviews");
  expect(screen.getByRole("heading", { level: 1, name: "LLM 審查 Reviews" })).toBeTruthy();
});
