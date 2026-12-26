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

/** 一般的十進位寫法：可以有負號與小數點，不接受 `0x10`、`1e3`、`Infinity` 這些 `Number()` 會讀成數值的寫法。 */
const PLAIN_DECIMAL_PATTERN = /^-?(\d+(\.\d+)?|\.\d+)$/;

/**
 * 把使用者輸入的文字讀成數值；前後的空白會忽略，不是一般十進位寫法時回傳 null。
 * 不直接用 `Number()`：它會把 `0x2710` 讀成 10000、`1e1` 讀成 10，使用者看到的與送出的不一樣。
 */
export function parseDecimalInput(text: string): number | null {
  const trimmed = text.trim();
  return PLAIN_DECIMAL_PATTERN.test(trimmed) ? Number(trimmed) : null;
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

/** 整數欄位的檢查結果：`value` 是讀到的數值；不合規則時 `error` 說明允許的範圍。 */
export type CountInput = { value: number; error?: undefined } | { value: null; error: string };

/** 讀一個有上下限的整數；可以用千分位的逗號（`3,000,000`）。 */
export function parseCountInput(text: string, min: number, max: number): CountInput {
  const value = parseDecimalInput(text.replaceAll(",", ""));
  if (value === null || !Number.isInteger(value) || value < min || value > max) {
    const range = `${min.toLocaleString("en-US")} 到 ${max.toLocaleString("en-US")}`;
    return { value: null, error: `請填 ${range} 的整數。` };
  }
  return { value };
}

/** 工作名稱的規則，與後端的 `BACKTEST_NAME_PATTERN` 相同。 */
const JOB_NAME_PATTERN = /^[A-Za-z0-9][A-Za-z0-9_.-]{0,63}$/;

/** 名稱不合規則時的說明；合規則時是 undefined。 */
export function validateJobName(name: string): string | undefined {
  return JOB_NAME_PATTERN.test(name.trim())
    ? undefined
    : "請用英文、數字、底線、點或連字號，以英文或數字開頭，最多 64 個字。";
}
