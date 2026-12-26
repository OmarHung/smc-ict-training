import { DetailSection } from "@/components/DetailList";
import { FactList, type Fact } from "@/components/FactList";
import { EMPTY_VALUE, formatDecimal } from "@/lib/format";
import { describeSplit } from "@/lib/setupLabels";
import type { Contribution, Prediction, TrainingTask } from "@/types/training";

import type { ProbabilitySuffixes } from "./predictionColumns";
import type { TpCalibration } from "./predictionQuery";
import { formatMetric, formatProbability, formatSignedMetric } from "./trainingFormat";
import { describeExplanationUnit } from "./trainingLabels";

/** 只有這一段的樣本才有各特徵的貢獻。 */
const EXPLAINED_SPLIT = "test";

const CELL = "py-1.5 pr-6 align-baseline";
const HEADER_CELL = `${CELL} text-left font-normal`;

function listFacts(
  prediction: Prediction,
  task: TrainingTask,
  { suffix, tpSuffix }: ProbabilitySuffixes,
): Fact[] {
  const shared: Fact[] = [
    { label: "Setup 編號", value: prediction.setup_id },
    { label: "切分", value: describeSplit(prediction.split) },
  ];
  if (task !== "classification") {
    return [
      ...shared,
      {
        label: "排序分數 setup_score（預期的淨 R）",
        value: formatMetric(prediction.setup_score),
      },
    ];
  }
  // 分類模型的排序分數就是表格裡的停利機率：用同一個單位、同一個校準註記
  return [
    ...shared,
    {
      label: `排序分數 setup_score：停利機率${tpSuffix}`,
      value: formatProbability(prediction.setup_score),
    },
    {
      label: `風險分數 risk_score：停損機率${suffix}`,
      value: formatProbability(prediction.risk_score),
    },
    {
      label: "確定程度 confidence（1 − 正規化的熵）",
      value: formatMetric(prediction.confidence),
    },
  ];
}

/**
 * 貢獻的正負號代表什麼。SHAP 解釋的是**校準之前**的模型輸出，畫面上的停利機率卻可能是校準後的；
 * 校準把排序反過來時，正的貢獻會讓畫面上的機率變低，不說清楚會被讀反。
 */
function describeContributionSign(task: TrainingTask, tpCalibration: TpCalibration): string {
  if (task !== "classification") {
    return "正值表示那個特徵把這一筆的預測值往上推。";
  }
  if (tpCalibration === "raw") {
    return "正值表示那個特徵把這一筆的分數往上推。";
  }
  const beforeCalibration = "貢獻解釋的是校準之前的模型輸出：正值表示那個特徵把校準前的分數往上推。";
  return tpCalibration === "inverted"
    ? `${beforeCalibration}這個模型停利類別的校準斜率是負的，所以正的貢獻反而讓上面的停利機率（校準後）變低。`
    : beforeCalibration;
}

/** 這筆樣本為什麼沒有貢獻：不是測試集的本來就沒有，測試集的則是沒有被解釋到。 */
function describeMissingContributions(prediction: Prediction): string {
  return prediction.split === EXPLAINED_SPLIT
    ? "這筆測試集的樣本沒有各特徵的貢獻：後端沒有解釋到這一筆。"
    : `只有測試集的樣本才有各特徵的貢獻；這一筆屬於${describeSplit(prediction.split)}。`;
}

type ContributionTableProps = {
  contributions: readonly Contribution[];
  /** 貢獻的單位（模型解釋的 `unit`）；不知道時是 null。 */
  unit: string | null;
  /** 貢獻的正負號代表什麼（見 `describeContributionSign`）。 */
  signNote: string;
};

function ContributionTable({ contributions, unit, signNote }: ContributionTableProps) {
  return (
    <>
      <p className="text-small text-muted">
        只列出這一筆貢獻絕對值最大的幾個特徵
        {unit === null ? "" : `，單位是${describeExplanationUnit(unit)}`}
        。{signNote}這是模型的依據，不是結果的原因。
      </p>
      <table aria-label="各特徵的貢獻" className="w-fit border-collapse">
        <thead>
          <tr className="text-small text-muted">
            <th className={HEADER_CELL} scope="col">
              特徵
            </th>
            <th className={`${HEADER_CELL} text-right`} scope="col">
              特徵值
            </th>
            <th className={`${HEADER_CELL} text-right`} scope="col">
              貢獻
            </th>
          </tr>
        </thead>
        <tbody>
          {contributions.map((item) => (
            <tr className="border-t border-rule" key={item.feature}>
              <td className={`${CELL} figure text-ink`}>{item.feature}</td>
              <td className={`${CELL} figure text-right text-secondary`}>
                {item.value === null ? `${EMPTY_VALUE}（缺值）` : formatDecimal(item.value)}
              </td>
              <td className={`${CELL} figure text-right text-ink`}>
                {formatSignedMetric(item.contribution)}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </>
  );
}

type PredictionDetailProps = {
  id: string;
  prediction: Prediction;
  task: TrainingTask;
  unit: string | null;
  /** 停利機率與模型原始輸出之間的關係（分類模型才有意義）。 */
  tpCalibration: TpCalibration;
  /** 機率的校準註記（「（校準後）」或「（未校準）」；不知道時是空字串）。 */
  suffixes: ProbabilitySuffixes;
};

/** 一筆預測展開之後的內容：分數，以及（測試集才有的）各特徵的貢獻。 */
export function PredictionDetail({
  id,
  prediction,
  task,
  unit,
  tpCalibration,
  suffixes,
}: PredictionDetailProps) {
  const { contributions } = prediction;

  return (
    <div className="flex flex-col gap-4 rounded-chip bg-ground p-4" id={id}>
      <DetailSection heading="h4" title="這筆預測">
        <FactList facts={listFacts(prediction, task, suffixes)} />
      </DetailSection>
      <DetailSection heading="h4" title="各特徵的貢獻 SHAP">
        {contributions === null ? (
          <p className="text-muted">{describeMissingContributions(prediction)}</p>
        ) : contributions.length === 0 ? (
          <p className="text-muted">後端沒有回報這一筆的任何貢獻。</p>
        ) : (
          <ContributionTable
            contributions={contributions}
            signNote={describeContributionSign(task, tpCalibration)}
            unit={unit}
          />
        )}
      </DetailSection>
    </div>
  );
}
