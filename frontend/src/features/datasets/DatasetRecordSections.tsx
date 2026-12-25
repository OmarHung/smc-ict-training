import { DETAIL_GRID, DetailItem } from "@/components/DetailList";
import { StatusBadge } from "@/components/StatusBadge";
import { TimeRange } from "@/components/TimeRange";
import { EMPTY_VALUE, formatCount, formatUtcDateTime } from "@/lib/format";
import { DATASET_STATUS_PRESENTATION, QUALITY_STATUS_PRESENTATION } from "@/lib/status";
import type { DatasetVersionDetail, ModuleVersions, QualityCheck } from "@/types/dataset";

import { isDatasetBuilt } from "./datasets";

const LIST_SEPARATOR = "、";
const RECIPE_INDENT = 2;

/** 模組版本的顯示順序：照資料流的先後（規則 → Setup → 特徵 → 標籤 → 資料集）。 */
const MODULE_ORDER = ["rule", "setup", "feature", "label", "dataset"] as const satisfies
  readonly (keyof ModuleVersions)[];

/** 內容雜湊相同代表什麼。 */
const CHECKSUM_NOTE =
  "同樣的配方加上同樣的市場資料，會得到相同的內容雜湊；兩個版本的內容雜湊相同，代表樣本內容完全一樣。";

const UNKNOWN = <span className="text-muted">{EMPTY_VALUE}</span>;

function formatTime(value: string | null): string {
  return value === null ? EMPTY_VALUE : formatUtcDateTime(value);
}

function describeModuleVersions(versions: ModuleVersions): string {
  return MODULE_ORDER.map((name) => `${name} ${versions[name]}`).join(" · ");
}

/** Setup 數與樣本數：建好時才寫入，之前的 0 不是真的 0。 */
function describeCounts(detail: DatasetVersionDetail): string {
  if (!isDatasetBuilt(detail)) {
    return EMPTY_VALUE;
  }
  return `${formatCount(detail.setup_count)} / ${formatCount(detail.sample_count)}`;
}

/** 這個版本是什麼、從哪些資料建的、什麼時候建的。 */
export function SummaryItems({ detail }: { detail: DatasetVersionDetail }) {
  return (
    <dl className={DETAIL_GRID}>
      <DetailItem label="版本編號">
        <span className="figure break-all">{detail.id}</span>
      </DetailItem>
      <DetailItem label="狀態">
        <StatusBadge {...DATASET_STATUS_PRESENTATION[detail.status]} />
      </DetailItem>
      <DetailItem label="說明">{detail.description ?? UNKNOWN}</DetailItem>
      <DetailItem label="標的">
        <span className="figure break-words">
          {detail.symbols.join(LIST_SEPARATOR)} · {detail.exchange}
        </span>
      </DetailItem>
      <DetailItem label="範圍">
        <TimeRange end={detail.range_end} start={detail.range_start} />
      </DetailItem>
      <DetailItem label="Setup 定義">
        <span className="figure break-words">{detail.definitions.join(LIST_SEPARATOR)}</span>
      </DetailItem>
      <DetailItem label="Setup / 樣本">
        <span className="figure">{describeCounts(detail)}</span>
      </DetailItem>
      <DetailItem label="品質檢查結果">
        {detail.quality_status === null ? (
          UNKNOWN
        ) : (
          <StatusBadge {...QUALITY_STATUS_PRESENTATION[detail.quality_status]} />
        )}
      </DetailItem>
      <DetailItem label="嘗試次數">
        <span className="figure">{formatCount(detail.attempts)}</span>
      </DetailItem>
      <DetailItem label="建立">
        <span className="figure">{formatTime(detail.created_at)}</span>
      </DetailItem>
      <DetailItem label="開始執行">
        <span className="figure">{formatTime(detail.started_at)}</span>
      </DetailItem>
      <DetailItem label="結束">
        <span className="figure">{formatTime(detail.finished_at)}</span>
      </DetailItem>
    </dl>
  );
}

/** 用來判斷兩個版本是不是同一份內容的版本號與雜湊。 */
export function ProvenanceItems({ detail }: { detail: DatasetVersionDetail }) {
  return (
    <>
      <dl className={DETAIL_GRID}>
        <DetailItem label="模組版本">
          <span className="figure break-words">{describeModuleVersions(detail.versions)}</span>
        </DetailItem>
        <DetailItem label="配方指紋 recipe_fingerprint">
          <span className="figure break-all">{detail.recipe_fingerprint}</span>
        </DetailItem>
        <DetailItem label="資料版本 source_data_version">
          <span className="figure break-all">{detail.source_data_version ?? EMPTY_VALUE}</span>
        </DetailItem>
        <DetailItem label="內容雜湊 content_checksum">
          <span className="figure break-all">{detail.content_checksum ?? EMPTY_VALUE}</span>
        </DetailItem>
      </dl>
      <p className="text-small text-muted">{CHECKSUM_NOTE}</p>
    </>
  );
}

/** 每一項品質檢查的結果，說明文字原樣顯示後端寫的內容。 */
export function QualityChecks({ checks }: { checks: readonly QualityCheck[] | null }) {
  if (checks === null || checks.length === 0) {
    return <p className="text-muted">這個版本沒有品質檢查的紀錄。</p>;
  }
  return (
    <ul aria-label="品質檢查" className="flex flex-col gap-2">
      {checks.map((check) => (
        <li className="flex flex-wrap items-baseline gap-x-3 gap-y-1" key={check.name}>
          <StatusBadge {...QUALITY_STATUS_PRESENTATION[check.status]} />
          <span className="figure text-ink">{check.name}</span>
          <span className="text-secondary">{check.detail}</span>
        </li>
      ))}
    </ul>
  );
}

/** 後端實際儲存的完整配方（包含沒有填、由後端補上的預設值）。 */
export function RecipeBlock({ recipe }: { recipe: DatasetVersionDetail["recipe"] }) {
  return (
    <pre
      aria-label="這個版本使用的完整配方"
      className="figure max-h-96 overflow-auto rounded-chip bg-ground p-3 text-small text-secondary"
      tabIndex={0}
    >
      {JSON.stringify(recipe, null, RECIPE_INDENT)}
    </pre>
  );
}
