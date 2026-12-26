import { DetailSection } from "@/components/DetailList";
import { FactList, type Fact } from "@/components/FactList";
import { EMPTY_VALUE } from "@/lib/format";
import { describeSplit } from "@/lib/setupLabels";
import type { BootstrapInterval, Selection } from "@/types/training";

import {
  formatOptionalCount,
  formatOptionalR,
  formatProbability,
  formatSignedMetric,
} from "./trainingFormat";
import { describeSelectionScore } from "./trainingLabels";

const TITLE = "依分數排序的結果 Selection";

/** 這一段是什麼、不是什麼。 */
const SCOPE_NOTE =
  "把這一段資料的 Setup 依模型的分數由高到低排序，取最前面的一部分，看它們事後實際的淨 R。這是事後的統計：每個 Setup 獨立計算，沒有部位管理與資金限制，不是回測，也不代表未來的結果。";

/** 以 R 為單位的平均與信賴區間。 */
function formatRInterval(interval: BootstrapInterval | null): string {
  if (interval === null || interval.mean === null || interval.low === null || interval.high === null) {
    return EMPTY_VALUE;
  }
  return `${formatOptionalR(interval.mean)}（${formatOptionalR(interval.low)} ～ ${formatOptionalR(interval.high)}）`;
}

function listSelectionFacts(selection: Selection): Fact[] {
  const { score, split } = selection;
  return [
    { label: "排序用的分數", value: score === null ? EMPTY_VALUE : describeSelectionScore(score) },
    { label: "評估的切分", value: split === null ? EMPTY_VALUE : describeSplit(split) },
    { label: "全部的樣本數", value: formatOptionalCount(selection.count) },
    { label: "全部的平均淨 R", value: formatOptionalR(selection.mean_r) },
    {
      label: "分數與實際淨 R 的等級相關 Spearman",
      value: formatSignedMetric(selection.score_spearman),
    },
    { label: "取分數最高的比例", value: formatProbability(selection.top_share) },
    { label: "取出的樣本數", value: formatOptionalCount(selection.selected_count) },
    { label: "取出的平均淨 R（95% 區間）", value: formatRInterval(selection.selected) },
    { label: "與全部的差距（95% 區間）", value: formatRInterval(selection.lift) },
  ];
}

/** 差距的結論，照後端的判定：區間的下限大於 0 才算有差別。 */
function LiftVerdict({ lift }: { lift: BootstrapInterval | null }) {
  if (lift === null || lift.is_positive === null) {
    return null;
  }
  if (lift.is_positive) {
    return (
      <p className="text-secondary">
        差距的區間下限大於 0：在這段資料上，分數高的 Setup 事後的平均淨 R 比全部的高。這不代表可以獲利。
      </p>
    );
  }
  if (lift.high !== null && lift.high < 0) {
    return (
      <p className="text-negative">
        差距的區間整個小於 0：在這段資料上，分數高的 Setup 事後的平均淨 R 反而比全部的低，這個分數的排序方向是反的。
      </p>
    );
  }
  return (
    <p className="text-warning">
      差距的區間沒有整個大於 0：沒有證據顯示分數高的 Setup 事後的結果比較好。
    </p>
  );
}

/** 依模型的分數挑出前一部分的 Setup，它們事後實際的淨 R。沒有評估時原樣顯示後端說明的原因。 */
export function SelectionSection({ selection }: { selection: Selection | null }) {
  if (selection === null) {
    return (
      <DetailSection className="px-card" title={TITLE}>
        <p className="text-muted">評估報告沒有依分數排序的結果（沒有資料）。</p>
      </DetailSection>
    );
  }
  return (
    <DetailSection className="px-card" title={TITLE}>
      <p className="text-small text-muted">{SCOPE_NOTE}</p>
      <FactList facts={listSelectionFacts(selection)} />
      {selection.note !== null && <p className="text-warning">{selection.note}</p>}
      <LiftVerdict lift={selection.lift} />
    </DetailSection>
  );
}
