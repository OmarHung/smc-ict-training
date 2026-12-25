import { afterEach, describe, expect, test, vi } from "vitest";

import { errorResponse } from "@/test/analysisFixtures";
import {
  ALREADY_BUILT_RESPONSE,
  BUILT_DETAIL,
  BUILT_VERSION,
  CHART_SETUPS,
  CHART_SETUPS_PATH,
  DATASET_PATHS,
  DATASET_STATISTICS,
  DATASET_VERSIONS,
  datasetPath,
  datasetRetryPath,
  FAILED_DETAIL,
  FAILED_VERSION,
  LONG_SETUP,
  metaResponse,
  NO_DATASET_RESPONSE,
  PENDING_VERSION,
  RETRIED_VERSION,
  SAMPLES,
  SAMPLES_META,
  samplesPath,
  SETUP_DEFINITIONS,
  SETUPS_META,
  statisticsPath,
} from "@/test/datasetFixtures";
import { fileResponse, stubBackend, successResponse } from "@/test/stubBackend";
import type { DatasetBuildRequest, SetupQuery } from "@/types/dataset";

import { ApiError } from "./apiError";
import {
  buildExportPath,
  buildSamplesPath,
  buildSetupsPath,
  downloadDatasetExport,
  getDatasetSamples,
  getDatasetStatistics,
  getDatasetVersion,
  getDatasetVersions,
  getSetupDefinitions,
  getSetups,
  requestDatasetBuild,
  retryDatasetBuild,
} from "./datasetApi";

const BUILD_REQUEST: DatasetBuildRequest = {
  name: "btc-eth-2026",
  recipe: {
    exchange: "okx",
    symbols: ["BTC-USDT-SWAP"],
    start: "2026-06-01T00:00:00Z",
    end: "2026-12-01T00:00:00Z",
    definitions: ["order_block_retest_1h"],
  },
};

const SETUP_QUERY: SetupQuery = {
  exchange: "okx",
  symbol: "BTC-USDT-SWAP",
  timeframe: "1H",
  status: "valid",
  start: "2026-12-25T12:00:00.000Z",
  end: "2026-12-25T15:00:01.000Z",
  limit: 5000,
};

const VERSION_ID = BUILT_VERSION.id;

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("dataset versions", () => {
  test("reads the list of versions through the same-origin proxy", async () => {
    const fetchMock = stubBackend({ [DATASET_PATHS.list]: successResponse(DATASET_VERSIONS) });

    const versions = await getDatasetVersions();

    expect(fetchMock.mock.calls[0][0]).toBe(DATASET_PATHS.list);
    expect(fetchMock.mock.calls[0][1]?.method).toBe("GET");
    expect(versions).toEqual(DATASET_VERSIONS);
  });

  test("keeps the empty fields of a version that has not been built", async () => {
    stubBackend({ [DATASET_PATHS.list]: successResponse([PENDING_VERSION]) });

    const [version] = await getDatasetVersions();

    expect(version.quality_status).toBeNull();
    expect(version.content_checksum).toBeNull();
    expect(version.started_at).toBeNull();
  });

  test("rejects a version with a status the screen cannot present", async () => {
    stubBackend({
      [DATASET_PATHS.list]: successResponse([{ ...BUILT_VERSION, status: "cancelled" }]),
    });

    await expect(getDatasetVersions()).rejects.toMatchObject({ code: "INVALID_RESPONSE" });
  });

  test("reads one version with its recipe, source data and quality checks", async () => {
    const path = datasetPath(VERSION_ID);
    const fetchMock = stubBackend({ [path]: successResponse(BUILT_DETAIL) });

    const detail = await getDatasetVersion(VERSION_ID);

    expect(fetchMock.mock.calls[0][0]).toBe(path);
    expect(detail).toEqual(BUILT_DETAIL);
  });

  test("accepts a version that failed before reading any data", async () => {
    stubBackend({ [datasetPath(FAILED_VERSION.id)]: successResponse(FAILED_DETAIL) });

    const detail = await getDatasetVersion(FAILED_VERSION.id);

    expect(detail.source_data).toBeNull();
    expect(detail.quality).toBeNull();
  });

  test("escapes the version id so it cannot change the path", async () => {
    const fetchMock = stubBackend({});

    await expect(getDatasetVersion("../system/info")).rejects.toBeInstanceOf(ApiError);

    expect(fetchMock.mock.calls[0][0]).toBe("/api/v1/datasets/..%2Fsystem%2Finfo");
  });
});

