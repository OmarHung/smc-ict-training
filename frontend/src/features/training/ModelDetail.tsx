"use client";

import { Card } from "@/components/Card";
import { DetailSection } from "@/components/DetailList";
import { ResourceCard } from "@/components/ResourceCard";
import { useModel } from "@/hooks/useModels";
import { toResourceView } from "@/lib/resourceView";
import type { ModelDetail as ModelDetailData } from "@/types/training";

import { ChallengesCard } from "./ChallengesCard";
import { ModelActivation } from "./ModelActivation";
import { ModelExplanationPanel } from "./ModelExplanationPanel";
import { ModelMetricsPanel } from "./ModelMetricsPanel";
import { ModelPredictionsPanel } from "./ModelPredictionsPanel";
import { ModelProvenance } from "./ModelProvenance";
import { ModelVerdict } from "./ModelVerdict";
import { describeModel } from "./training";

const TITLE = "模型明細 Model";

/** 結論與啟用：這個模型有沒有比基準好、現在是不是使用中、能不能啟用。 */
function Overview({ model }: { model: ModelDetailData }) {
  return (
    <div className="flex flex-col gap-6 px-card pb-card">
      <DetailSection title="結論 Verdict">
        <ModelVerdict model={model} />
      </DetailSection>
      <DetailSection title="啟用 Activation">
        <ModelActivation model={model} />
      </DetailSection>
    </div>
  );
}

/**
 * 一個模型的完整內容：結論與啟用、評估報告、模型解釋、預測，以及它是怎麼訓練出來的。
 * 明細與評估報告各自向後端取得，互不等待；模型解釋、預測與來源要等明細回來才顯示。
 */
export function ModelDetail({ modelId }: { modelId: string }) {
  const query = useModel(modelId);
  const view = toResourceView(query, "keep");
  const model = view.kind === "ready" ? view.data : null;

  return (
    <div className="flex min-w-0 flex-col gap-gutter">
      <ResourceCard
        errorTitle="無法取得模型明細"
        onRetry={() => void query.refetch()}
        title={model === null ? TITLE : `模型明細 ${describeModel(model)}`}
        view={view}
      >
        {(data) =>
          data === null ? (
            <p className="px-card pb-card text-muted" role="status">
              正在讀取模型明細…
            </p>
          ) : (
            <Overview model={data} />
          )
        }
      </ResourceCard>
      <ModelMetricsPanel modelId={modelId} />
      {model !== null && (
        <>
          <ChallengesCard model={model} />
          <ModelExplanationPanel model={model} />
          <ModelPredictionsPanel model={model} />
          <Card title="來源與可追溯性 Provenance">
            <div className="px-card pb-card">
              <ModelProvenance model={model} />
            </div>
          </Card>
        </>
      )}
    </div>
  );
}
