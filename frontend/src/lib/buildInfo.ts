import type { HealthReport, SystemInfo } from "@/types/system";

import type { ResourceView } from "./resourceView";

export interface BuildInfo {
  /** 還沒有從後端取得時為 null。 */
  environment: string | null;
  version: string | null;
}

const UNKNOWN_BUILD_INFO: BuildInfo = { environment: null, version: null };

/**
 * 環境名稱與版本在 health 與 system info 兩個 endpoint 都有。
 * 以 system info 為主，取不到時改用 health 的值；兩邊都沒有就是未知，不自行假設。
 */
export function resolveBuildInfo(
  systemInfo: ResourceView<SystemInfo>,
  health: ResourceView<HealthReport>,
): BuildInfo {
  if (systemInfo.kind === "ready") {
    return { environment: systemInfo.data.environment, version: systemInfo.data.version };
  }
  if (health.kind === "ready") {
    return { environment: health.data.environment, version: health.data.version };
  }
  return UNKNOWN_BUILD_INFO;
}
