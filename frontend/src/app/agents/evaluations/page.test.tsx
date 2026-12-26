// @vitest-environment happy-dom
import { render, screen } from "@testing-library/react";
import { expect, test, vi } from "vitest";

import EvaluationsPage, { metadata } from "./page";

// 這一頁只負責把內容放上來；內容本身在 EvaluationsDashboard 的測試裡驗證。
vi.mock("@/features/evaluations/EvaluationsDashboard", () => ({
  EvaluationsDashboard: () => <h1>LLM 題庫評估 Evaluations</h1>,
}));

test("names the page and shows its content", () => {
  render(<EvaluationsPage />);

  expect(metadata.title).toBe("LLM 題庫評估 Evaluations");
  expect(screen.getByRole("heading", { level: 1, name: "LLM 題庫評估 Evaluations" })).toBeTruthy();
});
