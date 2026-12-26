// @vitest-environment happy-dom
import { render, screen } from "@testing-library/react";
import { expect, test, vi } from "vitest";

import MonitoringPage, { metadata } from "./page";

// 這一頁只負責把內容放上來；內容本身在 MonitoringDashboard 的測試裡驗證。
vi.mock("@/features/monitoring/MonitoringDashboard", () => ({
  MonitoringDashboard: () => <h1>監控 Monitoring</h1>,
}));

test("names the page and shows its content", () => {
  render(<MonitoringPage />);

  expect(metadata.title).toBe("監控 Monitoring");
  expect(screen.getByRole("heading", { level: 1, name: "監控 Monitoring" })).toBeTruthy();
});
