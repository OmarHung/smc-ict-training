import { describe, expect, test } from "vitest";

import type { ResourceView } from "@/lib/resourceView";
import {
  BUILT_DETAIL,
  BUILT_VERSION,
  DATASET_VERSIONS,
  FAILED_VERSION,
  PENDING_VERSION,
  RUNNING_VERSION,
} from "@/test/datasetFixtures";
import { BACKEND_UNREACHABLE } from "@/test/fixtures";
import type { DatasetVersion, SourceData } from "@/types/dataset";

import {
  canRetryDataset,
  describeDatasets,
  describeRetryAction,
  describeVersion,
  isDatasetBuilt,
  listSourceFunding,
  listSourceSeries,
} from "./datasets";

function ready(data: readonly DatasetVersion[]): ResourceView<readonly DatasetVersion[]> {
  return { kind: "ready", data, refreshError: null };
}

const SOURCE = BUILT_DETAIL.source_data as SourceData;

describe("isDatasetBuilt", () => {
  test("is true only once the build has succeeded", () => {
    expect(isDatasetBuilt(BUILT_VERSION)).toBe(true);
    expect([PENDING_VERSION, RUNNING_VERSION, FAILED_VERSION].map(isDatasetBuilt)).toEqual([
      false,
      false,
      false,
    ]);
  });
});

describe("canRetryDataset", () => {
  test("offers a retry for every version that is not finished, and never for a built one", () => {
    expect([PENDING_VERSION, RUNNING_VERSION, FAILED_VERSION].map(canRetryDataset)).toEqual([
      true,
      true,
      true,
    ]);
    expect(canRetryDataset(BUILT_VERSION)).toBe(false);
  });
});

describe("describeRetryAction", () => {
  test("calls it a re-run for a failed build", () => {
    expect(describeRetryAction(FAILED_VERSION)).toEqual({ idle: "重新執行", busy: "重新執行中…" });
  });

  test.each([PENDING_VERSION, RUNNING_VERSION])(
    "calls it a re-dispatch for a $status build, because that is all the backend does",
    (version) => {
      expect(describeRetryAction(version)).toEqual({ idle: "重新派送", busy: "重新派送中…" });
    },
  );
});

describe("describeVersion", () => {
  test("names a version by its dataset and number", () => {
    expect(describeVersion(BUILT_VERSION)).toBe("btc-eth-2026 v2");
  });
});

describe("describeDatasets", () => {
  test("says it is reading before the list arrives", () => {
    expect(describeDatasets({ kind: "loading" })).toBe("正在讀取資料集…");
  });

  test("says so when the list cannot be loaded", () => {
    const view = { kind: "error", error: BACKEND_UNREACHABLE, lastSuccessAt: null } as const;

    expect(describeDatasets(view)).toBe("目前無法取得資料集。");
  });

  test("says so when nothing has been built", () => {
    expect(describeDatasets(ready([]))).toBe("還沒有任何資料集。");
  });

  test("counts the versions on the list", () => {
    expect(describeDatasets(ready(DATASET_VERSIONS))).toBe("最近 2 個版本。");
  });

  test("counts the versions that are still being built", () => {
    const versions = [PENDING_VERSION, RUNNING_VERSION, ...DATASET_VERSIONS];

    expect(describeDatasets(ready(versions))).toBe("最近 4 個版本，其中 2 個建置中。");
  });
});

describe("listSourceSeries", () => {
  test("lists every symbol and timeframe the build read, in the backend's order", () => {
    const rows = listSourceSeries(SOURCE);

    expect(rows.map(({ symbol, timeframe, series }) => [symbol, timeframe, series.bars])).toEqual([
      ["BTC-USDT-SWAP", "15m", 28900],
      ["BTC-USDT-SWAP", "1H", 7225],
      ["ETH-USDT-SWAP", "1H", 7225],
    ]);
    expect(new Set(rows.map((row) => row.key)).size).toBe(rows.length);
  });
});

describe("listSourceFunding", () => {
  test("lists how many funding rates each symbol had", () => {
    expect(listSourceFunding(SOURCE).map(({ symbol, funding }) => [symbol, funding.count])).toEqual([
      ["BTC-USDT-SWAP", 894],
      ["ETH-USDT-SWAP", 0],
    ]);
  });
});
