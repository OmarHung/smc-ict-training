// @vitest-environment happy-dom
import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, test, vi } from "vitest";

import type { ResourceView } from "@/lib/resourceView";
import {
  ANALYSIS_RUNS,
  errorResponse,
  FAILED_RUN,
  GAPPY_RUN,
  PENDING_RUN,
  RETRIED_RUN,
  retryPath,
  RUN_DETAIL,
  RUNNING_RUN,
  runDetailPath,
  SUCCEEDED_RUN,
} from "@/test/analysisFixtures";
import { BACKEND_UNREACHABLE } from "@/test/fixtures";
import { renderWithProviders } from "@/test/renderWithProviders";
import { countRequests, stubBackend, successResponse } from "@/test/stubBackend";
import type { AnalysisRun } from "@/types/analysis";

import { AnalysisRunsPanel } from "./AnalysisRunsPanel";

function renderPanel(view: ResourceView<readonly AnalysisRun[]>, isPolling = false) {
  return renderWithProviders(
    <AnalysisRunsPanel isPolling={isPolling} onRetry={vi.fn()} view={view} />,
  );
}

function ready(data: readonly AnalysisRun[]): ResourceView<readonly AnalysisRun[]> {
  return { kind: "ready", data, refreshError: null };
}

function cellTexts(row: HTMLElement): string[] {
  return within(row).getAllByRole("cell").map((cell) => cell.textContent ?? "");
}

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("AnalysisRunsPanel", () => {
  test("shows the status, bars, gaps, analysed-until and configuration of a finished run", () => {
    renderPanel(ready([SUCCEEDED_RUN]));

    const [, row] = screen.getAllByRole("row");
    expect(cellTexts(row)).toEqual([
      "2026-12-25 17:50:06 UTC",
      "BTC-USDT-SWAPokx",
      "1H",
      "完成",
      "26,152",
      "0",
      "2026-12-25 16:00 UTC",
      "bfbaba9f9b826d9e規則 1.0.0",
      "展開",
    ]);
  });

  test("lists how many results of each kind a finished run produced", () => {
    renderPanel(ready([SUCCEEDED_RUN]));

    const counts = within(screen.getByRole("list", { name: "各類結果筆數" })).getAllByRole("listitem");
    expect(counts.map((item) => item.textContent)).toEqual([
      "Swing 10,647",
      "結構突破 3,948",
      "Displacement 1,105",
      "FVG 9,472",
      "Order Block 1,586",
      "流動性價位 18,190",
      "流動性事件 27,073",
      "Dealing Range 3,296",
      "交易時段 7,629",
      "開盤價 2,180",
    ]);
  });

  test("shows dashes, not zeros, for a run that has not produced anything yet", () => {
    renderPanel(ready([PENDING_RUN]));

    const [, row] = screen.getAllByRole("row");
    expect(cellTexts(row).slice(2, 7)).toEqual(["4H", "等待中", "—", "—", "—"]);
    expect(screen.queryByRole("list", { name: "各類結果筆數" })).toBeNull();
  });

  test("shows the error message the backend recorded beneath a failed run", () => {
    renderPanel(ready([FAILED_RUN]));

    const [, row, detail] = screen.getAllByRole("row");
    expect(cellTexts(row)).toContain("失敗");
    expect(detail.textContent).toBe("無法派送到背景工作佇列");
  });

  test("draws attention to missing bars, which affect the results", () => {
    renderPanel(ready([GAPPY_RUN]));

    const [, row] = screen.getAllByRole("row");
    const missing = within(row).getAllByRole("cell")[5];
    expect(missing.textContent).toBe("3");
    expect(missing.querySelector(".text-warning")).not.toBeNull();
  });

  test("says it is updating by itself while a run is in progress", () => {
    renderPanel(ready([PENDING_RUN, SUCCEEDED_RUN]), true);

    expect(screen.getByText("自動更新中")).toBeTruthy();
  });

  test("shows how many runs are listed once nothing is in progress", () => {
    renderPanel(ready(ANALYSIS_RUNS));

    expect(screen.getByText(/最近/).textContent).toBe("最近 3 次");
  });

  test("says so when no analysis has been created", () => {
    renderPanel(ready([]));

    expect(screen.getByText("還沒有任何分析。用上方的表單建立第一個。")).toBeTruthy();
    expect(screen.queryByRole("table")).toBeNull();
  });

  test("shows the error and no rows when the list cannot be loaded", () => {
    renderPanel({ kind: "error", error: BACKEND_UNREACHABLE, lastSuccessAt: null });

    expect(screen.getByText("無法取得分析紀錄")).toBeTruthy();
    expect(screen.queryByRole("table")).toBeNull();
  });

  test("keeps the older runs behind a toggle", async () => {
    const user = userEvent.setup();
    const runs = Array.from({ length: 10 }, (_, index) => ({
      ...SUCCEEDED_RUN,
      id: `run-${index}`,
      result_counts: null,
    }));
    renderPanel(ready(runs));
    const rowsBefore = screen.getAllByRole("row").length;

    await user.click(screen.getByRole("button", { name: "顯示全部 10 筆" }));

    expect(rowsBefore).toBe(9);
    expect(screen.getAllByRole("row")).toHaveLength(11);
  });
});

