/** 一段文字在畫面上佔的範圍（px）。 */
export interface LabelBox {
  left: number;
  right: number;
  top: number;
  bottom: number;
}

/** 文字之間至少留這麼多空隙，才分得出是兩段字。 */
const LABEL_GAP_PX = 2;

function overlaps(a: LabelBox, b: LabelBox): boolean {
  return (
    a.left < b.right + LABEL_GAP_PX &&
    b.left < a.right + LABEL_GAP_PX &&
    a.top < b.bottom &&
    b.top < a.bottom
  );
}

/** 重疊的文字只留排在前面的一個；`labels` 要先依重要性排好，回傳的順序不變。 */
export function keepReadableLabels<Label extends { box: LabelBox }>(
  labels: readonly Label[],
): Label[] {
  const kept: Label[] = [];
  for (const label of labels) {
    if (!kept.some((other) => overlaps(label.box, other.box))) {
      kept.push(label);
    }
  }
  return kept;
}
