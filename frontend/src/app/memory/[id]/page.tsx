import { Suspense } from "react";
import type { Metadata } from "next";

import { EpisodePage } from "@/features/memory/EpisodePage";

export const metadata: Metadata = {
  title: "案例明細 Episode",
};

/** 編號來自網址，是請求當下才知道的資料，所以必須在 `<Suspense>` 裡面讀取。 */
export default function Page({ params }: PageProps<"/memory/[id]">) {
  return (
    <Suspense
      fallback={
        <p className="text-muted" role="status">
          正在讀取案例…
        </p>
      }
    >
      {params.then(({ id }) => (
        <EpisodePage episodeId={id} />
      ))}
    </Suspense>
  );
}
