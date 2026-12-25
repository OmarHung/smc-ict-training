import { SelectField, type SelectOption } from "@/components/SelectField";
import { describeDirection, describeOutcome, describeSplit } from "@/lib/setupLabels";
import {
  LABEL_OUTCOMES,
  SPLIT_ROLES,
  TRADE_DIRECTIONS,
  type LabelOutcome,
  type SplitRole,
  type TradeDirection,
} from "@/types/dataset";

import type { SampleFilterValues } from "./sampleQuery";

/** 不篩選時選單上顯示的文字。 */
const ALL = "全部";

const SPLIT_OPTIONS: readonly SelectOption<SplitRole>[] = SPLIT_ROLES.map((value) => ({
  value,
  label: describeSplit(value),
}));

const OUTCOME_OPTIONS: readonly SelectOption<LabelOutcome>[] = LABEL_OUTCOMES.map((value) => ({
  value,
  label: describeOutcome(value),
}));

const DIRECTION_OPTIONS: readonly SelectOption<TradeDirection>[] = TRADE_DIRECTIONS.map(
  (value) => ({ value, label: describeDirection(value) }),
);

type SampleFiltersProps = {
  filters: SampleFilterValues;
  /** 這個版本使用的 Setup 定義（名稱）。 */
  definitions: readonly string[];
  onChange: (patch: Partial<SampleFilterValues>) => void;
};

/** 樣本表格的篩選條件：切分、結果、方向與定義。篩選由後端執行。 */
export function SampleFilters({ filters, definitions, onChange }: SampleFiltersProps) {
  const definitionOptions = definitions.map((value) => ({ value, label: value }));

  return (
    <div className="flex flex-wrap items-start gap-x-6 gap-y-4 px-card pb-4">
      <SelectField
        emptyLabel={ALL}
        label="切分"
        onChange={(split) => onChange({ split })}
        options={SPLIT_OPTIONS}
        value={filters.split}
      />
      <SelectField
        emptyLabel={ALL}
        label="結果"
        onChange={(outcome) => onChange({ outcome })}
        options={OUTCOME_OPTIONS}
        value={filters.outcome}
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
        label="定義"
        onChange={(definition) => onChange({ definition })}
        options={definitionOptions}
        value={filters.definition}
      />
    </div>
  );
}