describe("AnalysisRunsPanel run detail", () => {
  async function expandFirstRun() {
    const user = userEvent.setup();
    await user.click(screen.getByRole("button", { name: "展開" }));
    return user;
  }

  test("asks for the full record only when a run is expanded", async () => {
    const path = runDetailPath(SUCCEEDED_RUN.id);
    const fetchMock = stubBackend({ [path]: successResponse(RUN_DETAIL) });
    renderPanel(ready([SUCCEEDED_RUN]));
    const requestsBefore = countRequests(fetchMock, path);

    await expandFirstRun();
    await screen.findByText(/"history_size": 500/);

    expect(requestsBefore).toBe(0);
    expect(countRequests(fetchMock, path)).toBe(1);
    expect(screen.getByRole("button", { name: "收合" }).getAttribute("aria-expanded")).toBe("true");
  });

  test("shows the configuration the run actually used, exactly as the backend stored it", async () => {
    stubBackend({ [runDetailPath(SUCCEEDED_RUN.id)]: successResponse(RUN_DETAIL) });
    renderPanel(ready([SUCCEEDED_RUN]));

    await expandFirstRun();

    const config = await screen.findByLabelText("這次分析使用的完整設定");
    expect(JSON.parse(config.textContent ?? "")).toEqual(RUN_DETAIL.config);
  });

  test("shows the summary, the data range and the input checksum of the run", async () => {
    stubBackend({ [runDetailPath(SUCCEEDED_RUN.id)]: successResponse(RUN_DETAIL) });
    renderPanel(ready([SUCCEEDED_RUN]));

    await expandFirstRun();

    const detail = within(await screen.findByRole("region", { name: /34b1cd0f 的完整紀錄/ }));
    expect(detail.getByText("偏向 Bias").nextElementSibling?.textContent).toBe("偏多 Bullish");
    expect(detail.getByText("Premium / Discount").nextElementSibling?.textContent).toBe(
      "Premium · 50.4%",
    );
    expect(detail.getByText("指定範圍").nextElementSibling?.textContent).toBe("不限制");
    expect(detail.getByText("實際 K 線").nextElementSibling?.textContent).toBe(
      "2024-01-01 00:00 UTC→ 2026-12-25 15:00 UTC",
    );
    expect(detail.getByText(SUCCEEDED_RUN.input_checksum ?? "")).toBeTruthy();
    expect(detail.getByText(SUCCEEDED_RUN.id)).toBeTruthy();
  });

  test("says there is no summary for a run that has not finished", async () => {
    const detailRun = { ...RUN_DETAIL, ...PENDING_RUN };
    stubBackend({ [runDetailPath(PENDING_RUN.id)]: successResponse(detailRun) });
    renderPanel(ready([PENDING_RUN]));

    await expandFirstRun();

    expect(await screen.findByText("分析完成之後才有摘要。")).toBeTruthy();
    expect(screen.getByText("指定範圍").nextElementSibling?.textContent).toBe(
      "2026-11-01 00:00 UTC→ 2026-12-01 00:00 UTC",
    );
  });

  test("shows the backend error and lets the user retry when the record cannot be loaded", async () => {
    const path = runDetailPath(SUCCEEDED_RUN.id);
    const routes = { [path]: errorResponse(404, "NOT_FOUND", "找不到這次分析") };
    stubBackend(routes);
    renderPanel(ready([SUCCEEDED_RUN]));
    const user = await expandFirstRun();
    expect(await screen.findByText("找不到這次分析")).toBeTruthy();
    expect(screen.getByText("NOT_FOUND · HTTP 404")).toBeTruthy();

    routes[path] = successResponse(RUN_DETAIL);
    await user.click(screen.getByRole("button", { name: "重試" }));

    expect(await screen.findByText(/"history_size": 500/)).toBeTruthy();
  });

  test("hides the record again when the run is collapsed", async () => {
    stubBackend({ [runDetailPath(SUCCEEDED_RUN.id)]: successResponse(RUN_DETAIL) });
    renderPanel(ready([SUCCEEDED_RUN]));
    const user = await expandFirstRun();
    await screen.findByText(/"history_size": 500/);

    await user.click(screen.getByRole("button", { name: "收合" }));

    expect(screen.queryByText(/"history_size": 500/)).toBeNull();
  });
});

