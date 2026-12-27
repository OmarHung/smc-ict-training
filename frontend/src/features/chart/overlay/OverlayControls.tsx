import Link from "next/link";
import type { ReactNode } from "react";

import { Button } from "@/components/Button";
import { ChoiceField, type ChoiceOption } from "@/components/ChoiceField";
import { EMPTY_VALUE, formatUtcMinute, shortRunId } from "@/lib/format";
import type { ApiError } from "@/services/apiError";
import type { ResultMeta } from "@/types/analysis";
import type { Timeframe } from "@/types/market";

import type { CandleBar } from "../candleBars";
import {
  OVERLAY_FILTER_LABELS,
  OVERLAY_FILTERS,
  OVERLAY_FILTERS_HINT,
  type OverlayFilter,
} from "./overlayFilters";
import {
  ANALYSIS_LAYERS,
  OVERLAY_LAYER_LABELS,
  OVERLAY_LAYER_LEGENDS,
  OVERLAY_SOURCE_LABELS,
  SETUP_LAYER,
  type OverlayLayer,
} from "./overlayLayers";
import {
  describeAnalysisGap,
  describeDealingRange,
  describeEmptySessionLayers,
  describeTruncation,
} from "./overlayNotes";
import { OVERLAY_RESULT_LIMIT } from "./overlayWindow";
import { SetupOverlayStatus } from "./SetupOverlayStatus";
import type { AnalysisOverlay, AnalysisOverlayView, OverlaySourceState } from "./useAnalysisOverlay";

const LAYER_OPTIONS: readonly ChoiceOption<OverlayLayer>[] = ANALYSIS_LAYERS.map((layer) => ({
  value: layer,
  label: OVERLAY_LAYER_LABELS[layer],
}));

const SETUP_OPTIONS: readonly ChoiceOption<OverlayLayer>[] = [
  { value: SETUP_LAYER, label: OVERLAY_LAYER_LABELS[SETUP_LAYER] },
];

/** Setup 的開關為什麼自己一組：它的資料來源與上面的分析圖層不同。 */
const SETUP_LAYER_HINT =
  "Setup 來自資料集（最新建好、包含這個標的的版本），不是來自上面的分析；" +
  "只畫這個時間框架上有效的 Setup。";

const FILTER_OPTIONS: readonly ChoiceOption<OverlayFilter>[] = OVERLAY_FILTERS.map((filter) => ({
  value: filter,
  label: OVERLAY_FILTER_LABELS[filter],
}));

const RATES_OPTION = "rates";

const RATES_OPTIONS: readonly ChoiceOption<typeof RATES_OPTION>[] = [
  { value: RATES_OPTION, label: "顯示歷史成立率" },
];

const RELOAD_LABEL = "重新讀取分析";

type ReadyView = Extract<AnalysisOverlayView, { kind: "ready" }>;

type MissingAnalysisProps = {
  symbol: string;
  timeframe: Timeframe;
  /** 後端的說明，原樣顯示。 */
  message: string;
};

/** 還沒有完成的分析：明說圖上沒有任何標記，並指向建立分析的頁面。 */
function MissingAnalysis({ symbol, timeframe, message }: MissingAnalysisProps) {
  return (
    <div className="flex flex-col gap-1 text-small" role="status">
      <p className="font-medium text-ink">{`${symbol} ${timeframe} 還沒有完成的分析`}</p>
      <p className="text-secondary">{message}</p>
      <p className="text-muted">
        圖上沒有畫任何分析標記。到
        <Link
          className="mx-1 text-ink underline decoration-control underline-offset-4 hover:decoration-ink"
          href="/analysis"
        >
          SMC / ICT 分析
        </Link>
        建立分析之後，這裡才會有疊加。
      </p>
    </div>
  );
}

type OverlayErrorProps = {
  error: ApiError;
  onReload: () => void;
};

