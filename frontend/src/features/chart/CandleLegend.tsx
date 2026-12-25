import type { ReactNode } from "react";

import { StatusBadge } from "@/components/StatusBadge";
import { formatDecimal, formatFixed, formatUtcMinute } from "@/lib/format";

import type { CandleBar } from "./candleBars";

const MS_PER_SECOND = 1000;

type LegendItemProps = {
  label: string;
  children: ReactNode;
};

function LegendItem({ label, children }: LegendItemProps) {
  return (
    <div className="flex items-baseline gap-1.5">
      <dt className="text-small text-muted">{label}</dt>
      <dd className="figure whitespace-nowrap text-ink">{children}</dd>
    </div>
  );
}

/** 知道 tick size 時依它的小數位數顯示，否則照實顯示後端回傳的數值。 */
function formatPrice(value: number, precision: number | null): string {
  return precision === null ? formatDecimal(value) : formatFixed(value, precision);
}

type CandleLegendProps = {
  bar: CandleBar;
  /** true：游標所在的那一根；false：游標不在圖表上，顯示的是最新的一根。 */
  isHovered: boolean;
  /** 價格的小數位數；合約規格還沒同步時為 null。 */
  pricePrecision: number | null;
  /** 成交量的單位（base asset）；後端沒有提供時不顯示單位。 */
  volumeUnit: string | null;
};

/** 圖表上方的數值列：一根 K 線的時間、開高低收與成交量。 */
export function CandleLegend({ bar, isHovered, pricePrecision, volumeUnit }: CandleLegendProps) {
  return (
    <dl className="flex flex-wrap items-baseline gap-x-5 gap-y-1">
      <LegendItem label={isHovered ? "游標" : "最新"}>
        {formatUtcMinute(bar.time * MS_PER_SECOND)}
      </LegendItem>
      <LegendItem label="O">{formatPrice(bar.open, pricePrecision)}</LegendItem>
      <LegendItem label="H">{formatPrice(bar.high, pricePrecision)}</LegendItem>
      <LegendItem label="L">{formatPrice(bar.low, pricePrecision)}</LegendItem>
      <LegendItem label="C">{formatPrice(bar.close, pricePrecision)}</LegendItem>
      <LegendItem label="成交量">
        {formatDecimal(bar.volume)}
        {volumeUnit !== null && <span className="text-muted"> {volumeUnit}</span>}
      </LegendItem>
      {!bar.isClosed && <StatusBadge label="未收盤" tone="warning" />}
    </dl>
  );
}
