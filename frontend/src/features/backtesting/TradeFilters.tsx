import { SelectField, type SelectOption } from "@/components/SelectField";
import { describeDirection } from "@/lib/setupLabels";
import type { TradeOutcome } from "@/types/backtest";
import { TRADE_DIRECTIONS } from "@/types/dataset";

import { describeExitReason, EXIT_REASONS } from "./backtestLabels";
import { TRADE_OUTCOMES, type TradeFilterValues } from "./tradeQuery";

/** 不篩選時選單上顯示的文字。 */
const ALL = "全部";

const OUTCOME_LABELS: Record<TradeOutcome, string> = {
  win: "獲利",
  loss: "虧損",
};

const DIRECTION_OPTIONS: readonly SelectOption<string>[] = TRADE_DIRECTIONS.map((value) => ({
  value,
  label: describeDirection(value),
}));

const EXIT_REASON_OPTIONS: readonly SelectOption<string>[] = EXIT_REASONS.map((value) => ({
  value,
  label: describeExitReason(value),
}));

const OUTCOME_OPTIONS: readonly SelectOption<TradeOutcome>[] = TRADE_OUTCOMES.map((value) => ({
  value,
  label: OUTCOME_LABELS[value],
}));

function toOptions(values: readonly string[]): SelectOption<string>[] {
  return values.map((value) => ({ value, label: value }));
}

type TradeFiltersProps = {
  filters: TradeFilterValues;
  /** 這個回測的標的。 */
  symbols: readonly string[];
  /** 這個回測使用的 Setup 定義（名稱）。 */
  definitions: readonly string[];
  onChange: (patch: Partial<TradeFilterValues>) => void;
};

/** 交易表格的篩選條件：標的、方向、Setup 定義、出場原因與損益。篩選由後端執行。 */
export function TradeFilters({ filters, symbols, definitions, onChange }: TradeFiltersProps) {
  return (
    <div className="flex flex-wrap items-start gap-x-6 gap-y-4 px-card pb-4">
      <SelectField
        emptyLabel={ALL}
        label="標的"
        onChange={(symbol) => onChange({ symbol })}
        options={toOptions(symbols)}
        value={filters.symbol}
      />
      <SelectField
        emptyLabel={ALL}
        label="方向"
        onChange={(direction) => onChange({ direction })}
        options={DIRECTION_OPTIONS}
        value={filters.direction}
      />
      <SelectField
        emptyLabel={ALL}
        label="Setup 定義"
        onChange={(definition) => onChange({ definition })}
        options={toOptions(definitions)}
        value={filters.definition}
      />
      <SelectField
        emptyLabel={ALL}
        label="出場原因"
        onChange={(exitReason) => onChange({ exitReason })}
        options={EXIT_REASON_OPTIONS}
        value={filters.exitReason}
      />
      <SelectField
        emptyLabel={ALL}
        label="損益"
        onChange={(outcome) => onChange({ outcome })}
        options={OUTCOME_OPTIONS}
        value={filters.outcome}
      />
    </div>
  );
}
