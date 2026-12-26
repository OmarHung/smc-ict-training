import { Suspense } from "react";
import type { Metadata } from "next";

import { KnowledgeSourcePage } from "@/features/knowledge/KnowledgeSourcePage";

export const metadata: Metadata = {
  title: "知識來源 Knowledge Source",
};

/** 編號來自網址，是請求當下才知道的資料，所以必須在 `<Suspense>` 裡面讀取。 */
export default function Page({ params }: PageProps<"/knowledge/[id]">) {
  return (
    <Suspense
      fallback={
        <p className="text-muted" role="status">
          正在讀取來源…
        </p>
      }
    >
      {params.then(({ id }) => (
        <KnowledgeSourcePage sourceId={id} />
      ))}
    </Suspense>
  );
}
