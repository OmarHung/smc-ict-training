import { Suspense } from "react";
import type { Metadata } from "next";

import { ObservationPage } from "@/features/observations/ObservationPage";

export const metadata: Metadata = {
  title: "旁觀明細 Observation",
};

/** 編號來自網址，是請求當下才知道的資料，所以必須在 `<Suspense>` 裡面讀取。 */
export default function Page({ params }: PageProps<"/agents/observations/[id]">) {
  return (
    <Suspense
      fallback={
        <p className="text-muted" role="status">
          正在讀取旁觀…
        </p>
      }
    >
      {params.then(({ id }) => (
        <ObservationPage observationId={id} />
      ))}
    </Suspense>
  );
}
