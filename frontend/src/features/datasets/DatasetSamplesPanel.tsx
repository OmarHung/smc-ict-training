"use client";

import { useState } from "react";

import { Button } from "@/components/Button";
import { Card } from "@/components/Card";
import { DataTable } from "@/components/DataTable";
import { ErrorState } from "@/components/ErrorState";
import { StaleNotice } from "@/components/StaleNotice";
import { useDatasetSamples } from "@/hooks/useDatasets";
import { toggleMember } from "@/lib/collections";
import { toResourceView } from "@/lib/resourceView";
import type { DatasetVersion, Sample, SamplesMeta } from "@/types/dataset";

import { buildDetailColumn, SAMPLE_COLUMNS, sampleDetailId } from "./sampleColumns";
import { SampleDetail } from "./SampleDetail";
import { SampleFilters } from "./SampleFilters";
import {
  buildSampleQuery,
  describePage,
  hasActiveFilters,
  hasNextPage,
  INITIAL_SAMPLE_FILTERS,
  SAMPLE_PAGE_SIZE,
  type SampleFilterValues,
} from "./sampleQuery";

const SKELETON_ROW_COUNT = 5;

type SamplePaginationProps = {
  meta: SamplesMeta;
  /** 這一頁實際有幾筆。 */
  rowCount: number;
  /** 新的一頁還沒回來：畫面上是上一頁的內容，先不能再換頁。 */
  isUpdating: boolean;
  onChange: (offset: number) => void;
};

/** 表格下方：這一頁是第幾筆到第幾筆、總共幾筆，以及上一頁 / 下一頁。 */
function SamplePagination({ meta, rowCount, isUpdating, onChange }: SamplePaginationProps) {
  const previousOffset = Math.max(0, meta.offset - SAMPLE_PAGE_SIZE);

  return (
    <div className="flex flex-wrap items-center justify-between gap-x-6 gap-y-2 border-t border-rule px-card py-3">
      <p aria-live="polite" className="figure text-small text-muted">
        {describePage(meta, rowCount)}
      </p>
      <div className="flex items-center gap-6">
        <Button
          disabled={isUpdating || meta.offset === 0}
          onClick={() => onChange(previousOffset)}
          variant="text"
        >
          上一頁
        </Button>
        <Button
          disabled={isUpdating || !hasNextPage(meta)}
          onClick={() => onChange(meta.offset + SAMPLE_PAGE_SIZE)}
          variant="text"
        >
          下一頁
        </Button>
      </div>
    </div>
  );
}

/** 篩選條件、目前的頁數與展開的列。換篩選條件時回到第一頁。 */
function useSampleTable() {
  const [filters, setFilters] = useState<SampleFilterValues>(INITIAL_SAMPLE_FILTERS);
  const [offset, setOffset] = useState(0);
  const [expanded, setExpanded] = useState<ReadonlySet<string>>(new Set());

  const changeFilters = (patch: Partial<SampleFilterValues>) => {
    setFilters((current) => ({ ...current, ...patch }));
    setOffset(0);
  };
  const toggleRow = (setupId: string) => setExpanded((current) => toggleMember(current, setupId));

  return { filters, offset, expanded, changeFilters, setOffset, toggleRow };
}

type DatasetSamplesPanelProps = {
  /** 建好的版本；還沒建好的版本沒有樣本，不可以掛載這個元件（後端會回 409）。 */
  version: Pick<DatasetVersion, "id" | "definitions">;
};

/**
 * 一個版本的樣本（`GET /datasets/{id}/samples`）：篩選與分頁都由後端處理，一次只取一頁。
 * 展開一列可以看成立當下的特徵與條件，以及另外標示的事後結果（標籤）。
 */
export function DatasetSamplesPanel({ version }: DatasetSamplesPanelProps) {
  const table = useSampleTable();
  const query = useDatasetSamples(version.id, buildSampleQuery(table.filters, table.offset));
  const view = toResourceView(query, "keep");
  const page = view.kind === "ready" ? view.data : null;
  const columns = [...SAMPLE_COLUMNS, buildDetailColumn(table.expanded, table.toggleRow)];
  const renderDetail = (sample: Sample) =>
    table.expanded.has(sample.setup_id) ? (
      <SampleDetail id={sampleDetailId(sample)} sample={sample} />
    ) : null;

  return (
    <Card isBusy={view.kind === "loading" || query.isPlaceholderData} title="樣本 Samples">
      <SampleFilters
        definitions={version.definitions}
        filters={table.filters}
        onChange={table.changeFilters}
      />
      {view.kind === "error" ? (
        <ErrorState
          error={view.error}
          lastSuccessAt={view.lastSuccessAt}
          onRetry={() => void query.refetch()}
          title="無法取得這個版本的樣本"
        />
      ) : (
        <DataTable
          columns={columns}
          emptyMessage={
            hasActiveFilters(table.filters) ? "沒有符合條件的樣本。" : "這個版本沒有任何樣本。"
          }
          getRowKey={(sample) => sample.setup_id}
          label="樣本"
          minWidthClass="min-w-260"
          renderDetail={renderDetail}
          rows={page === null ? null : page.data}
          skeletonRowCount={SKELETON_ROW_COUNT}
        />
      )}
      {page !== null && (
        <SamplePagination
          isUpdating={query.isPlaceholderData}
          meta={page.meta}
          onChange={table.setOffset}
          rowCount={page.data.length}
        />
      )}
      {view.kind === "ready" && view.refreshError !== null && (
        <StaleNotice code={view.refreshError.code} />
      )}
    </Card>
  );
}
