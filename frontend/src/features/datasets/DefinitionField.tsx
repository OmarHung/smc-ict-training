import { useId } from "react";

import { Button } from "@/components/Button";
import { Field } from "@/components/Field";
import { Skeleton } from "@/components/Skeleton";
import type { ResourceView } from "@/lib/resourceView";
import type { SetupDefinition } from "@/types/dataset";

const LEGEND = "Setup 定義";
const SKELETON_ROW_COUNT = 3;

type DefinitionOptionProps = {
  definition: SetupDefinition;
  checked: boolean;
  onToggle: (name: string) => void;
};

/**
 * 一份定義：名稱、它偵測的時間框架與說明。以原生 checkbox 為基礎，整塊都可以點；
 * 選取狀態與其他選項相同：外框換成 accent 線。checkbox 的名稱是定義的名稱，說明另外連結。
 */
function DefinitionOption({ definition, checked, onToggle }: DefinitionOptionProps) {
  const nameId = useId();
  const descriptionId = useId();

  return (
    <label className="group flex cursor-pointer">
      <input
        aria-describedby={descriptionId}
        aria-labelledby={nameId}
        checked={checked}
        className="peer sr-only"
        name="dataset-definitions"
        onChange={() => onToggle(definition.name)}
        type="checkbox"
        value={definition.name}
      />
      <span className="flex min-w-0 flex-1 flex-col gap-1 rounded-chip border border-control px-3 py-2 transition-colors group-hover:border-muted peer-checked:border-accent peer-checked:bg-raised peer-focus-visible:outline-2 peer-focus-visible:outline-offset-2 peer-focus-visible:outline-accent">
        <span className="flex flex-wrap items-baseline justify-between gap-x-3">
          <span className="figure break-all text-ink" id={nameId}>
            {definition.name}
          </span>
          <span className="figure text-small text-muted">{definition.timeframe}</span>
        </span>
        <span className="text-small text-secondary" id={descriptionId}>
          {definition.description}
        </span>
      </span>
    </label>
  );
}

type DefinitionFieldProps = {
  view: ResourceView<readonly SetupDefinition[]>;
  /** 勾選的定義（名稱）。 */
  selected: readonly string[];
  error?: string;
  onToggle: (name: string) => void;
  onRetry: () => void;
};

/** Setup 定義完全來自 `/api/v1/analysis/setup-definitions`；取不到就說取不到，不提供寫死的清單。 */
export function DefinitionField({ view, selected, error, onToggle, onRetry }: DefinitionFieldProps) {
  if (view.kind === "loading") {
    return (
      <Field legend={LEGEND}>
        <div aria-hidden="true" className="flex flex-col gap-2">
          {Array.from({ length: SKELETON_ROW_COUNT }, (_, index) => (
            <Skeleton className="h-14 w-full" key={index} />
          ))}
        </div>
      </Field>
    );
  }
  if (view.kind === "error") {
    return (
      <Field legend={LEGEND}>
        <p className="text-secondary" role="status">
          無法載入 Setup 定義 <span className="figure text-muted">({view.error.code})</span>
        </p>
        <div>
          <Button onClick={onRetry} variant="text">
            重試
          </Button>
        </div>
      </Field>
    );
  }
  if (view.data.length === 0) {
    return (
      <Field legend={LEGEND}>
        <p className="text-muted">後端沒有任何 Setup 定義。</p>
      </Field>
    );
  }

  return (
    <Field error={error} hint="每份定義只在自己的時間框架上偵測 Setup。" legend={LEGEND}>
      <div className="flex flex-col gap-2">
        {view.data.map((definition) => (
          <DefinitionOption
            checked={selected.includes(definition.name)}
            definition={definition}
            key={definition.name}
            onToggle={onToggle}
          />
        ))}
      </div>
    </Field>
  );
}
