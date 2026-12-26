import { Button } from "@/components/Button";
import { Field } from "@/components/Field";
import { SelectField } from "@/components/SelectField";
import { TextField } from "@/components/TextField";
import type { ResearchCatalog, ResearchFeature } from "@/types/research";

import { describeChoice } from "./researchLabels";
import type { ConditionValues, VariantValues } from "./researchFormValues";

const COMPARISONS = [
  { value: "gte", label: "至少" },
  { value: "lte", label: "至多" },
] as const;
const FLAG_OPTIONS = [
  { value: "true", label: "是" },
  { value: "false", label: "否" },
];

type ConditionProps = {
  values: ConditionValues;
  catalog: ResearchCatalog;
  error?: string;
  onChange: (values: ConditionValues) => void;
  onRemove: () => void;
};

function ValueField({
  feature,
  values,
  error,
  onChange,
}: Pick<ConditionProps, "values" | "error" | "onChange"> & { feature: ResearchFeature }) {
  const setValue = (value: string) => onChange({ ...values, value });
  if (feature.kind !== "number") {
    const choices = feature.choices.map((value) => ({ value, label: describeChoice(value) }));
    return (
      <SelectField
        emptyLabel="請選擇"
        error={error}
        label="內容"
        onChange={setValue}
        options={feature.kind === "flag" ? FLAG_OPTIONS : choices}
        value={values.value}
      />
    );
  }
  return (
    <div className="grid grid-cols-2 items-start gap-3">
      <SelectField
        emptyLabel="請選擇"
        label="比較"
        onChange={(op) => onChange({ ...values, op })}
        options={COMPARISONS}
        value={values.op === "gte" || values.op === "lte" ? values.op : ""}
      />
      <TextField
        error={error}
        inputMode="decimal"
        label={`數值（${feature.low}～${feature.high}）`}
        onChange={setValue}
        value={values.value}
      />
    </div>
  );
}

function ConditionEditor({ values, catalog, error, onChange, onRemove }: ConditionProps) {
  const feature = catalog.features.find(({ key }) => key === values.feature);
  return (
    <div className="flex flex-col gap-3 border-t border-rule pt-3">
      <SelectField
        emptyLabel="請選擇"
        error={feature === undefined ? error : undefined}
        hint={feature?.description}
        label="特徵"
        onChange={(key) => onChange({ ...values, feature: key, op: "", value: "" })}
        options={catalog.features.map(({ key, label }) => ({ value: key, label }))}
        value={values.feature}
      />
      {feature !== undefined && (
        <ValueField error={error} feature={feature} onChange={onChange} values={values} />
      )}
      <div>
        <Button onClick={onRemove} variant="text">
          移除這個條件
        </Button>
      </div>
    </div>
  );
}

type VariantEditorProps = {
  position: number;
  values: VariantValues;
  catalog: ResearchCatalog;
  errors: Readonly<Record<number, string>>;
  onChange: (values: VariantValues) => void;
  onAddCondition: () => void;
  /** 只剩一組時不能移除。 */
  onRemove: (() => void) | null;
};

/** 一組條件：全部成立才算。 */
export function VariantEditor({
  position,
  values,
  catalog,
  errors,
  onChange,
  onAddCondition,
  onRemove,
}: VariantEditorProps) {
  const { conditions } = values;
  const replace = (next: ConditionValues) =>
    onChange({ ...values, conditions: conditions.map((it) => (it.id === next.id ? next : it)) });
  const remove = (id: number) =>
    onChange({ ...values, conditions: conditions.filter((it) => it.id !== id) });

  return (
    <div className="rounded-chip border border-control p-3">
      <Field
        hint={conditions.length === 0 ? "沒有條件：檢驗型態本身是不是比隨機時刻好。" : undefined}
        legend={`第 ${position} 組條件`}
      >
        {conditions.map((item) => (
          <ConditionEditor
            catalog={catalog}
            error={errors[item.id]}
            key={item.id}
            onChange={replace}
            onRemove={() => remove(item.id)}
            values={item}
          />
        ))}
        <div className="flex flex-wrap gap-6">
          {conditions.length < catalog.policy.max_conditions && (
            <Button aria-label={`第 ${position} 組加條件`} onClick={onAddCondition} variant="text">
              加條件
            </Button>
          )}
          {onRemove !== null && (
            <Button aria-label={`移除第 ${position} 組`} onClick={onRemove} variant="text">
              移除這一組
            </Button>
          )}
        </div>
      </Field>
    </div>
  );
}