describe("building a dataset", () => {
  test("posts the request as JSON and returns the version that was created", async () => {
    const fetchMock = stubBackend({ [DATASET_PATHS.build]: successResponse(PENDING_VERSION, 202) });

    const created = await requestDatasetBuild(BUILD_REQUEST);

    const [path, init] = fetchMock.mock.calls[0];
    expect(path).toBe(DATASET_PATHS.build);
    expect(init?.method).toBe("POST");
    expect(JSON.parse(String(init?.body))).toEqual(BUILD_REQUEST);
    expect(created).toEqual(PENDING_VERSION);
  });

  test("never sends an admin key from the browser", async () => {
    const fetchMock = stubBackend({ [DATASET_PATHS.build]: successResponse(PENDING_VERSION, 202) });

    await requestDatasetBuild(BUILD_REQUEST);

    expect(new Headers(fetchMock.mock.calls[0][1]?.headers).has("x-api-key")).toBe(false);
  });

  test("reports the validation error of the backend as it is", async () => {
    const details = [{ loc: ["body", "recipe", "warmup_days"], msg: "Input should be less than or equal to 730" }];
    stubBackend({
      [DATASET_PATHS.build]: errorResponse(422, "VALIDATION_ERROR", "請求參數不正確", details),
    });

    await expect(requestDatasetBuild(BUILD_REQUEST)).rejects.toMatchObject({
      code: "VALIDATION_ERROR",
      status: 422,
      message: "請求參數不正確",
      details,
    });
  });

  test("asks the backend to run an unfinished build again", async () => {
    const path = datasetRetryPath(FAILED_VERSION.id);
    const fetchMock = stubBackend({ [path]: successResponse(RETRIED_VERSION, 202) });

    const retried = await retryDatasetBuild(FAILED_VERSION.id);

    expect(fetchMock.mock.calls[0][0]).toBe(path);
    expect(fetchMock.mock.calls[0][1]?.method).toBe("POST");
    expect(fetchMock.mock.calls[0][1]?.body).toBeUndefined();
    expect(retried).toEqual(RETRIED_VERSION);
  });

  test("reports that a built version cannot be run again", async () => {
    stubBackend({ [datasetRetryPath(VERSION_ID)]: ALREADY_BUILT_RESPONSE });

    await expect(retryDatasetBuild(VERSION_ID)).rejects.toMatchObject({
      code: "DATASET_ALREADY_BUILT",
      status: 409,
    });
  });
});

describe("dataset statistics", () => {
  test("reads the statistics and the quality checks of a built version", async () => {
    const path = statisticsPath(VERSION_ID);
    const fetchMock = stubBackend({ [path]: successResponse(DATASET_STATISTICS) });

    const statistics = await getDatasetStatistics(VERSION_ID);

    expect(fetchMock.mock.calls[0][0]).toBe(path);
    expect(statistics).toEqual(DATASET_STATISTICS);
  });

  test("accepts groups and resolutions the frontend has never seen", async () => {
    const overall = DATASET_STATISTICS.statistics.samples.overall;
    const statistics = {
      ...DATASET_STATISTICS,
      statistics: {
        ...DATASET_STATISTICS.statistics,
        samples: { ...DATASET_STATISTICS.statistics.samples, by_session: { sydney: overall } },
        labels: { resolution: { tick_data: 3 }, with_notes: 0 },
      },
    };
    stubBackend({ [statisticsPath(VERSION_ID)]: successResponse(statistics) });

    expect(await getDatasetStatistics(VERSION_ID)).toEqual(statistics);
  });

  test("reports that the version has not been built yet", async () => {
    stubBackend({
      [statisticsPath(VERSION_ID)]: errorResponse(409, "DATASET_NOT_READY", "這個版本還沒建好"),
    });

    await expect(getDatasetStatistics(VERSION_ID)).rejects.toMatchObject({
      code: "DATASET_NOT_READY",
      status: 409,
    });
  });
});

