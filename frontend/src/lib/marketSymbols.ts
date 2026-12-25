import type { MarketSymbol } from "@/types/market";

type SymbolIdentity = Pick<MarketSymbol, "exchange" | "symbol">;

/** 標的在畫面上的識別碼：同一個代碼可能出現在不同交易所。 */
export function symbolKey({ exchange, symbol }: SymbolIdentity): string {
  return `${exchange}:${symbol}`;
}

/** 清單裡出現的交易所，依出現順序、不重複。 */
export function listExchanges(symbols: readonly SymbolIdentity[]): string[] {
  return [...new Set(symbols.map(({ exchange }) => exchange))];
}

/** 標的的顯示名稱；有多個交易所時才需要加上交易所代碼來區分。 */
export function describeSymbol(symbol: SymbolIdentity, showExchange: boolean): string {
  return showExchange ? `${symbol.symbol} · ${symbol.exchange}` : symbol.symbol;
}

/** 使用者選的標的；沒有選（或選的已經不在清單裡）就用清單的第一個。清單是空的回傳 null。 */
export function resolveSymbol(
  symbols: readonly MarketSymbol[],
  selectedKey: string | null,
): MarketSymbol | null {
  return symbols.find((symbol) => symbolKey(symbol) === selectedKey) ?? symbols[0] ?? null;
}
