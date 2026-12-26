// @vitest-environment happy-dom
import { act, render, screen } from "@testing-library/react";
import { describe, expect, test, vi } from "vitest";

import BacktestPage, { metadata } from "./page";

// 這一頁只負責把網址上的編號交給回測明細；明細本身在 BacktestDetail 的測試裡驗證。
vi.mock("@/features/backtesting/BacktestDetail", () => ({
  BacktestDetail: ({ jobId }: { jobId: string }) => <h1>回測 {jobId}</h1>,
}));

const JOB_ID = "4a29195b-10bb-4fb4-a106-939f2b25c50f";

describe("BacktestPage", () => {
  test("names the page in the browser tab", () => {
    expect(metadata.title).toBe("回測明細 Backtest");
  });

  test("shows the backtest whose id is in the address", async () => {
    // 編號是之後才解析出來的：等 React 把 Suspense 裡面的內容換上來。
    await act(async () => {
      render(
        <BacktestPage
          params={Promise.resolve({ id: JOB_ID })}
          searchParams={Promise.resolve({})}
        />,
      );
    });

    expect(screen.getByRole("heading", { level: 1, name: `回測 ${JOB_ID}` })).toBeTruthy();
    expect(screen.queryByRole("status")).toBeNull();
  });

  test("says the backtest is being read until the address is known", () => {
    render(
      <BacktestPage
        params={new Promise<{ id: string }>(() => undefined)}
        searchParams={Promise.resolve({})}
      />,
    );

    expect(screen.getByRole("status").textContent).toBe("正在讀取回測…");
    expect(screen.queryByRole("heading")).toBeNull();
  });
});
