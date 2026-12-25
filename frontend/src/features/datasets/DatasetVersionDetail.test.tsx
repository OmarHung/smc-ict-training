// @vitest-environment happy-dom
import { render, screen, within, type BoundFunctions, type queries } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, test, vi } from "vitest";

import { errorResponse } from "@/test/analysisFixtures";
import {
  BUILT_DETAIL,
  BUILT_VERSION,
  DATASET_STATISTICS,
  datasetPath,
  FAILED_DETAIL,
  FAILED_VERSION,
  metaResponse,
  PENDING_VERSION,
  RUNNING_VERSION,
  SAMPLES,
  SAMPLES_META,
  samplesPath,
  statisticsPath,
} from "@/test/datasetFixtures";
import { createQueryTestContext, renderWithProviders } from "@/test/renderWithProviders";
import {
  fileResponse,
  stubBackend,
  successResponse,
  type StubFile,
  type StubResponse,
} from "@/test/stubBackend";
import type { DatasetVersion, DatasetVersionDetail as VersionDetail } from "@/types/dataset";

import { DatasetVersionDetail } from "./DatasetVersionDetail";

/** `within(...)` 回傳的查詢函式。 */
type Scope = BoundFunctions<typeof queries>;

const BUILT_ID = BUILT_VERSION.id;

/** 建好的版本會用到的三個讀取端點。 */
const BUILT_ROUTES: Record<string, StubResponse> = {
  [datasetPath(BUILT_ID)]: successResponse(BUILT_DETAIL),
  [statisticsPath(BUILT_ID)]: successResponse(DATASET_STATISTICS),
  [samplesPath(BUILT_ID)]: metaResponse(SAMPLES, SAMPLES_META),
};

function detailOf(version: DatasetVersion): VersionDetail {
  return { ...FAILED_DETAIL, ...version };
}

function item(scope: Scope, label: string): string | null | undefined {
  return scope.getByText(label, { selector: "dt" }).nextElementSibling?.textContent;
}

async function renderBuilt(extraRoutes: Record<string, StubResponse | StubFile> = {}) {
  const fetchMock = stubBackend({ ...BUILT_ROUTES, ...extraRoutes });
  renderWithProviders(<DatasetVersionDetail version={BUILT_VERSION} />);
  const card = within(await screen.findByRole("region", { name: "版本明細 btc-eth-2026 v2" }));
  await card.findByText("摘要 Summary");
  return { card, fetchMock };
}

/** 記下頁面交給瀏覽器存檔的檔案（檔名與內容），不真的觸發下載。 */
function captureSavedFiles(): { name: string; blob: Blob }[] {
  const saved: { name: string; blob: Blob }[] = [];
  const blobs = new Map<string, Blob>();
  vi.spyOn(URL, "createObjectURL").mockImplementation((blob) => {
    const url = `blob:test/${blobs.size}`;
    blobs.set(url, blob as Blob);
    return url;
  });
  vi.spyOn(URL, "revokeObjectURL").mockImplementation(() => undefined);
  vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(function (this: HTMLAnchorElement) {
    const blob = blobs.get(this.href);
    if (blob !== undefined) {
      saved.push({ name: this.download, blob });
    }
  });
  return saved;
}

