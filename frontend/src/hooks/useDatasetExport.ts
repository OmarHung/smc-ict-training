import { useMutation, type UseMutationResult } from "@tanstack/react-query";

import { saveFile } from "@/lib/saveFile";
import { downloadDatasetExport } from "@/services/datasetApi";
import type { ExportFormat, SplitRole } from "@/types/dataset";

/** 一次匯出：哪一個版本、哪一種格式、哪一段切分（省略時是全部）。 */
export interface DatasetExportRequest {
  versionId: string;
  format: ExportFormat;
  split?: SplitRole;
}

async function exportToFile({ versionId, format, split }: DatasetExportRequest): Promise<void> {
  const file = await downloadDatasetExport(versionId, format, split);
  saveFile(file.blob, file.filename);
}

/**
 * 下載匯出檔並交給瀏覽器存檔。後端拒絕時（例如樣本超過單次匯出的上限）錯誤留在 `error`，
 * 不會存下任何檔案。
 */
export function useDatasetExport(): UseMutationResult<void, Error, DatasetExportRequest> {
  return useMutation({ mutationFn: exportToFile });
}
