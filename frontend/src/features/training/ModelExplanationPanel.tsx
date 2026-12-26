import { Card } from "@/components/Card";
import { FactList, type Fact } from "@/components/FactList";
import { EMPTY_VALUE } from "@/lib/format";
import type { Explanation, ModelDetail, TrainingTask } from "@/types/training";

import { DefinitionSection, LossSection } from "./ExplanationSections";
import { FeatureImportanceTable } from "./FeatureImportanceTable";
import { NoData } from "./metricCells";
import { formatOptionalCount } from "./trainingFormat";
import {
  describeClass,
  describeExplanationMethod,
  describeExplanationUnit,
  describeTarget,
} from "./trainingLabels";

const TITLE = "模型解釋 SHAP";

/** 這一段在講什麼。只描述模型的依據，不談因果。 */
const INTRODUCTION =
  "這裡列的是模型的輸出依據哪些特徵。它只描述這個模型怎麼算出分數，不代表這些特徵會造成什麼結果。";

const READING_NOTE =
  "「平均絕對貢獻」越大，模型的輸出越依賴那個特徵；橫條的長度是相對於同一張表裡最大的那一個。「平均貢獻」有正負：正值表示那個特徵平均把分數往上推。「特徵值與貢獻的等級相關」是正的，表示特徵值越大、它把分數推得越高；樣本太少時不計算。";

/** 解釋的是哪一個輸出：分類是某一個類別的分數，Expected R 是某一個目標。 */
function describeOutput(task: TrainingTask, output: string | null): string {
  if (output === null) {
    return EMPTY_VALUE;
  }
  return task === "classification" ? `${describeClass(output)} 的分數` : describeTarget(output);
}

function listFacts(task: TrainingTask, explanation: Explanation): Fact[] {
  const { method, unit, row_count: rowCount, total_rows: totalRows } = explanation;
  return [
    { label: "方法", value: method === null ? EMPTY_VALUE : describeExplanationMethod(method) },
    { label: "解釋的輸出", value: describeOutput(task, explanation.explained_output) },
    { label: "貢獻的單位", value: unit === null ? EMPTY_VALUE : describeExplanationUnit(unit) },
    {
      label: "解釋的樣本（測試集）",
      value: `${formatOptionalCount(rowCount)} / ${formatOptionalCount(totalRows)} 筆`,
    },
  ];
}

/** 後端寫的說明，一項一行，原樣顯示。 */
function Notes({ notes }: { notes: readonly string[] | null }) {
  if (notes === null) {
    return <NoData>模型解釋沒有附上說明（沒有資料）。</NoData>;
  }
  if (notes.length === 0) {
    return null;
  }
  return (
    <ul aria-label="模型解釋的說明" className="flex flex-col gap-1 px-card text-secondary">
      {notes.map((note) => (
        <li className="break-words" key={note}>
          {note}
        </li>
      ))}
    </ul>
  );
}

/** 解釋失敗的模型：說明沒有解釋，並原樣顯示後端記下的原因。 */
function Unavailable({ reason }: { reason: string | null }) {
  return (
    <div className="flex flex-col gap-1 px-card">
      <p className="text-ink">這個模型沒有模型解釋。</p>
      <p className="break-words text-secondary">
        {reason === null ? "後端沒有記錄原因。" : `原因：${reason}`}
      </p>
    </div>
  );
}

type SectionsProps = {
  task: TrainingTask;
  explanation: Explanation;
};

function Sections({ task, explanation }: SectionsProps) {
  return (
    <>
      <div className="px-card">
        <FactList facts={listFacts(task, explanation)} />
      </div>
      <div className="flex min-w-0 flex-col gap-3">
        <h3 className="px-card text-small font-medium text-ink">整體 Overall</h3>
        <p className="px-card text-small text-muted">{READING_NOTE}</p>
        {explanation.features === null ? (
          <NoData>模型解釋沒有整體的特徵貢獻（沒有資料）。</NoData>
        ) : (
          <FeatureImportanceTable features={explanation.features} label="整體的特徵貢獻" />
        )}
      </div>
      <DefinitionSection byDefinition={explanation.by_definition} />
      <LossSection loss={explanation.loss} />
    </>
  );
}

/**
 * 模型解釋（`GET /models/{id}` 的 `explanation`）：整體、依 Setup 定義，以及偏向停損 / 虧損的特徵。
 * 後端附的說明原樣顯示；解釋失敗的模型顯示原因，不填入任何數字。
 */
export function ModelExplanationPanel({ model }: { model: ModelDetail }) {
  const { explanation } = model;

  return (
    <Card title={TITLE}>
      <div className="flex flex-col gap-6 pb-card">
        <p className="px-card text-small text-muted">{INTRODUCTION}</p>
        {explanation.available === false ? (
          <Unavailable reason={explanation.reason} />
        ) : (
          <>
            <Notes notes={explanation.notes} />
            <Sections explanation={explanation} task={model.task} />
          </>
        )}
      </div>
    </Card>
  );
}
