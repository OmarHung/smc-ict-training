import { formatPrice } from "../chartFormat";
import { formatBarTime } from "../chartSummary";
import { EvidenceBlock } from "./EvidenceBlock";
import { describeOverlayItem, type DetailFact, type OverlayDetail } from "./overlayDetails";
import type { OverlayItem } from "./overlayItems";
import type { EvidenceScope } from "./patternEvidence";
import type { AnalysisOverlayView } from "./useAnalysisOverlay";
import type { OverlaySelection } from "./useOverlayScene";
import type { SetupOverlayView } from "./useSetupOverlay";

type FactListProps = {
  facts: readonly DetailFact[];
};

function FactList({ facts }: FactListProps) {
  return (
    <dl className="flex flex-wrap items-baseline gap-x-5 gap-y-1">
      {facts.map((fact) => (
        <div className="flex items-baseline gap-1.5" key={fact.label}>
          <dt className="text-muted">{fact.label}</dt>
          <dd className="figure text-ink">{fact.value}</dd>
        </div>
      ))}
    </dl>
  );
}

type FactGroupProps = FactListProps & {
  title: string;
};

/** 一組有標題的欄位；沒有內容的群組（例如事件沒有狀態）不顯示。 */
function FactGroup({ title, facts }: FactGroupProps) {
  if (facts.length === 0) {
    return null;
  }
  return (
    <div className="flex flex-wrap items-baseline gap-x-5 gap-y-1">
      <p className="text-secondary">{title}</p>
      <FactList facts={facts} />
    </div>
  );
}

/**
 * Setup 成立之後才發生的事：標籤與失效。用琥珀色的邊線與說明和上面的內容分開，
 * 避免被誤認為是成立當下就知道的條件。沒有事後資訊的標記（分析的標記）不顯示。
 */
function HindsightGroup({ facts }: FactListProps) {
  if (facts.length === 0) {
    return null;
  }
  return (
    <div className="mt-1 flex flex-col gap-1 border-l-2 border-warning pl-3">
      <div className="flex flex-wrap items-baseline gap-x-5 gap-y-1">
        <p className="font-medium text-warning">成立之後才發生（事後資訊）</p>
        <FactList facts={facts} />
      </div>
      <p className="text-muted">
        這些是 Setup 成立之後才知道的結果，不是成立當下已知的條件，只能用來事後檢視。
      </p>
    </div>
  );
}

function DetailCard({ detail }: { detail: OverlayDetail }) {
  return (
    <li className="flex flex-col gap-1 rounded-chip bg-raised px-3 py-2">
      <h4 className="font-medium text-ink">{detail.concept}</h4>
      <FactList facts={detail.rows} />
      {detail.evidence !== undefined && <EvidenceBlock evidence={detail.evidence} />}
      <FactGroup facts={detail.basis} title="判斷依據" />
      <FactGroup facts={detail.status} title="狀態" />
      <HindsightGroup facts={detail.hindsight ?? []} />
    </li>
  );
}

type SourcesProps = {
  view: AnalysisOverlayView;
  setups: SetupOverlayView;
  hits: readonly OverlayItem[];
};

/**
 * 被點到的標記是用什麼算出來的：分析的標記來自某個規則版本與設定，Setup 來自某個資料集版本。
 * 只列出這次點選實際用到的來源。
 */
function HitSources({ view, setups, hits }: SourcesProps) {
  const hasSetupHit = hits.some((hit) => hit.kind === "setup");
  const hasAnalysisHit = hits.some((hit) => hit.kind !== "setup");

  return (
    <>
      {hasAnalysisHit && view.kind === "ready" && (
        <p className="figure text-muted">
          {`Rule Version ${view.meta.rule_version} · config_fingerprint ${view.meta.config_fingerprint}`}
        </p>
      )}
      {hasSetupHit && setups.kind === "ready" && (
        <p className="figure text-muted">
          {`資料集 ${setups.meta.dataset} v${setups.meta.dataset_version}` +
            ` · Setup Version ${setups.meta.setup_version}` +
            ` · Label Version ${setups.meta.label_version}` +
            ` · recipe_fingerprint ${setups.meta.recipe_fingerprint}`}
        </p>
      )}
    </>
  );
}

type OverlayDetailPanelProps = {
  view: AnalysisOverlayView;
  /** Setup 圖層的狀態；它有內容時，沒有分析也會顯示這個面板。 */
  setups: SetupOverlayView;
  /** 使用者點選的位置與那裡的標記；還沒有點選過時為 null。 */
  selection: OverlaySelection | null;
  /** 價格的小數位數；合約規格還沒同步時為 null。 */
  pricePrecision: number | null;
  /** 圖上的標的與時間框架，決定要顯示哪一組歷史證據。 */
  scope: EvidenceScope;
};

/**
 * 圖表下方的標記明細：點選圖表之後，列出那個位置上每個標記的概念、時間、價格、判斷依據與狀態，
 * 以及算出這些標記的規則版本與設定指紋；Setup 另外列出它來自哪個資料集版本，
 * 標籤與失效則標示為成立之後才發生的事後資訊。圖上既沒有分析、也沒有 Setup 時不顯示。
 */
export function OverlayDetailPanel({
  view,
  setups,
  selection,
  pricePrecision,
  scope,
}: OverlayDetailPanelProps) {
  if (view.kind !== "ready" && setups.kind !== "ready") {
    return null;
  }
  if (selection === null) {
    return (
      <section aria-label="標記明細" className="text-small text-muted">
        點選圖表上的 K 線，查看那個位置的分析標記明細。
      </section>
    );
  }
  const { click, hits } = selection;
  const position = `${formatBarTime(click.time)}，價格 ${formatPrice(click.price, pricePrecision)}`;

  return (
    <section aria-label="標記明細" className="flex flex-col gap-2 text-small">
      <p className="text-secondary">{`點選的位置：${position}`}</p>
      {hits.length === 0 ? (
        <p className="text-muted" role="status">
          這個位置沒有已開啟圖層的標記。
        </p>
      ) : (
        <>
          <HitSources hits={hits} setups={setups} view={view} />
          <ul aria-label="這個位置的標記" className="flex flex-col gap-2">
            {hits.map((hit) => {
              const detail = describeOverlayItem(hit, pricePrecision, scope);
              return <DetailCard detail={detail} key={detail.key} />;
            })}
          </ul>
        </>
      )}
    </section>
  );
}
