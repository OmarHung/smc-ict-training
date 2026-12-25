import { describeSymbol, listExchanges, symbolKey } from "@/lib/marketSymbols";
import type { ResourceView } from "@/lib/resourceView";
import type { MarketSymbol } from "@/types/market";

import { Button } from "./Button";
import { ChoiceField } from "./ChoiceField";
import { Field } from "./Field";
import { Skeleton } from "./Skeleton";

const SKELETON_CHIP_COUNT = 2;

type SymbolFieldProps = {
  view: ResourceView<readonly MarketSymbol[]>;
  selectedKeys: readonly string[];
  /** `checkbox` 可以選多個標的，`radio` 只能選一個。預設是 `checkbox`。 */
  type?: "checkbox" | "radio";
  error?: string;
  onToggle: (key: string) => void;
  onRetry: () => void;
};

function SymbolSkeleton() {
  return (
    <Field legend="標的">
      <div aria-hidden="true" className="flex flex-wrap gap-2">
        {Array.from({ length: SKELETON_CHIP_COUNT }, (_, index) => (
          <Skeleton className="h-control w-36" key={index} />
        ))}
      </div>
    </Field>
  );
}

type SymbolLoadErrorProps = {
  /** 後端（或 proxy）回報的錯誤代碼。 */
  code: string;
  onRetry: () => void;
};

function SymbolLoadError({ code, onRetry }: SymbolLoadErrorProps) {
  return (
    <Field legend="標的">
      <p className="text-secondary" role="status">
        無法載入標的清單 <span className="figure text-muted">({code})</span>
      </p>
      <div>
        <Button onClick={onRetry} variant="text">
          重試
        </Button>
      </div>
    </Field>
  );
}

/** 標的選項完全來自 `/api/v1/market/symbols`；取不到就說取不到，不提供寫死的清單。 */
export function SymbolField({
  view,
  selectedKeys,
  type = "checkbox",
  error,
  onToggle,
  onRetry,
}: SymbolFieldProps) {
  if (view.kind === "loading") {
    return <SymbolSkeleton />;
  }
  if (view.kind === "error") {
    return <SymbolLoadError code={view.error.code} onRetry={onRetry} />;
  }
  if (view.data.length === 0) {
    return (
      <Field legend="標的">
        <p className="text-muted">後端沒有任何標的。</p>
      </Field>
    );
  }
  const showExchange = listExchanges(view.data).length > 1;

  return (
    <ChoiceField
      error={error}
      legend="標的"
      name="symbols"
      onChange={onToggle}
      options={view.data.map((symbol) => ({
        value: symbolKey(symbol),
        label: describeSymbol(symbol, showExchange),
      }))}
      selected={selectedKeys}
      type={type}
    />
  );
}
