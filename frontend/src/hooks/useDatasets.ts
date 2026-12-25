import { keepPreviousData, useQuery, type UseQueryResult } from "@tanstack/react-query";

import {
  getDatasetSamples,
  getDatasetStatistics,
  getDatasetVersion,
  getDatasetVersions,
  getSetupDefinitions,
} from "@/services/datasetApi";
import type {
  DatasetStatistics,
  DatasetStatus,
  DatasetVersion,
  DatasetVersionDetail,
  SamplePage,
  SampleQuery,
  SetupDefinition,
} from "@/types/dataset";

import { ANALYSIS_QUERY_KEYS } from "./useAnalysisRuns";
import { useInvalidateWhenSettled } from "./useInvalidateWhenSettled";

/** 資料集功能各個查詢的 key，重新整理與失效時共用。 */
export const DATASET_QUERY_KEYS = {
  /** 資料集頁面讀的所有查詢（清單、明細、統計、樣本、定義）；「重新整理」用它一次全部重新取得。 */
  all: ["datasets"],
  versions: ["datasets", "versions"],
  /** 狀態是 key 的一部分：清單顯示版本換了狀態時，明細會重新取得。 */
  version: (version: Pick<DatasetVersion, "id" | "status">) => [
    "datasets",
    "version",
    version.id,
    version.status,
  ],
  statistics: (versionId: string) => ["datasets", "statistics", versionId],
  samples: (versionId: string, query: SampleQuery) => ["datasets", "samples", versionId, query],
  definitions: ["datasets", "setup-definitions"],
  /**
   * K 線圖上的 Setup 疊加。放在分析疊加的 prefix 底下：圖表的「重新整理」會一起重新取得，
   * 資料集建好的時候也只需要讓這一段失效。
   */
  setupOverlays: [...ANALYSIS_QUERY_KEYS.overlays, "setups"],
} as const;

/** 有版本還在建置時的輪詢間隔。 */
export const DATASETS_ACTIVE_POLL_INTERVAL_MS = 2_000;

/** 全部結束後每分鐘更新一次，只用來發現其他來源（CLI、其他分頁）建立的版本。 */
export const DATASETS_REFRESH_INTERVAL_MS = 60_000;

/** 取得失敗時改用較短的間隔，後端恢復後畫面會自己跟上。 */
export const DATASETS_RETRY_INTERVAL_MS = 10_000;

/** 內建的 Setup 定義隨程式提供，執行期間不會改變；一小時內不重複查詢。 */
const DEFINITIONS_STALE_TIME_MS = 3_600_000;

const ACTIVE_STATUSES: ReadonlySet<DatasetStatus> = new Set(["pending", "running"]);

/** 清單裡是否還有等待中或建置中的版本。 */
export function hasActiveDatasetBuilds(versions: readonly DatasetVersion[] | undefined): boolean {
  return versions?.some((version) => ACTIVE_STATUSES.has(version.status)) ?? false;
}

/** 下一次更新的間隔：有版本在建置就每 2 秒輪詢，否則每分鐘一次；失敗時用重試的間隔。 */
export function getDatasetsRefetchInterval(
  versions: readonly DatasetVersion[] | undefined,
  hasError: boolean,
): number {
  if (hasError) {
    return DATASETS_RETRY_INTERVAL_MS;
  }
  return hasActiveDatasetBuilds(versions)
    ? DATASETS_ACTIVE_POLL_INTERVAL_MS
    : DATASETS_REFRESH_INTERVAL_MS;
}

/** 訂閱資料集版本清單。不做自動重試：輪詢本身就是重試。 */
export function useDatasetVersions(): UseQueryResult<DatasetVersion[]> {
  return useQuery({
    queryKey: DATASET_QUERY_KEYS.versions,
    queryFn: ({ signal }) => getDatasetVersions(signal),
    refetchInterval: (query) =>
      getDatasetsRefetchInterval(query.state.data, query.state.status === "error"),
    retry: false,
  });
}

/**
 * 單一版本的完整紀錄（配方、資料來源、品質檢查）。建好之後內容不再變動，所以不輪詢；
 * 清單裡的狀態改變時（等待中 → 建置中 → 完成）會以新的 key 重新取得。
 */
export function useDatasetVersion(
  version: Pick<DatasetVersion, "id" | "status">,
): UseQueryResult<DatasetVersionDetail> {
  return useQuery({
    queryKey: DATASET_QUERY_KEYS.version(version),
    queryFn: ({ signal }) => getDatasetVersion(version.id, signal),
    staleTime: Number.POSITIVE_INFINITY,
    retry: false,
  });
}

/**
 * 建好的版本的統計。內容不會再變，所以不重新取得。
 * 只能用在建好的版本：還沒建好時後端回 409，呼叫端不應該掛載用到它的元件。
 */
export function useDatasetStatistics(versionId: string): UseQueryResult<DatasetStatistics> {
  return useQuery({
    queryKey: DATASET_QUERY_KEYS.statistics(versionId),
    queryFn: ({ signal }) => getDatasetStatistics(versionId, signal),
    staleTime: Number.POSITIVE_INFINITY,
    retry: false,
  });
}

/**
 * 建好的版本的一頁樣本。換頁或換篩選條件時，新的一頁回來之前繼續顯示上一頁
 * （`isPlaceholderData` 為 true），表格與分頁不會閃成空白。
 * 與統計相同，只能用在建好的版本。
 */
export function useDatasetSamples(versionId: string, query: SampleQuery): UseQueryResult<SamplePage> {
  return useQuery({
    queryKey: DATASET_QUERY_KEYS.samples(versionId, query),
    queryFn: ({ signal }) => getDatasetSamples(versionId, query, signal),
    placeholderData: keepPreviousData,
    staleTime: Number.POSITIVE_INFINITY,
    retry: false,
  });
}

/** 內建的 Setup 定義，給建置表單與樣本篩選用。 */
export function useSetupDefinitions(): UseQueryResult<SetupDefinition[]> {
  return useQuery({
    queryKey: DATASET_QUERY_KEYS.definitions,
    queryFn: ({ signal }) => getSetupDefinitions(signal),
    staleTime: DEFINITIONS_STALE_TIME_MS,
    retry: false,
  });
}

/** 建置完成後，內容會跟著改變的查詢：K 線圖讀的是「最新建好、包含那個標的的版本」。 */
const QUERIES_CHANGED_BY_BUILD = [DATASET_QUERY_KEYS.setupOverlays] as const;

/** 建置從「進行中」變成「全部結束」時，讓 K 線圖上的 Setup 疊加重新取得。 */
export function useRefreshWhenDatasetBuildSettles(isBuildActive: boolean): void {
  useInvalidateWhenSettled(isBuildActive, QUERIES_CHANGED_BY_BUILD);
}
