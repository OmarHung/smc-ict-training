"use client";

import { useRef, useState } from "react";
import { useRouter } from "next/navigation";

import { Button } from "@/components/Button";
import { ConfirmAction } from "@/components/ConfirmAction";
import { SelectField } from "@/components/SelectField";
import { TextField } from "@/components/TextField";
import { useCreateExperiment } from "@/hooks/useResearch";
import type { ResearchCatalog } from "@/types/research";

import { experimentHref } from "./researchLabels";
import {
  INITIAL_RESEARCH_VALUES,
  readResearchForm,
  type ResearchFormValues,
  type VariantValues,
} from "./researchFormValues";
import { VariantEditor } from "./VariantEditor";

const HYPOTHESIS_ROWS = 4;
/** 初始值已經用掉的 id。 */
const FIRST_FREE_ID = 2;

function useResearchForm() {
  const [values, setValues] = useState<ResearchFormValues>(INITIAL_RESEARCH_VALUES);
  const nextId = useRef(FIRST_FREE_ID);
  const update = (patch: Partial<ResearchFormValues>) =>
    setValues((current) => ({ ...current, ...patch }));
  const blankCondition = () => ({ id: nextId.current++, feature: "", op: "", value: "" });
  const replaceVariant = (next: VariantValues) =>
    update({ variants: values.variants.map((item) => (item.id === next.id ? next : item)) });

  return {
    values,
    update,
    replaceVariant,
    addVariant: () => {
      const variant = { id: nextId.current++, conditions: [blankCondition()] };
      update({ variants: [...values.variants, variant] });
    },
    removeVariant: (id: number) =>
      update({ variants: values.variants.filter((item) => item.id !== id) }),
    addCondition: (variant: VariantValues) =>
      replaceVariant({ ...variant, conditions: [...variant.conditions, blankCondition()] }),
  };
}

/** 登記一個實驗。看到結果之前先把假設與條件寫定。 */
export function ResearchForm({ catalog }: { catalog: ResearchCatalog }) {
  const router = useRouter();
  const mutation = useCreateExperiment();
  const form = useResearchForm();
  const { values, update } = form;
  const [hasTried, setHasTried] = useState(false);

  const { request, errors, conditionErrors } = readResearchForm(values, catalog);
  const shown = hasTried ? errors : {};
  const left = catalog.policy.max_trials - catalog.used_trials;
  const submit = () => {
    if (request !== null) {
      mutation.mutate(request, { onSuccess: ({ id }) => router.push(experimentHref(id)) });
    }
  };

  return (
    <div className="flex flex-col gap-5 px-card pb-card">
      <TextField
        error={shown.name}
        hint="方便辨識的名稱，可以重複。"
        label="實驗的名稱"
        onChange={(name) => update({ name })}
        value={values.name}
      />
      <TextField
        error={shown.hypothesis}
        hint="預期會怎樣、為什麼。看到結果之前寫下來，之後才知道是不是事後諸葛。"
        label="假設"
        onChange={(hypothesis) => update({ hypothesis })}
        rows={HYPOTHESIS_ROWS}
        value={values.hypothesis}
      />
      <SelectField
        emptyLabel="請選擇"
        error={shown.pattern}
        label="型態"
        onChange={(pattern) => update({ pattern })}
        options={catalog.patterns.map(({ key, label }) => ({ value: key, label }))}
        value={values.pattern}
      />
      <SelectField
        emptyLabel="請選擇"
        error={shown.timeframe}
        label="時間框架"
        onChange={(timeframe) => update({ timeframe })}
        options={catalog.timeframes.map((value) => ({ value, label: value }))}
        value={values.timeframe}
      />
      {values.variants.map((variant, index) => (
        <VariantEditor
          catalog={catalog}
          errors={hasTried ? conditionErrors : {}}
          key={variant.id}
          onAddCondition={() => form.addCondition(variant)}
          onChange={form.replaceVariant}
          onRemove={values.variants.length > 1 ? () => form.removeVariant(variant.id) : null}
          position={index + 1}
          values={variant}
        />
      ))}
      {values.variants.length < catalog.policy.max_variants && (
        <div>
          <Button onClick={form.addVariant}>再加一組條件</Button>
        </div>
      )}
      {shown.variants !== undefined && (
        <p className="text-small text-negative" role="alert">
          {shown.variants}
        </p>
      )}
      <ConfirmAction
        canOpen={() => {
          setHasTried(true);
          return request !== null;
        }}
        confirmLabel="確定登記"
        error={mutation.error}
        isPending={mutation.isPending}
        label="登記並開始"
        onConfirm={submit}
      >
        <p>登記之後不能修改或刪除，沒有通過的也會留著。</p>
        <p>
          這次會用掉 <span className="figure text-ink">{values.variants.length}</span>{" "}
          次嘗試，目前還剩 <span className="figure text-ink">{left}</span> 次。
        </p>
      </ConfirmAction>
    </div>
  );
}
