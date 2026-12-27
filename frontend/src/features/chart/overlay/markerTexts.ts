import type { OverlayMarker } from "./overlayDrawing";

/** 等寬字型裡一個字大約是字級的幾倍寬；★、☆ 是全形。 */
const CHARACTER_WIDTH = 0.6;
const WIDE_CHARACTER_WIDTH = 1;
const WIDE_CHARACTERS = /[★☆]/;
const TEXT_GAP_PX = 4;

function estimateWidth(text: string, fontSize: number): number {
  const widths = [...text].map((character) =>
    WIDE_CHARACTERS.test(character) ? WIDE_CHARACTER_WIDTH : CHARACTER_WIDTH,
  );
  return widths.reduce((total, width) => total + width, 0) * fontSize;
}

/** 重要的在前；一樣重要時，新的在前。 */
function byImportance(a: OverlayMarker, b: OverlayMarker): number {
  return b.textPriority - a.textPriority || b.time - a.time;
}

/**
 * 相鄰的記號文字會疊在一起時只留重要的那一個，其他的只剩圖形（點選仍然看得到明細）。
 * 只比較左右距離：同一側、相鄰 K 線的高度通常差不多。同一根 K 線上的記號，圖表會自己上下排開，不用比。
 *
 * @param xOfTime 某一根 K 線的 x 座標；圖表還算不出來時為 null，文字先照原樣保留
 */
export function thinMarkerTexts(
  markers: readonly OverlayMarker[],
  xOfTime: (time: number) => number | null,
  fontSize: number,
): OverlayMarker[] {
  const kept: { marker: OverlayMarker; x: number; halfWidth: number }[] = [];
  const hidden = new Set<OverlayMarker>();
  for (const marker of [...markers].sort(byImportance)) {
    const x = xOfTime(marker.time);
    if (x === null) {
      continue;
    }
    const halfWidth = estimateWidth(marker.text, fontSize) / 2;
    const isCrowded = kept.some(
      (other) =>
        other.marker.position === marker.position &&
        other.marker.time !== marker.time &&
        Math.abs(other.x - x) < other.halfWidth + halfWidth + TEXT_GAP_PX,
    );
    if (isCrowded) {
      hidden.add(marker);
    } else {
      kept.push({ marker, x, halfWidth });
    }
  }
  return markers.map((marker) => (hidden.has(marker) ? { ...marker, text: "" } : marker));
}
