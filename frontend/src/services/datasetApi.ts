import { z } from "zod";

import {
  datasetStatisticsSchema,
  datasetVersionDetailSchema,
  datasetVersionSchema,
  sampleSchema,
  samplesMetaSchema,
  setupDefinitionSchema,
  setupSchema,
  setupsMetaSchema,
  type DatasetBuildRequest,
  type DatasetStatistics,
  type DatasetVersion,
  type DatasetVersionDetail,
  type ExportFormat,
  type SamplePage,
  type SampleQuery,
  type SetupDefinition,
  type SetupQuery,
  type SetupResult,
  type SplitRole,
} from "@/types/dataset";

import { apiFileRequest, apiRequest, apiRequestWithMeta } from "./apiClient";

const DATASETS_PATH = "/api/v1/datasets";

/** Setup 來自資料集的建置，但查詢它的端點放在 `/analysis` 底下。 */
const SETUPS_PATH = "/api/v1/analysis/setups";
const SETUP_DEFINITIONS_PATH = "/api/v1/analysis/setup-definitions";

const versionListSchema = z.array(datasetVersionSchema);
const sampleListSchema = z.array(sampleSchema);
const setupListSchema = z.array(setupSchema);
const definitionListSchema = z.array(setupDefinitionSchema);

function versionPath(versionId: string): string {
  return `${DATASETS_PATH}/${encodeURIComponent(versionId)}`;
}

/** 建立資料集的新版本（背景執行），回傳建立的版本。管理金鑰由 proxy 在伺服器端附上。 */
export function requestDatasetBuild(request: DatasetBuildRequest): Promise<DatasetVersion> {
  return apiRequest(`${DATASETS_PATH}/build`, datasetVersionSchema, {
    method: "POST",
    body: request,
  });
}

/**
 * 重新執行沒有完成的建置：失敗的會回到等待中，等待中 / 執行中的只是重新派送。
 * 已經建好的版本不能重新執行（409 DATASET_ALREADY_BUILT）。管理金鑰由 proxy 在伺服器端附上。
 */
export function retryDatasetBuild(versionId: string): Promise<DatasetVersion> {
  return apiRequest(`${versionPath(versionId)}/retry`, datasetVersionSchema, { method: "POST" });
}

/** 資料集版本清單，新的在前（後端預設回傳最近 50 個）。 */
export function getDatasetVersions(signal?: AbortSignal): Promise<DatasetVersion[]> {
  return apiRequest(DATASETS_PATH, versionListSchema, { signal });
}

/** 單一版本：清單的欄位之外，還有完整的配方、實際使用的資料與品質檢查。 */
export function getDatasetVersion(
  versionId: string,
  signal?: AbortSignal,
): Promise<DatasetVersionDetail> {
  return apiRequest(versionPath(versionId), datasetVersionDetailSchema, { signal });
}

/** 統計與品質檢查。版本還沒建好時後端回 409 DATASET_NOT_READY。 */
export function getDatasetStatistics(
  versionId: string,
  signal?: AbortSignal,
): Promise<DatasetStatistics> {
  return apiRequest(`${versionPath(versionId)}/statistics`, datasetStatisticsSchema, { signal });
}

/** 組出樣本查詢的路徑；沒有指定的篩選條件不會出現在網址上。 */
export function buildSamplesPath(versionId: string, query: SampleQuery): string {
  const params = new URLSearchParams({
    limit: String(query.limit),
    offset: String(query.offset),
  });
  const filters = ["definition", "direction", "split", "outcome"] as const;
  for (const filter of filters) {
    const value = query[filter];
    if (value !== undefined) {
      params.set(filter, value);
    }
  }
  return `${versionPath(versionId)}/samples?${params.toString()}`;
}

/** 一頁樣本（依成立時間由舊到新），`meta.total` 是符合條件的總筆數。 */
export function getDatasetSamples(
  versionId: string,
  query: SampleQuery,
  signal?: AbortSignal,
): Promise<SamplePage> {
  return apiRequestWithMeta(buildSamplesPath(versionId, query), sampleListSchema, samplesMetaSchema, {
    signal,
  });
}

/**
 * 匯出檔案的路徑。成功時後端回傳的是檔案（不是 envelope）。
 *
 * @param split 只匯出這一段；省略時匯出全部
 */
export function buildExportPath(versionId: string, format: ExportFormat, split?: SplitRole): string {
  const params = new URLSearchParams({ format });
  if (split !== undefined) {
    params.set("split", split);
  }
  return `${versionPath(versionId)}/export?${params.toString()}`;
}

/** 匯出的檔案：內容與存檔用的檔名。 */
export interface ExportedFile {
  blob: Blob;
  filename: string;
}

/**
 * 下載匯出檔。後端拒絕時（樣本超過單次上限、同時匯出的數量已滿、版本還沒建好）丟出後端的錯誤，
 * 不會把錯誤內容當成檔案。
 *
 * @param split 只匯出這一段；省略時匯出全部
 */
export async function downloadDatasetExport(
  versionId: string,
  format: ExportFormat,
  split?: SplitRole,
  signal?: AbortSignal,
): Promise<ExportedFile> {
  const file = await apiFileRequest(buildExportPath(versionId, format, split), { signal });
  return { blob: file.blob, filename: file.filename ?? `dataset-export.${format}` };
}

/** 隨程式提供的 Setup 定義（依名稱排序）。 */
export function getSetupDefinitions(signal?: AbortSignal): Promise<SetupDefinition[]> {
  return apiRequest(SETUP_DEFINITIONS_PATH, definitionListSchema, { signal });
}

/** 組出 Setup 查詢的路徑；沒有指定的條件不會出現在網址上。 */
export function buildSetupsPath(query: SetupQuery): string {
  const params = new URLSearchParams({
    exchange: query.exchange,
    symbol: query.symbol,
    timeframe: query.timeframe,
    limit: String(query.limit),
  });
  const optional = ["status", "start", "end"] as const;
  for (const name of optional) {
    const value = query[name];
    if (value !== undefined) {
      params.set(name, value);
    }
  }
  return `${SETUPS_PATH}?${params.toString()}`;
}

/**
 * 最新建好、而且包含這個標的的資料集版本裡的 Setup（由舊到新），`meta` 說明是哪一個版本。
 * 沒有任何建好的資料集包含這個標的時，後端回 404，`details.reason` 是 `NO_COMPLETED_DATASET`。
 */
export function getSetups(query: SetupQuery, signal?: AbortSignal): Promise<SetupResult> {
  return apiRequestWithMeta(buildSetupsPath(query), setupListSchema, setupsMetaSchema, { signal });
}
