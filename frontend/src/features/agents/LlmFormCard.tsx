import type { ReactNode } from "react";

import { Card } from "@/components/Card";
import type { ResourceView } from "@/lib/resourceView";
import type { AgentOptions } from "@/types/agents";

import { describeLlmCost } from "./LlmNotice";

type LlmFormCardProps = {
  title: string;
  view: ResourceView<AgentOptions>;
  className?: string;
  children: (options: AgentOptions) => ReactNode;
};

/** 會呼叫 LLM 的表單：確認了目前的 LLM、而且有啟用，才顯示欄位。 */
export function LlmFormCard({ title, view, className, children }: LlmFormCardProps) {
  if (view.kind === "ready" && view.data.is_enabled) {
    return (
      <Card className={className} title={title}>
        <form
          className="flex flex-col gap-5 px-card pb-card"
          noValidate
          onSubmit={(event) => event.preventDefault()}
        >
          {children(view.data)}
        </form>
      </Card>
    );
  }
  const note = {
    loading: "正在確認啟用的是哪一個 LLM…",
    error: "還不知道目前啟用的是哪一個 LLM，先不能建立。",
    ready: view.kind === "ready" ? describeLlmCost(view.data) : "",
  }[view.kind];
  return (
    <Card className={className} isBusy={view.kind === "loading"} title={title}>
      <p className="px-card pb-card text-muted" role="status">
        {note}
      </p>
    </Card>
  );
}