describe("dataset samples", () => {
  test("asks for one page and leaves out the filters that are not set", () => {
    expect(buildSamplesPath(VERSION_ID, { limit: 25, offset: 50 })).toBe(
      samplesPath(VERSION_ID, "limit=25&offset=50"),
    );
  });

  test("adds every filter that is set", () => {
    const path = buildSamplesPath(VERSION_ID, {
      limit: 25,
      offset: 0,
      definition: "order_block_retest_1h",
      direction: "long",
      split: "train",
      outcome: "tp_first",
    });

    expect(path).toBe(
      samplesPath(
        VERSION_ID,
        "limit=25&offset=0&definition=order_block_retest_1h&direction=long&split=train&outcome=tp_first",
      ),
    );
  });

  test("returns the page together with the total the backend reports", async () => {
    const path = samplesPath(VERSION_ID);
    const fetchMock = stubBackend({ [path]: metaResponse(SAMPLES, SAMPLES_META) });

    const page = await getDatasetSamples(VERSION_ID, { limit: 25, offset: 0 });

    expect(fetchMock.mock.calls[0][0]).toBe(path);
    expect(page).toEqual({ data: SAMPLES, meta: SAMPLES_META });
  });

  test("rejects a page without the paging information", async () => {
    stubBackend({ [samplesPath(VERSION_ID)]: successResponse(SAMPLES) });

    await expect(getDatasetSamples(VERSION_ID, { limit: 25, offset: 0 })).rejects.toMatchObject({
      code: "INVALID_RESPONSE",
    });
  });

  test("rejects a sample whose times cannot be placed on a chart", async () => {
    const broken = [{ ...SAMPLES[0], detected_at: "not-a-time" }];
    stubBackend({ [samplesPath(VERSION_ID)]: metaResponse(broken, SAMPLES_META) });

    await expect(getDatasetSamples(VERSION_ID, { limit: 25, offset: 0 })).rejects.toMatchObject({
      code: "INVALID_RESPONSE",
    });
  });
});

describe("dataset export", () => {
  test("points at the export of the whole version in the chosen format", () => {
    expect(buildExportPath(VERSION_ID, "csv")).toBe(`${datasetPath(VERSION_ID)}/export?format=csv`);
    expect(buildExportPath(VERSION_ID, "parquet")).toBe(
      `${datasetPath(VERSION_ID)}/export?format=parquet`,
    );
  });

  test("limits the export to one split when asked", () => {
    expect(buildExportPath(VERSION_ID, "csv", "train")).toBe(
      `${datasetPath(VERSION_ID)}/export?format=csv&split=train`,
    );
  });

  test("escapes the version id so it cannot change the path", () => {
    expect(buildExportPath("a/b", "csv")).toBe("/api/v1/datasets/a%2Fb/export?format=csv");
  });

  test("downloads the file with the name the backend chose", async () => {
    const path = buildExportPath(VERSION_ID, "csv", "train");
    stubBackend({ [path]: fileResponse("setup_id,symbol\nabc,BTC\n", "btc-eth-2026-v2-train.csv", "text/csv") });

    const file = await downloadDatasetExport(VERSION_ID, "csv", "train");

    expect(file.filename).toBe("btc-eth-2026-v2-train.csv");
    expect(await file.blob.text()).toBe("setup_id,symbol\nabc,BTC\n");
  });

  test("falls back to a plain name when the backend does not give one", async () => {
    const path = buildExportPath(VERSION_ID, "parquet");
    stubBackend({ [path]: () => new Response("PAR1") });

    const file = await downloadDatasetExport(VERSION_ID, "parquet");

    expect(file.filename).toBe("dataset-export.parquet");
  });

  test("reports why the backend refused instead of handing back the error as a file", async () => {
    const path = buildExportPath(VERSION_ID, "csv");
    const message = "要匯出的樣本有 61234 筆，超過單次匯出的上限 50000 筆";
    stubBackend({ [path]: errorResponse(422, "EXPORT_TOO_LARGE", message) });

    const refused = downloadDatasetExport(VERSION_ID, "csv");

    await expect(refused).rejects.toBeInstanceOf(ApiError);
    await expect(refused).rejects.toMatchObject({ code: "EXPORT_TOO_LARGE", status: 422, message });
  });

  test("reports a failure that is not an api envelope as an invalid response", async () => {
    const path = buildExportPath(VERSION_ID, "csv");
    stubBackend({ [path]: () => new Response("<html>502</html>", { status: 502 }) });

    await expect(downloadDatasetExport(VERSION_ID, "csv")).rejects.toMatchObject({
      code: "INVALID_RESPONSE",
      status: 502,
    });
  });
});

