import { formatPrice } from "../chartFormat";
import { formatBarTime } from "../chartSummary";
import { describeOverlayItem, type DetailFact, type OverlayDetail } from "./overlayDetails";
import type { AnalysisOverlayView } from "./useAnalysisOverlay";
import type { OverlaySelection } from "./useOverlayScene";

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

function DetailCard({ detail }: { detail: OverlayDetail }) {
  return (
    <li className="flex flex-col gap-1 rounded-chip bg-raised px-3 py-2">
      <h4 className="font-medium text-ink">{detail.concept}</h4>
      <FactList facts={detail.rows} />
      <FactGroup facts={detail.basis} title="判斷依據" />
      <FactGroup facts={detail.status} title="狀態" />
    </li>
  );
}

type OverlayDetailPanelProps = {
  view: AnalysisOverlayView;
  /** 使用者點選的位置與那裡的標記；還沒有點選過時為 null。 */
  selection: OverlaySelection | null;
  /** 價格的小數位數；合約規格還沒同步時為 null。 */
  pricePrecision: number | null;
};

/**
 * 圖表下方的標記明細：點選圖表之後，列出那個位置上每個標記的概念、時間、價格、判斷依據與狀態，
 * 以及算出這些標記的規則版本與設定指紋。圖上沒有分析時不顯示。
 */
export function OverlayDetailPanel({ view, selection, pricePrecision }: OverlayDetailPanelProps) {
  if (view.kind !== "ready") {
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
          <p className="figure text-muted">
            {`Rule Version ${view.meta.rule_version} · config_fingerprint ${view.meta.config_fingerprint}`}
          </p>
          <ul aria-label="這個位置的標記" className="flex flex-col gap-2">
            {hits.map((hit) => {
              const detail = describeOverlayItem(hit, pricePrecision);
              return <DetailCard detail={detail} key={detail.key} />;
            })}
          </ul>
        </>
      )}
    </section>
  );
}
