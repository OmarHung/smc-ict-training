import { Suspense } from "react";
import type { Metadata } from "next";

import { AgentRunPage } from "@/features/agents/AgentRunPage";

export const metadata: Metadata = {
  title: "LLM 判斷紀錄 Agent Run",
};

/** 編號來自網址，是請求當下才知道的資料，所以必須在 `<Suspense>` 裡面讀取。 */
export default function Page({ params }: PageProps<"/agents/runs/[id]">) {
  return (
    <Suspense
      fallback={
        <p className="text-muted" role="status">
          正在讀取紀錄…
        </p>
      }
    >
      {params.then(({ id }) => (
        <AgentRunPage runId={id} />
      ))}
    </Suspense>
  );
}
