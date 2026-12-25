/** `datetime-local` 的格式：`YYYY-MM-DDTHH:mm`，有些瀏覽器會帶秒數。 */
const LOCAL_DATETIME_PATTERN = /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}(:\d{2})?$/;
const LOCAL_DATETIME_WITHOUT_SECONDS_LENGTH = 16;

/**
 * 把 `datetime-local` 的值當成 UTC，轉成後端要求的帶時區 ISO 8601 時間。
 * 空白或格式不對時回傳 null。
 */
export function parseUtcInput(value: string): string | null {
  if (!LOCAL_DATETIME_PATTERN.test(value)) {
    return null;
  }
  const withSeconds = value.length === LOCAL_DATETIME_WITHOUT_SECONDS_LENGTH ? `${value}:00` : value;
  const iso = `${withSeconds}Z`;
  return Number.isNaN(Date.parse(iso)) ? null : iso;
}

/** 每個欄位的錯誤訊息；沒有錯誤的欄位不會出現。 */
export type FieldErrors<Field extends string> = Partial<Record<Field, string>>;

/** 去掉沒有錯誤的欄位，方便用「是不是空物件」判斷表單能不能送出。 */
export function compactErrors<Field extends string>(
  errors: Partial<Record<Field, string | undefined>>,
): FieldErrors<Field> {
  const entries = Object.entries(errors).filter(([, message]) => message !== undefined);
  return Object.fromEntries(entries) as FieldErrors<Field>;
}

export function hasErrors(errors: Readonly<Record<string, string | undefined>>): boolean {
  return Object.keys(errors).length > 0;
}
