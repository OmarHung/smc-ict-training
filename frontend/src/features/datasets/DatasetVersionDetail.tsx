"use client";

import { Card } from "@/components/Card";
import { DetailSection } from "@/components/DetailList";
import { ErrorState } from "@/components/ErrorState";
import { StaleNotice } from "@/components/StaleNotice";
import { useDatasetVersion } from "@/hooks/useDatasets";
import { toResourceView } from "@/lib/resourceView";
import type { DatasetStatus, DatasetVersion, DatasetVersionDetail as VersionDetail } from "@/types/dataset";

import { DatasetExportActions } from "./DatasetExportActions";
import {
  ProvenanceItems,
  QualityChecks,
  RecipeBlock,
  SummaryItems,
} from "./DatasetRecordSections";
import { DatasetSamplesPanel } from "./DatasetSamplesPanel";
import { describeVersion, isDatasetBuilt } from "./datasets";
import { DatasetSourceData } from "./DatasetSourceData";
import { DatasetStatisticsPanel } from "./DatasetStatisticsPanel";
import { TableSection } from "./StatisticsSections";

/** 還沒建好的版本為什麼只有狀態與配方，以及接下來會發生什麼。 */
const UNBUILT_NOTES: Record<Exclude<DatasetStatus, "succeeded">, string> = {
  pending: "這個版本還在等待建置，所以還沒有品質檢查、統計與樣本；建好之後這裡會自動更新。",
  running: "這個版本正在建置，所以還沒有品質檢查、統計與樣本；建好之後這裡會自動更新。",
  failed: "這個版本沒有建好，所以沒有品質檢查、統計與樣本。可以在版本清單重新執行。",
};

const SECTION = "px-card";

/** 沒有建好的版本：說明現況，以及後端記錄的錯誤訊息。 */
function UnbuiltNotice({ detail }: { detail: VersionDetail }) {
  if (detail.status === "succeeded") {
    return null;
  }
  return (
    <div className={`flex flex-col gap-2 ${SECTION}`}>
      <p className="text-secondary">{UNBUILT_NOTES[detail.status]}</p>
      {detail.error_message !== null && (
        <p className="text-small break-words text-negative">{detail.error_message}</p>
      )}
    </div>
  );
}

/** 只有建好的版本才有的內容：品質檢查、實際使用的資料與匯出。 */
function BuiltSections({ detail }: { detail: VersionDetail }) {
  return (
    <>
      <DetailSection className={SECTION} title="品質檢查 Quality">
        <QualityChecks checks={detail.quality} />
      </DetailSection>
      <TableSection title="資料來源 Source Data">
        <DatasetSourceData source={detail.source_data} />
      </TableSection>
      <DetailSection className={SECTION} title="匯出 Export">
        <DatasetExportActions versionId={detail.id} />
      </DetailSection>
    </>
  );
}

function RecordBody({ detail }: { detail: VersionDetail }) {
  return (
    <div className="flex flex-col gap-5 pb-card">
      <UnbuiltNotice detail={detail} />
      <DetailSection className={SECTION} title="摘要 Summary">
        <SummaryItems detail={detail} />
      </DetailSection>
      <DetailSection className={SECTION} title="版本與雜湊 Provenance">
        <ProvenanceItems detail={detail} />
      </DetailSection>
      {isDatasetBuilt(detail) && <BuiltSections detail={detail} />}
      <DetailSection className={SECTION} title="配方 Recipe">
        <RecipeBlock recipe={detail.recipe} />
      </DetailSection>
    </div>
  );
}

/** 單一版本的完整紀錄（`GET /datasets/{id}`）。 */
function DatasetRecordCard({ version }: { version: DatasetVersion }) {
  const query = useDatasetVersion(version);
  const view = toResourceView(query, "keep");

  return (
    <Card isBusy={view.kind === "loading"} title={`版本明細 ${describeVersion(version)}`}>
      {view.kind === "loading" && (
        <p className="px-card pb-card text-muted" role="status">
          正在讀取這個版本的完整紀錄…
        </p>
      )}
      {view.kind === "error" && (
        <ErrorState
          error={view.error}
          lastSuccessAt={view.lastSuccessAt}
          onRetry={() => void query.refetch()}
          title="無法取得這個版本的完整紀錄"
        />
      )}
      {view.kind === "ready" && <RecordBody detail={view.data} />}
      {view.kind === "ready" && view.refreshError !== null && (
        <StaleNotice code={view.refreshError.code} />
      )}
    </Card>
  );
}

type DatasetVersionDetailProps = {
  /** 清單裡的那一筆；它的狀態改變時（等待中 → 建置中 → 完成）這裡會跟著更新。 */
  version: DatasetVersion;
};

/**
 * 一個版本的明細：完整紀錄，建好的版本再加上統計與樣本。
 * 還沒建好的版本只顯示狀態、錯誤訊息與配方，不去讀統計與樣本（後端會回 409）。
 */
export function DatasetVersionDetail({ version }: DatasetVersionDetailProps) {
  return (
    <div className="flex min-w-0 flex-col gap-gutter">
      <DatasetRecordCard version={version} />
      {isDatasetBuilt(version) && (
        <>
          <DatasetStatisticsPanel versionId={version.id} />
          {/* 換版本時整個重來：篩選、頁數與展開的列都不帶到另一個版本。 */}
          <DatasetSamplesPanel key={version.id} version={version} />
        </>
      )}
    </div>
  );
}
