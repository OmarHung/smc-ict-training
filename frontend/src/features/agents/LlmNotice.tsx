import { Card } from "@/components/Card";
import { ErrorState } from "@/components/ErrorState";
import { FactList } from "@/components/FactList";
import { StatusBadge } from "@/components/StatusBadge";
import { EMPTY_VALUE, formatUtcMinute } from "@/lib/format";
import type { ResourceView } from "@/lib/resourceView";
import type { AgentOptions } from "@/types/agents";

/** 目前的 LLM 會不會花 API 費用。 */
export function describeLlmCost(options: AgentOptions): string {
  if (!options.is_enabled) {
    return "目前沒有啟用 LLM，不能執行。要在伺服器的 .env 設定 LLM_PROVIDER。";
  }
  if (options.is_simulated) {
    return "目前是離線 provider（寫死的規則），不是 LLM：不會產生費用，結果也不能當作 LLM 能力的證據。";
  }
  if (options.provider === "ollama") {
    return `會用本機 Ollama 執行 ${options.model ?? "模型"}，不會產生 API 費用。`;
  }
  return `會呼叫 ${options.provider} 的 ${options.model ?? "模型"}，依用量向你的 API 帳戶收費。`;
}

type CostWarningProps = {
  options: AgentOptions;
  /** 付費 API 的用量估計。 */
  estimate?: string;
};

/** 放在確認區塊裡：這次會不會花錢、大約多少。 */
export function CostWarning({ options, estimate }: CostWarningProps) {
  const isPaid = options.is_enabled && !options.is_simulated && options.provider !== "ollama";
  return (
    <div className={isPaid ? "text-warning" : "text-secondary"}>
      <p>{describeLlmCost(options)}</p>
      {isPaid && estimate !== undefined && <p>{estimate}</p>}
    </div>
  );
}

function OptionsBody({ options }: { options: AgentOptions }) {
  const facts = [
    { label: "供應商", value: options.provider },
    { label: "模型", value: options.model ?? EMPTY_VALUE },
    {
      label: "知識截止日",
      value:
        options.knowledge_cutoff === null ? "沒有設定" : formatUtcMinute(options.knowledge_cutoff),
    },
  ];
  return (
    <div className="flex flex-col gap-4 px-card pb-card">
      <p className="text-secondary">{describeLlmCost(options)}</p>
      <p className="text-small text-muted">
        LLM 只留下「核准 / 不做」的紀錄：不會下單，也不會改變模擬交易。
      </p>
      <FactList facts={facts} />
    </div>
  );
}

function LlmBadge({ options }: { options: AgentOptions }) {
  if (!options.is_enabled) {
    return <StatusBadge label="沒有啟用" tone="muted" />;
  }
  if (options.provider === "ollama") {
    return <StatusBadge label="本地推理" tone="neutral" />;
  }
  return options.is_simulated ? (
    <StatusBadge label="離線" tone="neutral" />
  ) : (
    <StatusBadge label="會產生費用" tone="warning" />
  );
}

type LlmNoticeProps = {
  view: ResourceView<AgentOptions>;
  onRetry: () => void;
};

/** 目前啟用的 LLM，以及執行時會不會花錢。LLM 的每一頁最上面都有。 */
export function LlmNotice({ view, onRetry }: LlmNoticeProps) {
  return (
    <Card
      aside={view.kind === "ready" ? <LlmBadge options={view.data} /> : undefined}
      isBusy={view.kind === "loading"}
      title="目前的 LLM"
    >
      {view.kind === "ready" && <OptionsBody options={view.data} />}
      {view.kind === "loading" && (
        <p className="px-card pb-card text-muted" role="status">
          正在確認啟用的是哪一個 LLM…
        </p>
      )}
      {view.kind === "error" && (
        <ErrorState
          error={view.error}
          lastSuccessAt={view.lastSuccessAt}
          onRetry={onRetry}
          title="無法確認目前的 LLM"
        />
      )}
    </Card>
  );
}