describe("AnalysisRunsPanel retry", () => {
  const RETRY_PATH = retryPath(FAILED_RUN.id);

  test("offers to run a failed analysis again, and only a failed one", () => {
    renderPanel(ready([FAILED_RUN, PENDING_RUN, RUNNING_RUN, SUCCEEDED_RUN]));

    const [, failedRow, , ...otherRows] = screen.getAllByRole("row");
    expect(within(failedRow).getByRole("button", { name: "重新執行" })).toBeTruthy();
    expect(screen.getAllByRole("button", { name: "重新執行" })).toHaveLength(1);
    expect(otherRows.length).toBeGreaterThan(0);
  });

  test("asks the backend to run the analysis again when the button is pressed", async () => {
    const user = userEvent.setup();
    const fetchMock = stubBackend({ [RETRY_PATH]: successResponse(RETRIED_RUN, 202) });
    renderPanel(ready([FAILED_RUN]));

    await user.click(screen.getByRole("button", { name: "重新執行" }));

    await waitFor(() => expect(countRequests(fetchMock, RETRY_PATH)).toBe(1));
    expect(fetchMock.mock.calls[0][1]?.method).toBe("POST");
    expect(screen.queryByRole("alert")).toBeNull();
  });

  test("shows the backend's message beneath the run when the retry is refused", async () => {
    const user = userEvent.setup();
    stubBackend({
      [RETRY_PATH]: errorResponse(409, "RUN_ALREADY_SUCCEEDED", "這次分析已經完成，不能重新執行"),
    });
    renderPanel(ready([FAILED_RUN, SUCCEEDED_RUN]));

    await user.click(screen.getByRole("button", { name: "重新執行" }));

    const alert = await screen.findByRole("alert");
    expect(within(alert).getByText("重新執行失敗")).toBeTruthy();
    expect(within(alert).getByText("這次分析已經完成，不能重新執行")).toBeTruthy();
    expect(within(alert).getByText("RUN_ALREADY_SUCCEEDED · HTTP 409")).toBeTruthy();
    expect(screen.getAllByRole("alert")).toHaveLength(1);
  });

  test("can be tried again after the backend refused, for example while the queue is unreachable", async () => {
    const user = userEvent.setup();
    const routes = {
      [RETRY_PATH]: errorResponse(503, "DISPATCH_FAILED", "無法派送到背景工作佇列"),
    };
    const fetchMock = stubBackend(routes);
    renderPanel(ready([FAILED_RUN]));
    await user.click(screen.getByRole("button", { name: "重新執行" }));
    expect((await screen.findByRole("alert")).textContent).toContain("DISPATCH_FAILED · HTTP 503");
    routes[RETRY_PATH] = successResponse(RETRIED_RUN, 202);

    await user.click(screen.getByRole("button", { name: "重新執行" }));

    await waitFor(() => expect(screen.queryByRole("alert")).toBeNull());
    expect(countRequests(fetchMock, RETRY_PATH)).toBe(2);
  });

  test("cannot be pressed twice while the request is on its way", async () => {
    const user = userEvent.setup();
    let release: (response: Response) => void = () => undefined;
    const pending = new Promise<Response>((resolve) => {
      release = resolve;
    });
    const fetchMock = vi.fn(() => pending);
    vi.stubGlobal("fetch", fetchMock);
    renderPanel(ready([FAILED_RUN]));

    await user.click(screen.getByRole("button", { name: "重新執行" }));

    const button = await screen.findByRole<HTMLButtonElement>("button", { name: "重新執行中…" });
    expect(button.disabled).toBe(true);
    release(Response.json(successResponse(RETRIED_RUN, 202).body, { status: 202 }));
    await waitFor(() => expect(fetchMock).toHaveBeenCalledOnce());
  });
});
