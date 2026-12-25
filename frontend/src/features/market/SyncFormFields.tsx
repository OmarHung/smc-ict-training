import { useId } from "react";

import { Button } from "@/components/Button";
import { ChoiceField } from "@/components/ChoiceField";
import { Field } from "@/components/Field";
import { Skeleton } from "@/components/Skeleton";
import { describeSymbol, listExchanges, symbolKey } from "@/lib/marketSymbols";
import type { ResourceView } from "@/lib/resourceView";
import type { MarketSymbol } from "@/types/market";

const SKELETON_CHIP_COUNT = 2;

type SymbolFieldProps = {
  view: ResourceView<readonly MarketSymbol[]>;
  selectedKeys: readonly string[];
  error?: string;
  onToggle: (key: string) => void;
  onRetry: () => void;
};

/** 標的選項完全來自 `/api/v1/market/symbols`；取不到就說取不到，不提供寫死的清單。 */
export function SymbolField({ view, selectedKeys, error, onToggle, onRetry }: SymbolFieldProps) {
  if (view.kind === "loading") {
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
  if (view.kind === "error") {
    return (
      <Field legend="標的">
        <p className="text-secondary" role="status">
          無法載入標的清單 <span className="figure text-muted">({view.error.code})</span>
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
      type="checkbox"
    />
  );
}

type DateTimeFieldProps = {
  label: string;
  value: string;
  error?: string;
  onChange: (value: string) => void;
};

/**
 * 時間輸入。瀏覽器的 `datetime-local` 沒有時區，這裡一律當成 UTC，並在標籤上標明。
 * 錯誤訊息放在標籤之外，用 `aria-describedby` 連到輸入框，欄位的名稱才不會混進錯誤文字。
 */
export function DateTimeField({ label, value, error, onChange }: DateTimeFieldProps) {
  const inputId = useId();
  const errorId = useId();

  return (
    <div className="flex min-w-0 flex-1 flex-col gap-1.5">
      <label className="text-small text-muted" htmlFor={inputId}>
        {label}
      </label>
      <input
        aria-describedby={error === undefined ? undefined : errorId}
        aria-invalid={error !== undefined}
        className="figure h-control w-full min-w-0 rounded-chip border border-control bg-ground px-3 text-ink aria-invalid:border-negative"
        id={inputId}
        onChange={(event) => onChange(event.target.value)}
        type="datetime-local"
        value={value}
      />
      {error !== undefined && (
        <span className="text-small text-negative" id={errorId} role="alert">
          {error}
        </span>
      )}
    </div>
  );
}
