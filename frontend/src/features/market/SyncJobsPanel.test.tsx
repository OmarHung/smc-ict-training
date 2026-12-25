// @vitest-environment happy-dom
import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, test, vi } from "vitest";

import type { ResourceView } from "@/lib/resourceView";
import { BACKEND_UNREACHABLE } from "@/test/fixtures";
import {
  FAILED_JOB,
  RUNNING_JOB,
  SNAPSHOT_JOB,
  SUCCEEDED_JOB,
  SYNC_JOBS,
} from "@/test/marketFixtures";
import type { SyncJob } from "@/types/market";

import { SyncJobsPanel } from "./SyncJobsPanel";

function renderPanel(view: ResourceView<readonly SyncJob[]>, isPolling = false) {
  return render(<SyncJobsPanel isPolling={isPolling} onRetry={vi.fn()} view={view} />);
}

function ready(data: readonly SyncJob[]): ResourceView<readonly SyncJob[]> {
  return { kind: "ready", data, refreshError: null };
}

function cellTexts(row: HTMLElement): string[] {
  return within(row).getAllByRole("cell").map((cell) => cell.textContent ?? "");
}

describe("SyncJobsPanel", () => {
  test("shows the status, mode, range and row counts of a job", () => {
    renderPanel(ready([SUCCEEDED_JOB]));

    const [, row] = screen.getAllByRole("row");
    expect(cellTexts(row)).toEqual([
      "2026-12-25 16:07:43 UTC",
      "BTC-USDT-SWAP1H · okx",
      "K 線",
      "增量",
      "完成",
      "2026-12-25 14:00 UTC→ 2026-12-25 16:07 UTC",
      "3",
      "1",
      "1",
      "0",
    ]);
  });

  test("shows the error message the backend recorded beneath a failed job", () => {
    renderPanel(ready([FAILED_JOB]));

    const [, row, detail] = screen.getAllByRole("row");
    expect(cellTexts(row)).toContain("失敗");
    expect(cellTexts(row)).toContain("回補");
    expect(detail.textContent).toBe("無法派送到背景工作佇列");
  });

  test("shows an unexpected worker error exactly as the backend worded it", () => {
    const message = "RuntimeError：內部錯誤，詳細內容請查看 worker 日誌";
    renderPanel(ready([{ ...FAILED_JOB, error_message: message }]));

    expect(screen.getByText(message)).toBeTruthy();
  });

  test("shows a dash, not a made-up range, for a job without a timeframe or a range", () => {
    renderPanel(ready([SNAPSHOT_JOB]));

    const [, row] = screen.getAllByRole("row");
    expect(cellTexts(row).slice(1, 6)).toEqual(["BTC-USDT-SWAP— · okx", "合約規格", "快照", "完成", "—"]);
  });

  test("says the list is updating by itself while a job is in progress", () => {
    renderPanel(ready([RUNNING_JOB, SUCCEEDED_JOB]), true);

    expect(screen.getByText("自動更新中")).toBeTruthy();
    expect(screen.getByText("執行中")).toBeTruthy();
    expect(screen.queryByText(/最近/)).toBeNull();
  });

  test("shows how many jobs are listed once nothing is in progress", () => {
    renderPanel(ready(SYNC_JOBS));

    expect(screen.queryByText("自動更新中")).toBeNull();
    expect(screen.getByText(/最近/).textContent).toBe("最近 3 個");
  });

  test("lists the latest eight jobs until asked for all of them", async () => {
    const user = userEvent.setup();
    const jobs = Array.from({ length: 10 }, (_, index) => ({ ...SUCCEEDED_JOB, id: `job-${index}` }));
    renderPanel(ready(jobs));

    expect(screen.getAllByRole("row")).toHaveLength(9);
    await user.click(screen.getByRole("button", { name: "顯示全部 10 筆" }));

    expect(screen.getAllByRole("row")).toHaveLength(11);
  });

  test("says there are no jobs yet when the backend returns an empty list", () => {
    renderPanel(ready([]));

    expect(screen.getByText(/還沒有任何同步工作/)).toBeTruthy();
    expect(screen.queryByText(/最近/)).toBeNull();
  });

  test("explains that the jobs could not be read when the backend is unreachable", () => {
    renderPanel({ kind: "error", error: BACKEND_UNREACHABLE, lastSuccessAt: null });

    expect(screen.getByText("無法取得同步工作")).toBeTruthy();
    expect(screen.queryByRole("table")).toBeNull();
  });

  test("keeps the earlier list and says so when a refresh fails", () => {
    renderPanel({ kind: "ready", data: [SUCCEEDED_JOB], refreshError: BACKEND_UNREACHABLE });

    expect(screen.getAllByRole("row")).toHaveLength(2);
    expect(screen.getByText(/無法更新，顯示的是先前取得的資料/)).toBeTruthy();
  });
});
