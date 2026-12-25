import { useId } from "react";

import { DetailSection } from "@/components/DetailList";
import { FactList, type Fact } from "@/components/FactList";
import { formatDecimal } from "@/lib/format";
import {
  listConditionFacts,
  listConditionStates,
  listContextFacts,
  listFeatureFacts,
  listHindsightFacts,
  listPlanFacts,
  listTimingFacts,
} from "@/lib/setupFacts";
import type { Sample } from "@/types/dataset";

type FactsProps = {
  facts: readonly Fact[];
  /** 清單是空的時候的說明。 */
  emptyNote: string;
};

function Facts({ facts, emptyNote }: FactsProps) {
  if (facts.length === 0) {
    return <p className="text-small text-muted">{emptyNote}</p>;
  }
  return <FactList facts={facts} />;
}

/** Setup 成立當下就已經知道的內容：交易計畫、背景、條件與特徵。 */
function KnownAtDetection({ sample }: { sample: Sample }) {
  const headingId = useId();
  const plan = [...listTimingFacts(sample), ...listPlanFacts(sample, formatDecimal)];
  const context = [...listContextFacts(sample), ...listConditionFacts(sample)];

  return (
    <section aria-labelledby={headingId} className="flex flex-col gap-4">
      <h3 className="font-medium text-ink" id={headingId}>
        成立當下已知
      </h3>
      <DetailSection heading="h4" title="交易計畫 Plan">
        <FactList facts={plan} />
      </DetailSection>
      <DetailSection heading="h4" title="背景 Context">
        <FactList facts={context} />
      </DetailSection>
      <DetailSection heading="h4" title="條件 Conditions">
        <Facts emptyNote="這筆樣本沒有條件的紀錄。" facts={listConditionStates(sample)} />
      </DetailSection>
      <DetailSection
        heading="h4"
        title={`特徵 Features（feature_version ${sample.feature_version}）`}
      >
        <Facts emptyNote="這筆樣本沒有特徵。" facts={listFeatureFacts(sample)} />
      </DetailSection>
    </section>
  );
}

/**
 * 成立之後才發生的結果：標籤，以及 Setup 的失效。
 * 與成立當下已知的內容分開，並用琥珀色的邊線與說明標示，避免被誤當成特徵。
 */
function Hindsight({ sample }: { sample: Sample }) {
  const headingId = useId();

  return (
    <section
      aria-labelledby={headingId}
      className="flex flex-col gap-3 border-l-2 border-warning pl-4"
    >
      <h3 className="font-medium text-warning" id={headingId}>
        成立之後才發生的結果（事後資訊）
      </h3>
      <p className="text-small text-secondary">
        這些都是 Setup 成立之後才發生的事，只能當作訓練目標或事後檢視，不能當作特徵。
      </p>
      <Facts emptyNote="這筆樣本沒有標籤。" facts={listHindsightFacts(sample, formatDecimal)} />
    </section>
  );
}

type SampleDetailProps = {
  sample: Sample;
  /** 給展開按鈕的 `aria-controls` 用。 */
  id: string;
};

/** 一筆樣本的明細：成立當下已知的內容，以及另外標示的事後結果。 */
export function SampleDetail({ sample, id }: SampleDetailProps) {
  return (
    <section
      aria-label={`樣本 ${sample.setup_id} 的明細`}
      className="flex flex-col gap-5 rounded-chip bg-ground p-4"
      id={id}
    >
      <KnownAtDetection sample={sample} />
      <Hindsight sample={sample} />
    </section>
  );
}
