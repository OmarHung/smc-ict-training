export const PAPER_TRADING_HREF = "/paper-trading";

export function paperAccountHref(accountId: string): string {
  return `${PAPER_TRADING_HREF}?account=${encodeURIComponent(accountId)}`;
}
