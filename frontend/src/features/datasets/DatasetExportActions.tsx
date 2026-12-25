"use client";

import { useState } from "react";

import { Button } from "@/components/Button";
import { SelectField, type SelectOption } from "@/components/SelectField";
import { SubmitError } from "@/components/SubmitError";
import { useDatasetExport } from "@/hooks/useDatasetExport";
import { describeSplit } from "@/lib/setupLabels";
import { toApiError } from "@/services/apiError";
import { EXPORT_FORMATS, SPLIT_ROLES, type ExportFormat, type SplitRole } from "@/types/dataset";

const FORMAT_LABELS: Record<ExportFormat, string> = {
  csv: "下載 CSV",
  parquet: "下載 Parquet",
};

const SPLIT_OPTIONS: readonly SelectOption<SplitRole>[] = SPLIT_ROLES.map((value) => ({
  value,
  label: describeSplit(value),
}));

type DatasetExportActionsProps = {
  /** 建好的版本；還沒建好的版本不能匯出（後端會回 409）。 */
  versionId: string;
};

/**
 * 下載匯出檔（`GET /datasets/{id}/export`）。檔案先由頁面下載再交給瀏覽器存檔，
 * 所以後端拒絕時（樣本超過單次上限、同時匯出的數量已滿）看得到原因，不會存下一個內容是錯誤訊息的檔案。
 * 匯出只能選切分；樣本表格的其他篩選條件不會套用到匯出檔。
 */
export function DatasetExportActions({ versionId }: DatasetExportActionsProps) {
  const [split, setSplit] = useState<SplitRole | "">("");
  const { mutate, isPending, error } = useDatasetExport();

  return (
    <div className="flex flex-col gap-3">
      <div className="flex flex-wrap items-end gap-x-6 gap-y-4">
        <SelectField
          emptyLabel="全部"
          label="匯出的切分"
          onChange={setSplit}
          options={SPLIT_OPTIONS}
          value={split}
        />
        <div className="flex flex-wrap items-center gap-3">
          {EXPORT_FORMATS.map((format) => (
            <Button
              disabled={isPending}
              key={format}
              onClick={() => mutate({ versionId, format, split: split === "" ? undefined : split })}
            >
              {FORMAT_LABELS[format]}
            </Button>
          ))}
        </div>
      </div>
      {error !== null && <SubmitError error={toApiError(error)} title="匯出失敗" />}
      <p className="text-small text-muted">
        一列一筆樣本：feature_ 開頭的欄位是成立當下已知的特徵，label_
        開頭的欄位是成立之後才發生的結果，不能當作特徵。一次最多匯出 50,000
        筆樣本，超過時後端會拒絕，可以改成一次匯出一段切分；各段的欄位相同，可以直接接起來。
      </p>
    </div>
  );
}