afterEach(() => {
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

describe("DatasetVersionDetail for a built version", () => {
  test("summarises what was built, from what, and when", async () => {
    const { card } = await renderBuilt();

    expect(item(card, "版本編號")).toBe(BUILT_ID);
    expect(item(card, "狀態")).toBe("完成");
    expect(item(card, "說明")).toBe("BTC 與 ETH 的 Order Block 回測與 Sweep 模型");
    expect(item(card, "標的")).toBe("BTC-USDT-SWAP、ETH-USDT-SWAP · okx");
    expect(item(card, "範圍")).toBe("2026-06-01 00:00 UTC→ 2026-12-26 00:00 UTC");
    expect(item(card, "Setup 定義")).toBe("order_block_retest_1h、sweep_mss_fvg_15m");
    expect(item(card, "Setup / 樣本")).toBe("45 / 20");
    expect(item(card, "品質檢查結果")).toBe("警告");
    expect(item(card, "嘗試次數")).toBe("1");
    expect(item(card, "建立")).toBe("2026-12-25 16:20:00 UTC");
    expect(item(card, "結束")).toBe("2026-12-25 16:24:41 UTC");
  });

  test("shows the module versions, the fingerprints and what an equal content checksum means", async () => {
    const { card } = await renderBuilt();

    expect(item(card, "模組版本")).toBe(
      "rule 1.0.0 · setup 1.1.0 · feature 1.0.0 · label 1.2.0 · dataset 1.0.0",
    );
    expect(item(card, "配方指紋 recipe_fingerprint")).toBe("9f2c41d07ab35e68");
    expect(item(card, "資料版本 source_data_version")).toBe(BUILT_VERSION.source_data_version);
    expect(item(card, "內容雜湊 content_checksum")).toBe(BUILT_VERSION.content_checksum);
    expect(
      card.getByText(
        "同樣的配方加上同樣的市場資料，會得到相同的內容雜湊；兩個版本的內容雜湊相同，代表樣本內容完全一樣。",
      ),
    ).toBeTruthy();
  });

  test("lists every quality check with its status and the backend's wording", async () => {
    const { card } = await renderBuilt();

    const checks = within(card.getByRole("list", { name: "品質檢查" })).getAllByRole("listitem");
    expect(checks.map((check) => check.textContent)).toEqual([
      "通過time_order樣本依成立時間排序，沒有重複",
      "警告train_size訓練集只有 14 筆樣本，少於建議的 200 筆",
      "警告source_gapsBTC-USDT-SWAP 1H 缺 2 根",
    ]);
  });

  test("lists the candles each symbol and timeframe contributed, and draws attention to gaps", async () => {
    const { card } = await renderBuilt();

    const table = within(card.getByRole("group", { name: "資料來源" }));
    const rows = table.getAllByRole("row").slice(1);
    const cells = rows.map((row) => within(row).getAllByRole("cell").map((cell) => cell.textContent));
    expect(cells).toEqual([
      ["BTC-USDT-SWAP", "15m", "28,900", "2026-03-03 00:00 UTC", "2026-12-25 15:45 UTC", "0"],
      ["BTC-USDT-SWAP", "1H", "7,225", "2026-03-03 00:00 UTC", "2026-12-25 15:00 UTC", "2"],
      ["ETH-USDT-SWAP", "1H", "7,225", "2026-03-03 00:00 UTC", "2026-12-25 15:00 UTC", "0"],
    ]);
    expect(within(rows[1]).getAllByRole("cell")[5].querySelector(".text-warning")).not.toBeNull();
    expect(within(rows[0]).getAllByRole("cell")[5].querySelector(".text-warning")).toBeNull();
  });

  test("uses dashes for the first and the last candle of a series that had none", async () => {
    const emptySource = {
      ...BUILT_DETAIL.source_data,
      symbols: {
        "SOL-USDT-SWAP": {
          series: {
            "1H": {
              bars: 0,
              first_bar_time: null,
              last_bar_time: null,
              missing_bars: 0,
              checksum: "emptyemptyempty1",
            },
          },
          funding_rates: { count: 0, first_time: null, last_time: null, checksum: "emptyemptyempty0" },
        },
      },
    };
    stubBackend({
      ...BUILT_ROUTES,
      [datasetPath(BUILT_ID)]: successResponse({ ...BUILT_DETAIL, source_data: emptySource }),
    });
    renderWithProviders(<DatasetVersionDetail version={BUILT_VERSION} />);
    const card = within(await screen.findByRole("region", { name: "版本明細 btc-eth-2026 v2" }));

    const table = within(await card.findByRole("group", { name: "資料來源" }));

    const [row] = table.getAllByRole("row").slice(1);
    expect(within(row).getAllByRole("cell").map((cell) => cell.textContent)).toEqual([
      "SOL-USDT-SWAP",
      "1H",
      "0",
      "—",
      "—",
      "0",
    ]);
  });

  test("lists how many funding rates each symbol had, and the range the build loaded", async () => {
    const { card } = await renderBuilt();

    const funding = within(card.getByRole("list", { name: "資金費率筆數" })).getAllByRole("listitem");
    expect(funding.map((entry) => entry.textContent)).toEqual([
      "BTC-USDT-SWAP 894 筆",
      "ETH-USDT-SWAP 0 筆",
    ]);
    expect(item(card, "讀取範圍（含暖機）")).toBe("2026-03-03 00:00 UTC→ 2026-12-30 04:00 UTC");
  });

  test("shows the recipe exactly as the backend stored it", async () => {
    const { card } = await renderBuilt();

    const recipe = card.getByLabelText("這個版本使用的完整配方");
    expect(JSON.parse(recipe.textContent ?? "")).toEqual(BUILT_DETAIL.recipe);
  });

  test("saves the csv or parquet file under the name the backend chose", async () => {
    const user = userEvent.setup();
    const saved = captureSavedFiles();
    const { card } = await renderBuilt({
      [`/api/v1/datasets/${BUILT_ID}/export?format=csv`]: fileResponse(
        "setup_id\nabc\n",
        "btc-eth-2026-v2.csv",
        "text/csv",
      ),
      [`/api/v1/datasets/${BUILT_ID}/export?format=parquet`]: fileResponse(
        "PAR1",
        "btc-eth-2026-v2.parquet",
        "application/vnd.apache.parquet",
      ),
    });

    await user.click(card.getByRole("button", { name: "下載 CSV" }));
    await vi.waitFor(() => expect(saved).toHaveLength(1));
    await user.click(card.getByRole("button", { name: "下載 Parquet" }));
    await vi.waitFor(() => expect(saved).toHaveLength(2));

    expect(saved.map((file) => file.name)).toEqual(["btc-eth-2026-v2.csv", "btc-eth-2026-v2.parquet"]);
    expect(await saved[0].blob.text()).toBe("setup_id\nabc\n");
    expect(card.queryByRole("alert")).toBeNull();
  });

  test("exports only one split when one is chosen", async () => {
    const user = userEvent.setup();
    const saved = captureSavedFiles();
    const path = `/api/v1/datasets/${BUILT_ID}/export?format=csv&split=test`;
    const { card, fetchMock } = await renderBuilt({
      [path]: fileResponse("setup_id\n", "btc-eth-2026-v2-test.csv", "text/csv"),
    });

    await user.selectOptions(card.getByLabelText("匯出的切分"), "test");
    await user.click(card.getByRole("button", { name: "下載 CSV" }));
    await vi.waitFor(() => expect(saved).toHaveLength(1));

    expect(fetchMock.mock.calls.map(([input]) => input)).toContain(path);
    expect(saved[0].name).toBe("btc-eth-2026-v2-test.csv");
  });

  test("says why the backend refused an export instead of saving the error as a file", async () => {
    const user = userEvent.setup();
    const saved = captureSavedFiles();
    const message = "要匯出的樣本有 61234 筆，超過單次匯出的上限 50000 筆；請用 split 分批匯出";
    const { card } = await renderBuilt({
      [`/api/v1/datasets/${BUILT_ID}/export?format=csv`]: errorResponse(
        422,
        "EXPORT_TOO_LARGE",
        message,
      ),
    });

    await user.click(card.getByRole("button", { name: "下載 CSV" }));

    const alert = within(await card.findByRole("alert"));
    expect(alert.getByText("匯出失敗")).toBeDefined();
    expect(alert.getByText(message)).toBeDefined();
    expect(alert.getByText("EXPORT_TOO_LARGE · HTTP 422")).toBeDefined();
    expect(saved).toEqual([]);
  });

  test("clears the earlier failure once another export succeeds", async () => {
    const user = userEvent.setup();
    const saved = captureSavedFiles();
    const { card } = await renderBuilt({
      [`/api/v1/datasets/${BUILT_ID}/export?format=csv`]: errorResponse(
        429,
        "EXPORT_BUSY",
        "已經有 2 個匯出正在進行，請稍後再試",
      ),
      [`/api/v1/datasets/${BUILT_ID}/export?format=parquet`]: fileResponse(
        "PAR1",
        "btc-eth-2026-v2.parquet",
        "application/vnd.apache.parquet",
      ),
    });

    await user.click(card.getByRole("button", { name: "下載 CSV" }));
    await card.findByRole("alert");
    await user.click(card.getByRole("button", { name: "下載 Parquet" }));
    await vi.waitFor(() => expect(saved).toHaveLength(1));

    expect(card.queryByRole("alert")).toBeNull();
  });

  test("shows the statistics and the samples beneath the record", async () => {
    await renderBuilt();

    const statistics = within(await screen.findByRole("region", { name: "統計 Statistics" }));
    const samples = within(await screen.findByRole("region", { name: "樣本 Samples" }));
    expect(await statistics.findByText("整體")).toBeTruthy();
    expect(await samples.findByText("第 1–2 筆，共 2 筆")).toBeTruthy();
  });

  test("says so when a built version recorded neither checks nor sources", async () => {
    stubBackend({
      ...BUILT_ROUTES,
      [datasetPath(BUILT_ID)]: successResponse({ ...BUILT_DETAIL, quality: null, source_data: null }),
    });
    renderWithProviders(<DatasetVersionDetail version={BUILT_VERSION} />);

    expect(await screen.findByText("這個版本沒有品質檢查的紀錄。")).toBeTruthy();
    expect(screen.getByText("這個版本沒有記錄實際使用的資料。")).toBeTruthy();
  });
});

describe("DatasetVersionDetail for a version that is not built", () => {
  test.each([
    {
      version: PENDING_VERSION,
      status: "等待中",
      note: "這個版本還在等待建置，所以還沒有品質檢查、統計與樣本；建好之後這裡會自動更新。",
    },
    {
      version: RUNNING_VERSION,
      status: "執行中",
      note: "這個版本正在建置，所以還沒有品質檢查、統計與樣本；建好之後這裡會自動更新。",
    },
    {
      version: FAILED_VERSION,
      status: "失敗",
      note: "這個版本沒有建好，所以沒有品質檢查、統計與樣本。可以在版本清單重新執行。",
    },
  ])("shows only the status and the recipe of a $version.status version, and says what happens next", async ({ version, status, note }) => {
    stubBackend({ [datasetPath(version.id)]: successResponse(detailOf(version)) });
    renderWithProviders(<DatasetVersionDetail version={version} />);

    const card = within(await screen.findByRole("region", { name: /^版本明細/ }));
    expect(await card.findByText(note)).toBeTruthy();
    expect(item(card, "狀態")).toBe(status);
    expect(item(card, "Setup / 樣本")).toBe("—");
    expect(item(card, "內容雜湊 content_checksum")).toBe("—");
    expect(JSON.parse(card.getByLabelText("這個版本使用的完整配方").textContent ?? "")).toEqual(
      FAILED_DETAIL.recipe,
    );
    expect(card.queryByRole("list", { name: "品質檢查" })).toBeNull();
    expect(card.queryByRole("link")).toBeNull();
  });

  test("shows the error the backend recorded for a failed build", async () => {
    stubBackend({ [datasetPath(FAILED_VERSION.id)]: successResponse(FAILED_DETAIL) });
    renderWithProviders(<DatasetVersionDetail version={FAILED_VERSION} />);

    expect(await screen.findByText("無法派送到背景工作佇列")).toBeTruthy();
  });

  test.each([PENDING_VERSION, RUNNING_VERSION, FAILED_VERSION])(
    "never asks for the statistics or the samples of a $status version, which the backend would refuse",
    async (version) => {
      const fetchMock = stubBackend({ [datasetPath(version.id)]: successResponse(detailOf(version)) });
      renderWithProviders(<DatasetVersionDetail version={version} />);

      await screen.findByText("摘要 Summary");

      expect(fetchMock.mock.calls.map(([path]) => path)).toEqual([datasetPath(version.id)]);
      expect(screen.queryByRole("region", { name: "統計 Statistics" })).toBeNull();
      expect(screen.queryByRole("region", { name: "樣本 Samples" })).toBeNull();
    },
  );
});

describe("DatasetVersionDetail loading and errors", () => {
  test("says it is reading before the record arrives", () => {
    stubBackend({ [datasetPath(FAILED_VERSION.id)]: successResponse(FAILED_DETAIL) });

    renderWithProviders(<DatasetVersionDetail version={FAILED_VERSION} />);

    expect(screen.getByRole("status").textContent).toBe("正在讀取這個版本的完整紀錄…");
  });

  test("shows the backend error and lets the user retry when the record cannot be loaded", async () => {
    const user = userEvent.setup();
    const path = datasetPath(FAILED_VERSION.id);
    const routes = { [path]: errorResponse(404, "NOT_FOUND", "找不到這個資料集版本") };
    stubBackend(routes);
    renderWithProviders(<DatasetVersionDetail version={FAILED_VERSION} />);
    expect(await screen.findByText("找不到這個資料集版本")).toBeTruthy();
    expect(screen.getByText("無法取得這個版本的完整紀錄")).toBeTruthy();

    routes[path] = successResponse(FAILED_DETAIL);
    await user.click(screen.getByRole("button", { name: "重試" }));

    expect(await screen.findByText("摘要 Summary")).toBeTruthy();
  });

  test("reads the record again when the list reports a new status for the version", async () => {
    const path = datasetPath(PENDING_VERSION.id);
    const routes: Record<string, StubResponse> = {
      [path]: successResponse(detailOf(PENDING_VERSION)),
    };
    stubBackend(routes);
    const { wrapper } = createQueryTestContext();
    const { rerender } = render(<DatasetVersionDetail version={PENDING_VERSION} />, { wrapper });
    await screen.findByText(/還在等待建置/);

    routes[path] = successResponse(detailOf({ ...PENDING_VERSION, status: "failed" }));
    rerender(<DatasetVersionDetail version={{ ...PENDING_VERSION, status: "failed" }} />);

    expect(await screen.findByText(/沒有建好/)).toBeTruthy();
  });
});