function OverlayError({ error, onReload }: OverlayErrorProps) {
  return (
    <p className="flex flex-wrap items-center gap-x-3 text-small text-warning" role="status">
      <span>
        無法取得分析結果：{error.message} <span className="figure">({error.code})</span>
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

/** 圖上的疊加來自哪一次分析：規則版本、設定指紋，以及分析到哪個時刻。 */
function Provenance({ meta }: { meta: ResultMeta }) {
  return (
    <dl className="flex flex-wrap items-baseline gap-x-5 gap-y-1 text-small">
      <ProvenanceItem label="Rule Version">{meta.rule_version}</ProvenanceItem>
      <ProvenanceItem label="設定指紋 config_fingerprint">{meta.config_fingerprint}</ProvenanceItem>
      <ProvenanceItem label="分析到 analysed_until">
        {meta.analysed_until === null ? EMPTY_VALUE : formatUtcMinute(meta.analysed_until)}
      </ProvenanceItem>
      <ProvenanceItem label="Run">{shortRunId(meta.run_id)}</ProvenanceItem>
    </dl>
  );
}

function names(sources: readonly OverlaySourceState[]): string {
  return sources.map((state) => OVERLAY_SOURCE_LABELS[state.source]).join("、");
}

/** 會影響圖上內容是否完整的情況：筆數被截斷、分析比 K 線舊、畫的是哪一筆 Dealing Range、沒有時段可以畫。 */
function listWarnings(view: ReadyView, layers: readonly OverlayLayer[], bars: readonly CandleBar[]) {
  const dealingRangeNote = layers.includes("premiumDiscount")
    ? describeDealingRange(view.data.dealingRange)
    : null;
  return [
    describeTruncation(view.sources, OVERLAY_RESULT_LIMIT),
    describeAnalysisGap(view.meta.analysed_until, bars),
    dealingRangeNote,
    describeEmptySessionLayers(view.data, layers),
  ].filter((note) => note !== null);
}

type OverlayNotesProps = {
  view: ReadyView;
  layers: readonly OverlayLayer[];
  bars: readonly CandleBar[];
  onReload: () => void;
};

/** 讀取中、讀取失敗，以及圖上的內容不完整時的說明。都沒有就不顯示。 */
function OverlayNotes({ view, layers, bars, onReload }: OverlayNotesProps) {
  const loading = view.sources.filter((state) => state.isLoading && state.error === null);
  const failed = view.sources.filter((state) => state.error !== null);
  const warnings = listWarnings(view, layers, bars);
  if (loading.length === 0 && failed.length === 0 && warnings.length === 0) {
    return null;
  }
  return (
    <ul aria-label="分析疊加的說明" className="flex flex-col gap-1 text-small text-muted">
      {loading.length > 0 && (
        <li>
          <span role="status">{`正在讀取 ${names(loading)} 的結果…`}</span>
        </li>
      )}
      {failed.map((state) => (
        <li className="flex flex-wrap items-center gap-x-3 text-warning" key={state.source}>
          <span>
            {`無法取得 ${OVERLAY_SOURCE_LABELS[state.source]} 的結果：${state.error?.message} (${state.error?.code})`}
          </span>
          <Button onClick={onReload} variant="text">
            {RELOAD_LABEL}
          </Button>
        </li>
      ))}
      {warnings.map((warning) => (
        <li className="text-warning" key={warning}>
          {warning}
        </li>
      ))}
    </ul>
  );
}

/** 已開啟的分析圖層在圖上長什麼樣子。Setup 的圖例跟著它自己的狀態顯示。 */
function OverlayLegend({ layers }: { layers: readonly OverlayLayer[] }) {
  const enabled = ANALYSIS_LAYERS.filter((layer) => layers.includes(layer));
  if (enabled.length === 0) {
    return null;
  }
  return (
    <ul aria-label="圖例" className="flex flex-col gap-0.5 text-small text-muted">
      {enabled.map((layer) => (
        <li key={layer}>{OVERLAY_LAYER_LEGENDS[layer]}</li>
      ))}
    </ul>
  );
}

type OverlayControlsProps = {
  overlay: AnalysisOverlay;
  symbol: string;
  timeframe: Timeframe;
  /** 目前載入的 K 線，用來判斷分析有沒有涵蓋到最後一根。 */
  bars: readonly CandleBar[];
};

type OverlayStatusProps = OverlayControlsProps;

/** 圖層開關下方的狀態：讀取中、沒有分析、讀取失敗，或疊加的來源與說明。 */
function OverlayStatus({ overlay, symbol, timeframe, bars }: OverlayStatusProps) {
  const { view, layers, reload } = overlay;

  switch (view.kind) {
    case "idle":
      return null;
    case "loading":
      return (
        <p className="text-small text-muted" role="status">
          正在讀取最新完成的分析…
        </p>
      );
    case "missing":
      return <MissingAnalysis message={view.message} symbol={symbol} timeframe={timeframe} />;
    case "error":
      return <OverlayError error={view.error} onReload={reload} />;
    case "ready":
      return (
        <>
          <Provenance meta={view.meta} />
          <OverlayNotes bars={bars} layers={layers} onReload={reload} view={view} />
          <OverlayLegend layers={layers} />
        </>
      );
  }
}

/**
 * 圖表上方的分析疊加控制：每一類標記各自的開關、區域的顯示篩選，以及疊加的來源（哪一次分析）與說明；
 * 接著是 Setup 圖層自己的開關與來源（哪一個資料集版本）。
 * 開關的狀態只在這次瀏覽有效。還沒有完成的分析時分析圖層的開關停用，圖上不會畫任何分析標記；
 * Setup 的開關不受影響，因為 Setup 不是來自分析。
 */
export function OverlayControls(props: OverlayControlsProps) {
  const { overlay, symbol, timeframe } = props;
  const isDisabled = overlay.view.kind === "missing";

  return (
    <section aria-label="分析疊加" className="flex flex-col gap-2">
      <ChoiceField
        disabled={isDisabled}
        legend="分析圖層 Overlay"
        name="overlay-layers"
        onChange={overlay.toggleLayer}
        options={LAYER_OPTIONS}
        selected={overlay.layers}
        type="checkbox"
      />
      <ChoiceField
        disabled={isDisabled}
        hint={OVERLAY_FILTERS_HINT}
        legend="標記篩選 Filter"
        name="overlay-filters"
        onChange={overlay.toggleFilter}
        options={FILTER_OPTIONS}
        selected={overlay.filters}
        type="checkbox"
      />
      <ChoiceField
        disabled={isDisabled}
        legend="歷史證據 Evidence"
        name="overlay-rates"
        onChange={overlay.toggleRates}
        options={RATES_OPTIONS}
        selected={overlay.showsRates ? [RATES_OPTION] : []}
        type="checkbox"
      />
      <OverlayStatus {...props} />
      <ChoiceField
        hint={SETUP_LAYER_HINT}
        legend="Setup 圖層 Setup"
        name="overlay-setups"
        onChange={overlay.toggleLayer}
        options={SETUP_OPTIONS}
        selected={overlay.layers}
        type="checkbox"
      />
      <SetupOverlayStatus
        onReload={overlay.reload}
        symbol={symbol}
        timeframe={timeframe}
        view={overlay.setups}
      />
    </section>
  );
}
