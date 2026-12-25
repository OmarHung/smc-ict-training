import type { ResourceView } from "@/lib/resourceView";
import type { HealthReport } from "@/types/system";

/** 總覽頁最上方顯示的檢查時間。 */
export interface Freshness {
  label: string;
  /** ISO 字串（後端的檢查時間）或 epoch 毫秒（瀏覽器上次成功取得的時間）。 */
  at: string | number;
}

/** 狀態為 down 的元件名稱，順序與後端回報的相同。 */
export function listDownComponents(report: HealthReport): string[] {
  return Object.entries(report.components)
    .filter(([, component]) => component.status === "down")
    .map(([name]) => name);
}

/** 一句話的結論：有幾個元件、哪幾個異常。數字都由元件清單算出來。 */
export function summarizeHealth(report: HealthReport): string {
  const total = Object.keys(report.components).length;
  if (total === 0) {
    return "後端沒有回報任何元件。";
  }
  const down = listDownComponents(report);
  if (down.length === 0) {
    return `${total} 個元件全部正常。`;
  }
  return `${total} 個元件中有 ${down.length} 個異常：${down.join("、")}。`;
}

/** 頁面標題下方的說明：載入中、連不上、正常三種情況各有一句。 */
export function describeOverview(view: ResourceView<HealthReport>): string {
  switch (view.kind) {
    case "loading":
      return "正在檢查系統狀態…";
    case "error":
      return "目前連不上後端，無法確認各元件的狀態。";
    case "ready":
      return summarizeHealth(view.data);
  }
}

/** 正常時顯示後端的檢查時間；連不上時顯示上一次成功的時間；都沒有就不顯示。 */
export function resolveFreshness(view: ResourceView<HealthReport>): Freshness | null {
  if (view.kind === "ready") {
    return { label: "檢查時間", at: view.data.timestamp };
  }
  if (view.kind === "error" && view.lastSuccessAt !== null) {
    return { label: "上次成功", at: view.lastSuccessAt };
  }
  return null;
}
