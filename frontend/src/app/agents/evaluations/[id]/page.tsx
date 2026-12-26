import { Suspense } from "react";
import type { Metadata } from "next";

import { EvaluationPage } from "@/features/evaluations/EvaluationPage";

export const metadata: Metadata = {
  title: "評估明細 Evaluation",
};

/** 編號來自網址，是請求當下才知道的資料，所以必須在 `<Suspense>` 裡面讀取。 */
export default function Page({ params }: PageProps<"/agents/evaluations/[id]">) {
  return (
    <Suspense
      fallback={
        <p className="text-muted" role="status">
          正在讀取評估…
        </p>
      }
    >
      {params.then(({ id }) => (
        <EvaluationPage evaluationId={id} />
      ))}
    </Suspense>
  );
}
