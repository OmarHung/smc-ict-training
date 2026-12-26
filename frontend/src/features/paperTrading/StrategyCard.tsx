import Link from "next/link";

import { Card } from "@/components/Card";
import { DetailSection } from "@/components/DetailList";
import { FactList } from "@/components/FactList";
import { LINK_CLASSES } from "@/components/linkClasses";
import { OBSERVATIONS_HREF } from "@/features/agents/routes";
import {
  listAccountFacts,
  listExecutionFacts,
  listRiskFacts,
} from "@/features/backtesting/specSummary";
import type { PaperSessionDetail } from "@/types/paperTrading";

import { UngatedModelNotice } from "./PaperNotices";
import { rewordLabels } from "./paperWording";
import { listModelFacts, listStrategyFacts, listUnknownModelFacts } from "./strategyFacts";

type DetailProps = {
  detail: PaperSessionDetail;
};

/** 過濾 Setup 的模型。純規則策略沒有模型；模型沒有通過啟用門檻時明確標示。 */
function ModelSection({ detail }: DetailProps) {
  const { model, strategy } = detail;

  if (model !== null) {
    return (
      <DetailSection title="使用中的模型 Active Model">
        <UngatedModelNotice model={model} />
        <FactList facts={listModelFacts(model, strategy.threshold)} />
      </DetailSection>
    );
  }
  if (strategy.model_id !== null) {
    return (
      <DetailSection title="使用中的模型 Active Model">
        <p className="text-small text-warning" role="note">
          這個策略指定了模型，但後端沒有回報模型的內容：不知道它有沒有通過啟用門檻。
        </p>
        <FactList facts={listUnknownModelFacts(strategy)} />
      </DetailSection>
    );
  }
  return (
    <DetailSection title="使用中的模型 Active Model">
      <p className="text-secondary">純規則策略：沒有使用模型過濾 Setup。</p>
    </DetailSection>
  );
}

/**
 * 使用中的策略與模型：策略的名稱、版本、設定指紋與各模組版本，模型的名稱、版本、門檻與是否通過啟用門檻，
 * 以及這個帳戶實際使用的設定（Setup 定義、撮合與成本、帳戶、風險限制）。
 */
export function StrategyCard({ detail }: DetailProps) {
  return (
    <Card title="使用中的策略與模型 Strategy & Model">
      <div className="flex flex-col gap-5 px-card pb-card">
        <DetailSection title="使用中的策略 Active Strategy">
          <FactList facts={listStrategyFacts(detail.strategy)} />
        </DetailSection>
        <ModelSection detail={detail} />
        <DetailSection title="LLM 旁觀 Observations">
          <p className="text-secondary">
            可以請 LLM 在旁邊判斷這個帳戶的每個 Setup，不影響下單。到{" "}
            <Link className={LINK_CLASSES} href={OBSERVATIONS_HREF}>
              旁觀
            </Link>{" "}
            查看或開始。
          </p>
        </DetailSection>
        <DetailSection title="撮合與交易成本 Execution & Costs">
          <FactList facts={rewordLabels(listExecutionFacts(detail.spec))} />
        </DetailSection>
        <DetailSection title="帳戶設定 Account">
          <FactList facts={rewordLabels(listAccountFacts(detail.spec))} />
        </DetailSection>
        <DetailSection title="風險限制 Risk Limits">
          <FactList facts={rewordLabels(listRiskFacts(detail.spec))} />
        </DetailSection>
      </div>
    </Card>
  );
}
