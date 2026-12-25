import { skipToken, useQuery, type UseQueryResult } from "@tanstack/react-query";

import { DATASET_QUERY_KEYS } from "@/hooks/useDatasets";
import { isNotFoundError, toApiError, type ApiError } from "@/services/apiError";
import { getSetups } from "@/services/datasetApi";
import type { Setup, SetupResult, SetupsMeta } from "@/types/dataset";

import { OVERLAY_RESULT_LIMIT, type OverlayWindow } from "./overlayWindow";
import type { OverlaySeries } from "./useAnalysisOverlay";

/** K 線圖上 Setup 圖層的狀態。 */
export type SetupOverlayView =
  /** 圖層沒有開，或還不知道要看哪一組 K 線：不發出請求。 */
  | { kind: "off" }
  | { kind: "loading" }
  /** 沒有任何建好的資料集包含這個標的；`message` 是後端的說明。這不是故障。 */
  | { kind: "missing"; message: string }
  | { kind: "error"; error: ApiError }
  | {
      kind: "ready";
      /** 這些 Setup 來自哪一個資料集版本，以及有沒有被筆數上限截斷。 */
      meta: SetupsMeta;
      /** 由舊到新。 */
      setups: readonly Setup[];
    };

const OFF: SetupOverlayView = { kind: "off" };

/** 圖上只畫有效的 Setup；被拒絕或排除的沒有交易計畫可以檢視。 */
const SHOWN_STATUS = "valid";

/** 後端在 `details.reason` 說明 404 的原因：沒有任何建好的資料集包含這個標的。 */
const NO_DATASET_REASON = "NO_COMPLETED_DATASET";

/**
 * 「最新建好、包含這個標的的資料集版本」在這段時間內不重複查詢；
 * 資料集建好或按重新整理時會被設成失效。
 */
const SETUPS_STALE_TIME_MS = 60_000;

/** 一次查詢的結果，連同它是替哪一組 K 線查的。 */
interface LoadedSetups extends SetupResult {
  series: OverlaySeries;
}

/**
 * 後端明確表示「沒有任何建好的資料集包含這個標的」。
 * 只看 404 不夠：標的本身不存在也是 404，那是錯誤，不是「還沒有資料集」。
 */
export function isNoDatasetError(error: ApiError): boolean {
  const { details } = error;
  return (
    isNotFoundError(error) &&
    typeof details === "object" &&
    details !== null &&
    "reason" in details &&
    details.reason === NO_DATASET_REASON
  );
}

function isSameSeries(a: OverlaySeries, b: OverlaySeries): boolean {
  return a.exchange === b.exchange && a.symbol === b.symbol && a.timeframe === b.timeframe;
}

async function loadSetups(
  series: OverlaySeries,
  window: OverlayWindow,
  signal: AbortSignal,
): Promise<LoadedSetups> {
  const result = await getSetups(
    {
      exchange: series.exchange,
      symbol: series.symbol,
      timeframe: series.timeframe,
      status: SHOWN_STATUS,
      start: window.start,
      end: window.end,
      limit: OVERLAY_RESULT_LIMIT,
    },
    signal,
  );
  return { ...result, series };
}

/**
 * 重新整理失敗時不沿用先前的內容：圖層宣稱的是「最新建好的資料集版本」，
 * 不能把可能已經過時的 Setup 當成現況畫在圖上。
 */
function toSetupView(query: UseQueryResult<LoadedSetups>): SetupOverlayView {
  if (query.error !== null) {
    const error = toApiError(query.error);
    return isNoDatasetError(error) ? { kind: "missing", message: error.message } : { kind: "error", error };
  }
  if (query.data === undefined) {
    return { kind: "loading" };
  }
  return { kind: "ready", meta: query.data.meta, setups: query.data.data };
}

/**
 * K 線圖上的 Setup：最新建好、包含這個標的的資料集版本裡，這個時間框架的有效 Setup，
 * 範圍只限已經載入的 K 線（成立時間落在視窗內）。
 * 不自動重試：沒有資料集時後端回 404，重試不會有不同的結果。
 * 視窗因為載入更早的 K 線而變大時，新的結果回來之前繼續用同一組 K 線的舊結果，圖上不會閃一下；
 * 換了標的或時間框架則不沿用。
 *
 * @param series 還不知道要看哪一組 K 線時傳 null
 * @param window 已經載入的 K 線範圍；還沒有 K 線時傳 null
 * @param isEnabled Setup 圖層有沒有開；沒有開就不發出請求
 */
export function useSetupOverlay(
  series: OverlaySeries | null,
  window: OverlayWindow | null,
  isEnabled: boolean,
): SetupOverlayView {
  const target = isEnabled && series !== null && window !== null ? { series, window } : null;
  const query = useQuery({
    queryKey: [
      ...DATASET_QUERY_KEYS.setupOverlays,
      series?.exchange,
      series?.symbol,
      series?.timeframe,
      window?.start,
      window?.end,
    ],
    queryFn:
      target === null ? skipToken : ({ signal }) => loadSetups(target.series, target.window, signal),
    placeholderData: (previous) =>
      previous !== undefined && target !== null && isSameSeries(previous.series, target.series)
        ? previous
        : undefined,
    staleTime: SETUPS_STALE_TIME_MS,
    retry: false,
  });

  return target === null ? OFF : toSetupView(query);
}
