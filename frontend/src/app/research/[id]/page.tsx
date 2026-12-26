import { Suspense } from "react";
import type { Metadata } from "next";

import { ExperimentPage } from "@/features/research/ExperimentPage";

export const metadata: Metadata = {
  title: "實驗明細 Experiment",
};

/** 編號來自網址，是請求當下才知道的資料，所以必須在 `<Suspense>` 裡面讀取。 */
export default function Page({ params }: PageProps<"/research/[id]">) {
  return (
    <Suspense
      fallback={
        <p className="text-muted" role="status">
          正在讀取實驗…
        </p>
      }
    >
      {params.then(({ id }) => (
        <ExperimentPage experimentId={id} />
      ))}
    </Suspense>
  );
}
