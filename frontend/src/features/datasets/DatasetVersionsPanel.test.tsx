// @vitest-environment happy-dom
import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, test, vi } from "vitest";

import type { ResourceView } from "@/lib/resourceView";
import { errorResponse } from "@/test/analysisFixtures";
import {
  ALREADY_BUILT_RESPONSE,
  BUILT_VERSION,
  DATASET_VERSIONS,
  datasetRetryPath,
  FAILED_VERSION,
  PENDING_VERSION,
  RETRIED_VERSION,
  RUNNING_VERSION,
} from "@/test/datasetFixtures";
import { BACKEND_UNREACHABLE } from "@/test/fixtures";
import { renderWithProviders } from "@/test/renderWithProviders";
import { countRequests, stubBackend, successResponse } from "@/test/stubBackend";
import type { DatasetVersion } from "@/types/dataset";

import { DatasetVersionsPanel } from "./DatasetVersionsPanel";

type PanelOptions = {
  isPolling?: boolean;
  selectedId?: string | null;
  onSelect?: (versionId: string) => void;
};

function renderPanel(
  view: ResourceView<readonly DatasetVersion[]>,
  { isPolling = false, selectedId = null, onSelect = vi.fn() }: PanelOptions = {},
) {
  return renderWithProviders(
    <DatasetVersionsPanel
      isPolling={isPolling}
      onRetry={vi.fn()}
      onSelect={onSelect}
      selectedId={selectedId}
      view={view}
    />,
  );
}

function ready(data: readonly DatasetVersion[]): ResourceView<readonly DatasetVersion[]> {
  return { kind: "ready", data, refreshError: null };
}

function cellTexts(row: HTMLElement): string[] {
  return within(row).getAllByRole("cell").map((cell) => cell.textContent ?? "");
}

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("DatasetVersionsPanel", () => {
  test("shows the name, version, status, symbols, range, definitions, counts and quality of a built version", () => {
    renderPanel(ready([BUILT_VERSION]));

    const [, row] = screen.getAllByRole("row");
    expect(cellTexts(row)).toEqual([
      "2026-12-25 16:20:00 UTC",
      "btc-eth-2026v2 · okx",
      "完成",
      "BTC-USDT-SWAPETH-USDT-SWAP",
      "2026-06-01 00:00 UTC→ 2026-12-26 00:00 UTC",
      "order_block_retest_1hsweep_mss_fvg_15m",
      "45",
      "20",
      "警告",
      "檢視",
    ]);
  });

  test("shows dashes, not zeros, for a version that has not been built yet", () => {
    renderPanel(ready([PENDING_VERSION]));

    const [, row] = screen.getAllByRole("row");
    expect(cellTexts(row).slice(2, 3)).toEqual(["等待中"]);
    expect(cellTexts(row).slice(6, 9)).toEqual(["—", "—", "—"]);
  });

  test("shows the error message the backend recorded beneath a failed version", () => {
    renderPanel(ready([FAILED_VERSION]));

    const [, row, detail] = screen.getAllByRole("row");
    expect(cellTexts(row)).toContain("失敗");
    expect(detail.textContent).toBe("無法派送到背景工作佇列");
  });

  test("says it is updating by itself while a version is being built", () => {
    renderPanel(ready([RUNNING_VERSION, BUILT_VERSION]), { isPolling: true });

    expect(screen.getByText("自動更新中")).toBeTruthy();
  });

  test("shows how many versions are listed once nothing is being built", () => {
    renderPanel(ready(DATASET_VERSIONS));

    expect(screen.getByText(/最近/).textContent).toBe("最近 2 個版本");
  });

  test("says so, and what to do next, when no dataset has been built", () => {
    renderPanel(ready([]));

    expect(screen.getByText("還沒有任何資料集。用「建立資料集」表單建立第一個。")).toBeTruthy();
    expect(screen.queryByRole("table")).toBeNull();
  });

  test("shows the error and no rows when the list cannot be loaded", () => {
    renderPanel({ kind: "error", error: BACKEND_UNREACHABLE, lastSuccessAt: null });

    expect(screen.getByText("無法取得資料集版本")).toBeTruthy();
    expect(screen.queryByRole("table")).toBeNull();
  });

  test("keeps the older versions behind a toggle", async () => {
    const user = userEvent.setup();
    const versions = Array.from({ length: 10 }, (_, index) => ({
      ...BUILT_VERSION,
      id: `version-${index}`,
      version: 10 - index,
    }));
    renderPanel(ready(versions));
    const rowsBefore = screen.getAllByRole("row").length;

    await user.click(screen.getByRole("button", { name: "顯示全部 10 筆" }));

    expect(rowsBefore).toBe(9);
    expect(screen.getAllByRole("row")).toHaveLength(11);
  });
});

