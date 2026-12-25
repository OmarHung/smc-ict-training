import Link from "next/link";
import type { ReactNode } from "react";

import { Button } from "@/components/Button";
import { formatCount, formatUtcMinute } from "@/lib/format";
import type { ApiError } from "@/services/apiError";
import type { Setup, SetupsMeta } from "@/types/dataset";
import type { Timeframe } from "@/types/market";

import { OVERLAY_LAYER_LEGENDS, SETUP_LAYER } from "./overlayLayers";
import { OVERLAY_RESULT_LIMIT } from "./overlayWindow";
import type { SetupOverlayView } from "./useSetupOverlay";

const RELOAD_LABEL = "重新讀取 Setup";

type MissingDatasetProps = {
  symbol: string;
  /** 後端的說明，原樣顯示。 */
  message: string;
};

/** 還沒有資料集包含這個標的：這不是錯誤。明說圖上沒有 Setup，並指向建立資料集的頁面。 */
function MissingDataset({ symbol, message }: MissingDatasetProps) {
  return (
    <div className="flex flex-col gap-1 text-small" role="status">
      <p className="font-medium text-ink">{`還沒有任何建好的資料集包含 ${symbol}`}</p>
      <p className="text-secondary">{message}</p>
      <p className="text-muted">
        圖上沒有畫任何 Setup。到
        <Link
          className="mx-1 text-ink underline decoration-control underline-offset-4 hover:decoration-ink"
          href="/datasets"
        >
          資料集
        </Link>
        建立包含這個標的的資料集之後，這裡才會有 Setup。
      </p>
    </div>
  );
}

type SetupErrorProps = {
  error: ApiError;
  onReload: () => void;
};

function SetupError({ error, onReload }: SetupErrorProps) {
  return (
    <p className="flex flex-wrap items-center gap-x-3 text-small text-warning" role="status">
      <span>
        無法取得 Setup：{error.message} <span className="figure">({error.code})</span>
      </span>
      <Button onClick={onReload} variant="text">
        {RELOAD_LABEL}
      </Button>
    </p>
  );
}

function ProvenanceItem({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="flex items-baseline gap-1.5">
      <dt className="text-muted">{label}</dt>
      <dd className="figure whitespace-nowrap text-ink">{children}</dd>
    </div>
  );
}

type ProvenanceProps = {
  meta: SetupsMeta;
  setupCount: number;
};

/** 圖上的 Setup 來自哪一個資料集版本、那個版本涵蓋的範圍，以及畫了幾筆。 */
function Provenance({ meta, setupCount }: ProvenanceProps) {
  return (
    <dl className="flex flex-wrap items-baseline gap-x-5 gap-y-1 text-small">
      <ProvenanceItem label="資料集">{`${meta.dataset} v${meta.dataset_version}`}</ProvenanceItem>
      <ProvenanceItem label="資料集範圍">
        {`${formatUtcMinute(meta.range_start)} – ${formatUtcMinute(meta.range_end)}`}
      </ProvenanceItem>
      <ProvenanceItem label="Setup Version">{meta.setup_version}</ProvenanceItem>
      <ProvenanceItem label="Label Version">{meta.label_version}</ProvenanceItem>
      <ProvenanceItem label="配方指紋 recipe_fingerprint">{meta.recipe_fingerprint}</ProvenanceItem>
      <ProvenanceItem label="有效 Setup">{`${formatCount(setupCount)} 筆`}</ProvenanceItem>
    </dl>
  );
}

/** 圖上的 Setup 不完整、或根本沒有的時候的說明。 */
function listNotes(meta: SetupsMeta, setups: readonly Setup[], timeframe: Timeframe): string[] {
  const truncation = meta.truncated
    ? [
        `Setup 超過筆數上限，只顯示最新的 ${formatCount(OVERLAY_RESULT_LIMIT)} 筆；較早的 K 線上可能缺少 Setup。`,
      ]
    : [];
  const empty =
    setups.length === 0
      ? [
          `這個資料集版本在載入的 K 線範圍內沒有 ${timeframe} 的有效 Setup：` +
            `可能是 K 線不在資料集的範圍內，或這個版本的 Setup 定義不在 ${timeframe} 上偵測。`,
        ]
      : [];
  return [...truncation, ...empty];
}

type SetupOverlayStatusProps = {
  view: SetupOverlayView;
  symbol: string;
  timeframe: Timeframe;
  onReload: () => void;
};

/**
 * Setup 圖層開關下方的狀態：讀取中、沒有資料集（附上去哪裡建立）、讀取失敗，
 * 或 Setup 的來源（哪一個資料集版本）、不完整時的說明與圖例。圖層沒有開的時候不顯示。
 */
export function SetupOverlayStatus({ view, symbol, timeframe, onReload }: SetupOverlayStatusProps) {
  switch (view.kind) {
    case "off":
      return null;
    case "loading":
      return (
        <p className="text-small text-muted" role="status">
          正在讀取 Setup…
        </p>
      );
    case "missing":
      return <MissingDataset message={view.message} symbol={symbol} />;
    case "error":
      return <SetupError error={view.error} onReload={onReload} />;
    case "ready": {
      const notes = listNotes(view.meta, view.setups, timeframe);
      return (
        <>
          <Provenance meta={view.meta} setupCount={view.setups.length} />
          {notes.length > 0 && (
            <ul aria-label="Setup 圖層的說明" className="flex flex-col gap-1 text-small text-warning">
              {notes.map((note) => (
                <li key={note}>{note}</li>
              ))}
            </ul>
          )}
          <p className="text-small text-muted">{OVERLAY_LAYER_LEGENDS[SETUP_LAYER]}</p>
        </>
      );
    }
  }
}
