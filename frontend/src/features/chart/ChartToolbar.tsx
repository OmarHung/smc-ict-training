import { ChoiceField } from "@/components/ChoiceField";
import { SymbolSelect } from "@/components/SymbolSelect";
import { TIMEFRAMES, type MarketSymbol, type Timeframe } from "@/types/market";

const TIMEFRAME_OPTIONS = TIMEFRAMES.map((value) => ({ value, label: value }));

const UNCLOSED_VALUE = "include_unclosed";
const UNCLOSED_OPTIONS = [{ value: UNCLOSED_VALUE, label: "顯示尚未收盤的 K 線" }] as const;

type ChartToolbarProps = {
  symbols: readonly MarketSymbol[];
  /** 目前選取的標的（`symbolKey`）。 */
  selectedSymbolKey: string;
  timeframe: Timeframe;
  includeUnclosed: boolean;
  onSymbolChange: (key: string) => void;
  onTimeframeChange: (timeframe: Timeframe) => void;
  onIncludeUnclosedChange: (includeUnclosed: boolean) => void;
};

/** 圖表上方的選項：標的、時間框架，以及要不要顯示尚未收盤的 K 線。 */
export function ChartToolbar({
  symbols,
  selectedSymbolKey,
  timeframe,
  includeUnclosed,
  onSymbolChange,
  onTimeframeChange,
  onIncludeUnclosedChange,
}: ChartToolbarProps) {
  return (
    <div className="flex flex-wrap items-start gap-x-8 gap-y-4 px-card pb-4">
      <SymbolSelect onChange={onSymbolChange} selectedKey={selectedSymbolKey} symbols={symbols} />
      <ChoiceField
        legend="時間框架"
        name="chart-timeframe"
        onChange={onTimeframeChange}
        options={TIMEFRAME_OPTIONS}
        selected={[timeframe]}
        type="radio"
      />
      <ChoiceField
        hint="預設只顯示已收盤的 K 線。"
        legend="未收盤"
        name="chart-unclosed"
        onChange={() => onIncludeUnclosedChange(!includeUnclosed)}
        options={UNCLOSED_OPTIONS}
        selected={includeUnclosed ? [UNCLOSED_VALUE] : []}
        type="checkbox"
      />
    </div>
  );
}