describe("setup definitions", () => {
  test("reads the built-in definitions", async () => {
    const fetchMock = stubBackend({
      [DATASET_PATHS.definitions]: successResponse(SETUP_DEFINITIONS),
    });

    const definitions = await getSetupDefinitions();

    expect(fetchMock.mock.calls[0][0]).toBe(DATASET_PATHS.definitions);
    expect(definitions).toEqual(SETUP_DEFINITIONS);
  });
});

describe("setups", () => {
  test("asks for the setups of one series inside a window", () => {
    expect(buildSetupsPath(SETUP_QUERY)).toBe(CHART_SETUPS_PATH);
  });

  test("leaves out the conditions that are not set", () => {
    const query: SetupQuery = { exchange: "okx", symbol: "BTC-USDT-SWAP", timeframe: "1H", limit: 500 };

    expect(buildSetupsPath(query)).toBe(
      "/api/v1/analysis/setups?exchange=okx&symbol=BTC-USDT-SWAP&timeframe=1H&limit=500",
    );
  });

  test("returns the setups together with the dataset version they come from", async () => {
    const fetchMock = stubBackend({ [CHART_SETUPS_PATH]: metaResponse(CHART_SETUPS, SETUPS_META) });

    const result = await getSetups(SETUP_QUERY);

    expect(fetchMock.mock.calls[0][0]).toBe(CHART_SETUPS_PATH);
    expect(result).toEqual({ data: CHART_SETUPS, meta: SETUPS_META });
  });

  test("accepts a setup that was rejected and therefore has no label", async () => {
    const rejected = { ...LONG_SETUP, status: "rejected", failed_required: ["displacement"], label: null };
    stubBackend({ [CHART_SETUPS_PATH]: metaResponse([rejected], SETUPS_META) });

    const result = await getSetups(SETUP_QUERY);

    expect(result.data[0].label).toBeNull();
  });

  test("reads the price at the moment each setup formed", async () => {
    stubBackend({ [CHART_SETUPS_PATH]: metaResponse(CHART_SETUPS, SETUPS_META) });

    const result = await getSetups(SETUP_QUERY);

    expect(result.data.map((setup) => setup.reference_price)).toEqual([49005, 49015]);
  });

  test("refuses a setup without the price at detection, which the backend always sends", async () => {
    const withoutReference = Object.fromEntries(
      Object.entries(LONG_SETUP).filter(([field]) => field !== "reference_price"),
    );
    stubBackend({ [CHART_SETUPS_PATH]: metaResponse([withoutReference], SETUPS_META) });

    await expect(getSetups(SETUP_QUERY)).rejects.toMatchObject({ code: "INVALID_RESPONSE" });
  });

  test("keeps the reason when no built dataset includes the symbol", async () => {
    stubBackend({ [CHART_SETUPS_PATH]: NO_DATASET_RESPONSE });

    await expect(getSetups(SETUP_QUERY)).rejects.toMatchObject({
      code: "NOT_FOUND",
      status: 404,
      details: { reason: "NO_COMPLETED_DATASET" },
    });
  });
});
