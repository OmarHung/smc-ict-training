"use client";

import { useState } from "react";
import { useQueryClient } from "@tanstack/react-query";

import { Card } from "@/components/Card";
import { PageHeader } from "@/components/PageHeader";
import { RefreshButton } from "@/components/RefreshButton";
import {
  DATASET_QUERY_KEYS,
  hasActiveDatasetBuilds,
  useDatasetVersions,
  useRefreshWhenDatasetBuildSettles,
  useSetupDefinitions,
} from "@/hooks/useDatasets";
import { useMarketSymbols } from "@/hooks/useMarketData";
import { toResourceView, type ResourceView } from "@/lib/resourceView";
import type { DatasetVersion } from "@/types/dataset";

import { DatasetBuildForm } from "./DatasetBuildForm";
import { describeDatasets } from "./datasets";
import { DatasetVersionDetail } from "./DatasetVersionDetail";
import { DatasetVersionsPanel } from "./DatasetVersionsPanel";

/** 還沒有選版本時，明細的位置顯示的說明。 */
function ChooseVersionHint() {
  return (
    <Card title="版本明細 Version">
      <p className="px-card pb-card text-muted">
        在版本清單按「檢視」，這裡會顯示那個版本的配方、品質檢查、統計與樣本。
      </p>
    </Card>
  );
}

/** 使用者選的版本在清單裡的那一筆；清單還沒回來、或版本已經不在清單裡時為 null。 */
function findSelected(
  view: ResourceView<readonly DatasetVersion[]>,
  selectedId: string | null,
): DatasetVersion | null {
  if (view.kind !== "ready" || selectedId === null) {
    return null;
  }
  return view.data.find((version) => version.id === selectedId) ?? null;
}

/**
 * 資料集頁的資料來源與版面。
 *
 * 這一頁要回答的問題是「有哪些資料集版本、建到哪裡了、裡面是什麼」：版本清單與建立表單在上面，
 * 選了版本之後，下面是它的完整紀錄、統計與樣本。
 * 畫面上的每個值都來自後端 API；取不到時各區塊顯示自己的錯誤狀態，不填入任何預設值。
 */
export function DatasetsDashboard() {
  const queryClient = useQueryClient();
  const versionsQuery = useDatasetVersions();
  const symbolsQuery = useMarketSymbols();
  const definitionsQuery = useSetupDefinitions();
  // 正在看哪一個版本只是這一頁的畫面狀態；離開頁面就不保留。
  const [selectedId, setSelectedId] = useState<string | null>(null);
  // 重新整理失敗時繼續顯示先前的內容，並標示沒有更新。
  const versions = toResourceView(versionsQuery, "keep");
  const symbols = toResourceView(symbolsQuery, "keep");
  const definitions = toResourceView(definitionsQuery, "keep");

  const isBuildActive = versions.kind === "ready" && hasActiveDatasetBuilds(versions.data);
  useRefreshWhenDatasetBuildSettles(isBuildActive);

  // 選的是清單裡的那一筆，所以輪詢更新狀態時，明細會跟著從「建置中」變成「完成」。
  const selected = findSelected(versions, selectedId);

  const refreshAll = () => {
    void queryClient.invalidateQueries({ queryKey: DATASET_QUERY_KEYS.all });
    void symbolsQuery.refetch();
  };

  return (
    <div className="flex flex-col gap-gutter">
      <PageHeader
        actions={<RefreshButton onClick={refreshAll} />}
        summary={describeDatasets(versions)}
        title="資料集 Datasets"
      />
      {/* 與其他頁面相同的 12 欄格線：版本清單 8 欄、表單 4 欄。 */}
      <div className="grid grid-cols-1 items-start gap-gutter xl:grid-cols-12">
        <DatasetVersionsPanel
          className="xl:col-span-8"
          isPolling={isBuildActive && versions.refreshError === null}
          onRetry={() => void versionsQuery.refetch()}
          onSelect={setSelectedId}
          selectedId={selected?.id ?? null}
          view={versions}
        />
        <DatasetBuildForm
          className="xl:col-span-4"
          definitionsView={definitions}
          onRetryDefinitions={() => void definitionsQuery.refetch()}
          onRetrySymbols={() => void symbolsQuery.refetch()}
          symbolsView={symbols}
        />
      </div>
      {selected === null ? (
        <ChooseVersionHint />
      ) : (
        // 換版本時整個重來：匯出的切分、樣本的篩選與頁數都不帶到另一個版本。
        <DatasetVersionDetail key={selected.id} version={selected} />
      )}
    </div>
  );
}
