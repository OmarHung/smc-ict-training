// @vitest-environment happy-dom
import { render, screen } from "@testing-library/react";
import { expect, test, vi } from "vitest";

import KnowledgePage, { metadata } from "./page";

// 這一頁只負責把內容放上來；內容本身在 KnowledgeDashboard 的測試裡驗證。
vi.mock("@/features/knowledge/KnowledgeDashboard", () => ({
  KnowledgeDashboard: () => <h1>知識庫 Knowledge</h1>,
}));

test("names the page and shows its content", () => {
  render(<KnowledgePage />);

  expect(metadata.title).toBe("知識庫 Knowledge");
  expect(screen.getByRole("heading", { level: 1, name: "知識庫 Knowledge" })).toBeTruthy();
});
