import { StatusBadge } from "@/components/StatusBadge";
import { AlertIcon } from "@/components/icons";
import type { ModelDetail } from "@/types/training";

import { describeBaselineVerdict } from "./training";

type TextListProps = {
  label: string;
  items: readonly string[];
};

/** 後端寫好的文字，一項一行，原樣顯示。 */
function TextList({ label, items }: TextListProps) {
  return (
    <ul aria-label={label} className="flex flex-col gap-1">
      {items.map((item) => (
        <li className="break-words" key={item}>
          {item}
        </li>
      ))}
    </ul>
  );
}

/** 評估報告的警告（例如測試集太少）：放在結論正下方，用琥珀色的區塊標出來。 */
function Warnings({ warnings }: { warnings: readonly string[] | null }) {
  if (warnings === null) {
    return <p className="text-muted">評估報告沒有警告的欄位（沒有資料）。</p>;
  }
  if (warnings.length === 0) {
    return <p className="text-small text-muted">評估報告沒有警告。</p>;
  }
  return (
    <div className="flex items-start gap-2 rounded-chip bg-warning-bg px-3 py-2 text-warning">
      <AlertIcon className="mt-0.5 flex-none" />
      <div className="flex min-w-0 flex-col gap-1">
        <p className="font-medium">警告</p>
        <TextList items={warnings} label="評估報告的警告" />
      </div>
    </div>
  );
}

/**
 * 模型與基準比較的結論、評估報告的警告與說明。結論的文字、警告與說明都是後端寫的，原樣顯示；
 * 沒有比基準好的模型直接標示「沒有比基準好」，不用綠色。
 */
export function ModelVerdict({ model }: { model: ModelDetail }) {
  const { warnings, notes } = model.report;

  return (
    <div className="flex min-w-0 flex-col gap-3">
      <div className="flex flex-wrap items-baseline gap-x-3 gap-y-2">
        <StatusBadge {...describeBaselineVerdict(model)} />
        <p className="min-w-0 break-words text-ink">{model.summary}</p>
      </div>
      <Warnings warnings={warnings} />
      {notes === null ? (
        <p className="text-muted">評估報告沒有說明的欄位（沒有資料）。</p>
      ) : (
        notes.length > 0 && (
          <div className="text-small text-secondary">
            <TextList items={notes} label="評估報告的說明" />
          </div>
        )
      )}
    </div>
  );
}