describe("DatasetVersionsPanel selection", () => {
  test("reports which version the user wants to look at", async () => {
    const user = userEvent.setup();
    const onSelect = vi.fn();
    renderPanel(ready(DATASET_VERSIONS), { onSelect });

    const [, viewFailed] = screen.getAllByRole("button", { name: "檢視" });
    await user.click(viewFailed);

    expect(onSelect).toHaveBeenCalledExactlyOnceWith(FAILED_VERSION.id);
  });

  test("marks the version that is being looked at", () => {
    renderPanel(ready(DATASET_VERSIONS), { selectedId: BUILT_VERSION.id });

    const pressed = screen
      .getAllByRole("button", { name: /^檢視/ })
      .map((button) => [button.textContent, button.getAttribute("aria-pressed")]);
    expect(pressed).toEqual([
      ["檢視中", "true"],
      ["檢視", "false"],
    ]);
  });
});

describe("DatasetVersionsPanel retry", () => {
  const RETRY_PATH = datasetRetryPath(FAILED_VERSION.id);

  test("offers to run every unfinished version again, and never a built one", () => {
    renderPanel(ready([FAILED_VERSION, PENDING_VERSION, RUNNING_VERSION, BUILT_VERSION]));

    const builtRow = screen.getAllByRole("row").at(-1) as HTMLElement;
    expect(screen.getAllByRole("button", { name: "重新執行" })).toHaveLength(1);
    expect(screen.getAllByRole("button", { name: "重新派送" })).toHaveLength(2);
    expect(within(builtRow).queryByRole("button", { name: /重新/ })).toBeNull();
  });

  test("asks the backend to build the version again when the button is pressed", async () => {
    const user = userEvent.setup();
    const fetchMock = stubBackend({ [RETRY_PATH]: successResponse(RETRIED_VERSION, 202) });
    renderPanel(ready([FAILED_VERSION]));

    await user.click(screen.getByRole("button", { name: "重新執行" }));

    await waitFor(() => expect(countRequests(fetchMock, RETRY_PATH)).toBe(1));
    expect(fetchMock.mock.calls[0][1]?.method).toBe("POST");
    expect(screen.queryByRole("alert")).toBeNull();
  });

  test("shows the backend's message beneath the version when the retry is refused", async () => {
    const user = userEvent.setup();
    stubBackend({ [RETRY_PATH]: ALREADY_BUILT_RESPONSE });
    renderPanel(ready([FAILED_VERSION, BUILT_VERSION]));

    await user.click(screen.getByRole("button", { name: "重新執行" }));

    const alert = await screen.findByRole("alert");
    expect(within(alert).getByText("重新執行失敗")).toBeTruthy();
    expect(within(alert).getByText("這個版本已經建好，不能重新執行")).toBeTruthy();
    expect(within(alert).getByText("DATASET_ALREADY_BUILT · HTTP 409")).toBeTruthy();
    expect(screen.getAllByRole("alert")).toHaveLength(1);
  });

  test("can be tried again after the backend refused, for example while the queue is unreachable", async () => {
    const user = userEvent.setup();
    const routes = {
      [RETRY_PATH]: errorResponse(503, "DISPATCH_FAILED", "無法派送到背景工作佇列"),
    };
    const fetchMock = stubBackend(routes);
    renderPanel(ready([FAILED_VERSION]));
    await user.click(screen.getByRole("button", { name: "重新執行" }));
    expect((await screen.findByRole("alert")).textContent).toContain("DISPATCH_FAILED · HTTP 503");
    routes[RETRY_PATH] = successResponse(RETRIED_VERSION, 202);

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
    renderPanel(ready([RUNNING_VERSION]));

    await user.click(screen.getByRole("button", { name: "重新派送" }));

    const button = await screen.findByRole<HTMLButtonElement>("button", { name: "重新派送中…" });
    expect(button.disabled).toBe(true);
    release(Response.json(successResponse(RUNNING_VERSION, 202).body, { status: 202 }));
    await waitFor(() => expect(fetchMock).toHaveBeenCalledOnce());
  });
});
