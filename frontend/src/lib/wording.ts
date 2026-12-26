/** 把一段說明文字換成另一種用語的函式（例如模擬交易把「回測」換成「模擬交易」）。 */
export type Reword = (text: string) => string;

/** 沒有指定用語時，說明文字原樣顯示。 */
export function keepWording(text: string): string {
  return text;
}
