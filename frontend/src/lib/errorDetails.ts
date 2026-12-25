import { z } from "zod";

/** 後端參數驗證失敗（HTTP 422）時 `error.details` 的格式。 */
const validationDetailsSchema = z.array(
  z.object({
    loc: z.array(z.union([z.string(), z.number()])),
    msg: z.string(),
  }),
);

/** `loc` 的第一段是參數所在的位置（請求的哪一部分），對使用者沒有意義。 */
const REQUEST_PARTS: ReadonlySet<string | number> = new Set(["body", "query", "path"]);

/** 後端自訂的檢查沒過時，pydantic 會在訊息前面加上這段固定的文字。 */
const VALUE_ERROR_PREFIX = "Value error, ";

function describeField(loc: readonly (string | number)[]): string {
  const [first, ...rest] = loc;
  const path = first !== undefined && REQUEST_PARTS.has(first) ? rest : loc;
  return path.join(".");
}

function describeMessage(msg: string): string {
  return msg.startsWith(VALUE_ERROR_PREFIX) ? msg.slice(VALUE_ERROR_PREFIX.length) : msg;
}

/**
 * 把參數驗證錯誤的明細轉成可以直接顯示的文字：
 * 針對某個欄位的寫成 `欄位：原因`，針對整個請求的（例如「start 不可以晚於現在」）只有原因。
 * `details` 是其他格式（或沒有）時回傳空陣列，畫面只顯示錯誤訊息本身。
 */
export function describeErrorDetails(details: unknown): string[] {
  const parsed = validationDetailsSchema.safeParse(details);
  if (!parsed.success) {
    return [];
  }
  return parsed.data.map(({ loc, msg }) => {
    const field = describeField(loc);
    const message = describeMessage(msg);
    return field === "" ? message : `${field}：${message}`;
  });
}
