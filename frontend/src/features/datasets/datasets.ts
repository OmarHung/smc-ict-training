import { hasActiveDatasetBuilds } from "@/hooks/useDatasets";
import { formatCount } from "@/lib/format";
import type { ResourceView } from "@/lib/resourceView";
import type { DatasetVersion, SourceData, SourceSeries } from "@/types/dataset";

type VersionStatus = Pick<DatasetVersion, "status">;

/**
 * 版本是否已經建好。筆數、品質、雜湊、統計與樣本都只在建好之後才存在：
 * 還沒建好的版本不可以把 0 當成「0 筆」來顯示，也不可以去讀統計與樣本（後端會回 409）。
 */
export function isDatasetBuilt(version: VersionStatus): boolean {
  return version.status === "succeeded";
}

/**
 * 這個版本在畫面上是否提供重新執行：所有還沒建好的版本。
 * 失敗的會回到等待中重新建置；等待中 / 執行中的後端只是重新派送，用在 worker 異常、工作卡住的時候。
 */
export function canRetryDataset(version: VersionStatus): boolean {
  return !isDatasetBuilt(version);
}

/** 重新執行按鈕上的文字：平常的，以及請求還在路上時的。 */
export interface RetryActionLabels {
  idle: string;
  busy: string;
}

/** 按鈕的名稱照後端實際會做的事：失敗的版本是重新執行，等待中 / 執行中的只是重新派送。 */
export function describeRetryAction(version: VersionStatus): RetryActionLabels {
  return version.status === "failed"
    ? { idle: "重新執行", busy: "重新執行中…" }
    : { idle: "重新派送", busy: "重新派送中…" };
}

/** 版本在畫面上的名稱：資料集名稱加上第幾版，例如 `btc-eth-2026 v2`。 */
export function describeVersion(version: Pick<DatasetVersion, "name" | "version">): string {
  return `${version.name} v${version.version}`;
}

function countActiveBuilds(versions: readonly DatasetVersion[]): number {
  return versions.filter((version) => hasActiveDatasetBuilds([version])).length;
}

/** 頁面標題下方的說明：載入中、取得失敗、有資料三種情況各有一句，數字由清單本身算出來。 */
export function describeDatasets(view: ResourceView<readonly DatasetVersion[]>): string {
  if (view.kind === "loading") {
    return "正在讀取資料集…";
  }
  if (view.kind === "error") {
    return "目前無法取得資料集。";
  }
  if (view.data.length === 0) {
    return "還沒有任何資料集。";
  }
  const activeCount = countActiveBuilds(view.data);
  const progress = activeCount === 0 ? "" : `，其中 ${formatCount(activeCount)} 個建置中`;
  return `最近 ${formatCount(view.data.length)} 個版本${progress}。`;
}

/** 建置實際讀到的一組 K 線：哪個標的、哪個時間框架。 */
export interface SourceSeriesRow {
  key: string;
  symbol: string;
  timeframe: string;
  series: SourceSeries;
}

/** 把「標的 → 時間框架 → K 線」攤平成一列一組，順序照後端回傳的。 */
export function listSourceSeries(source: SourceData): SourceSeriesRow[] {
  return Object.entries(source.symbols).flatMap(([symbol, { series }]) =>
    Object.entries(series).map(([timeframe, item]) => ({
      key: `${symbol}:${timeframe}`,
      symbol,
      timeframe,
      series: item,
    })),
  );
}

/** 一個標的讀到的資金費率。 */
export interface SourceFundingRow {
  symbol: string;
  funding: SourceData["symbols"][string]["funding_rates"];
}

export function listSourceFunding(source: SourceData): SourceFundingRow[] {
  return Object.entries(source.symbols).map(([symbol, { funding_rates }]) => ({
    symbol,
    funding: funding_rates,
  }));
}
