import type { OverlayItem } from "./overlayItems";
import type { StructureBreak } from "@/types/analysis";

/**
 * 型態原理檢驗的結論（`docs/concepts/PATTERN_VALIDATION.md` 第二輪，BTC 與 ETH）。
 * 這裡只決定畫面怎麼標示，不影響偵測；重新檢驗之後要一起更新。
 */
export type EvidenceLevel = "supported" | "faded" | "unproven";

export const EVIDENCE_TEXT: Record<EvidenceLevel, string> = {
  supported: "高可信度：1H、4H 的歷史檢驗優於隨機（2025 年之後較弱）",
  faded: "通過歷史檢驗，但 2025 年之後不明顯",
  unproven: "未證實：檢驗沒有發現優於隨機，或這個時間框架還沒有證據",
};

const MS_PER_HOUR = 3_600_000;
const SUPPORTED_BOS_HOURS: readonly number[] = [1, 4];
const FADED_MSS_HOURS = 1;

/** 突破在那根 K 線收盤時確認，所以兩個時間的差就是時間框架。 */
function timeframeHours(structureBreak: StructureBreak): number {
  return (
    (Date.parse(structureBreak.confirmed_at) - Date.parse(structureBreak.candle_time)) / MS_PER_HOUR
  );
}

export function breakEvidence(structureBreak: StructureBreak): EvidenceLevel {
  const { kind, scope, with_displacement: withDisplacement, after_sweep: afterSweep } = structureBreak;
  const hours = timeframeHours(structureBreak);
  if (kind === "bos" && scope === "external" && withDisplacement && SUPPORTED_BOS_HOURS.includes(hours)) {
    return "supported";
  }
  return kind === "mss" && afterSweep && hours === FADED_MSS_HOURS ? "faded" : "unproven";
}

/** 只有「預測後續走勢」的型態才有檢驗結論；Swing、價位、時段等是描述，回傳 null。 */
export function itemEvidence(item: OverlayItem): EvidenceLevel | null {
  if (item.kind === "break") {
    return breakEvidence(item.structureBreak);
  }
  return item.kind === "zone" ? "unproven" : null;
}
