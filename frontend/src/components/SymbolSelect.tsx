import { describeSymbol, listExchanges, symbolKey } from "@/lib/marketSymbols";
import type { MarketSymbol } from "@/types/market";

type SymbolSelectProps = {
  /** 來自 `/api/v1/market/symbols` 的標的；選項只有這些。 */
  symbols: readonly MarketSymbol[];
  /** 目前選取的標的（`symbolKey`）。 */
  selectedKey: string;
  onChange: (key: string) => void;
};

/** 單選一個標的的下拉選單；有多個交易所時選項會加上交易所代碼。 */
export function SymbolSelect({ symbols, selectedKey, onChange }: SymbolSelectProps) {
  const showExchange = listExchanges(symbols).length > 1;

  return (
    <label className="flex flex-col">
      <span className="mb-2 text-small text-muted">標的</span>
      <select
        className="figure h-control cursor-pointer rounded-chip border border-control bg-ground px-3 text-ink hover:border-muted"
        onChange={(event) => onChange(event.target.value)}
        value={selectedKey}
      >
        {symbols.map((symbol) => (
          <option key={symbolKey(symbol)} value={symbolKey(symbol)}>
            {describeSymbol(symbol, showExchange)}
          </option>
        ))}
      </select>
    </label>
  );
}
