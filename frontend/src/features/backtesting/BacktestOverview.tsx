import { DetailSection } from "@/components/DetailList";
import { FactList } from "@/components/FactList";
import type { BacktestDetail } from "@/types/backtest";

import { WarningList } from "./HonestyNotices";
import { SourceDataSection } from "./SourceDataSection";
import {
  listAccountFacts,
  listAiFilterFacts,
  listExecutionFacts,
  listJobFacts,
  listRiskFacts,
  listVersionFacts,
} from "./specSummary";

type JobProps = {
  job: BacktestDetail;
};

/** 設定裡的 AI 過濾；沒有設定時直接說這個回測只有純規則策略。 */
function AiFilterFacts({ job }: JobProps) {
  const facts = listAiFilterFacts(job.spec, job.results);
  if (facts.length === 0) {
    return <p className="text-muted">沒有設定 AI 過濾：這個回測只有純規則策略。</p>;
  }
  return <FactList facts={facts} />;
}

/** 儲存的設定（含後端補上的預設值）：撮合與成本、帳戶、風險限制、AI 過濾與版本。 */
function SpecSections({ job }: JobProps) {
  const { spec } = job;

  return (
    <DetailSection title="設定 Spec">
      <div className="flex flex-col gap-5">
        <DetailSection heading="h4" title="撮合與交易成本 Execution">
          <FactList facts={listExecutionFacts(spec)} />
        </DetailSection>
        <DetailSection heading="h4" title="帳戶 Account">
          <FactList facts={listAccountFacts(spec)} />
        </DetailSection>
        <DetailSection heading="h4" title="風險限制 Risk">
          <FactList facts={listRiskFacts(spec)} />
        </DetailSection>
        <DetailSection heading="h4" title="AI 過濾 AI filters">
          <AiFilterFacts job={job} />
        </DetailSection>
        <DetailSection heading="h4" title="暖機與版本 Versions">
          <FactList facts={listVersionFacts(spec)} />
        </DetailSection>
      </div>
    </DetailSection>
  );
}

/**
 * 回測明細最上面那張卡片的內容：資料上的提醒、工作本身、設定的摘要，以及實際使用的市場資料。
 * 資料的提醒（資金費率不完整、K 線有缺漏…）放在最前面、一律展開：它說明下面的績效能不能相信。
 */
export function BacktestOverview({ job }: JobProps) {
  return (
    <>
      <div className="flex flex-col gap-6 px-card pb-card">
        <WarningList title="資料的提醒" warnings={job.warnings} />
        <DetailSection title="工作 Job">
          <FactList facts={listJobFacts(job)} />
        </DetailSection>
        <SpecSections job={job} />
      </div>
      <SourceDataSection job={job} />
    </>
  );
}
