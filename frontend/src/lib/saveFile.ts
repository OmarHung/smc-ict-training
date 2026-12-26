/** 點了下載連結之後，內容要保留多久才釋放。 */
export const RELEASE_DELAY_MS = 60_000;

/**
 * 把已經下載到頁面裡的內容交給瀏覽器存檔（等同使用者點了一個下載連結）。
 * 只能在瀏覽器裡呼叫。
 *
 * - 連結先放進頁面再點：有些瀏覽器不處理不在頁面裡的連結。
 * - 內容過一會兒才釋放：瀏覽器是在點擊之後才去讀取內容的，立刻釋放的話有些瀏覽器會存不到檔案。
 *   瀏覽器拒絕下載（點擊丟出錯誤）時沒有人會來讀，就立刻釋放。
 */
export function saveFile(blob: Blob, filename: string): void {
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = filename;
  link.hidden = true;
  document.body.append(link);
  try {
    link.click();
  } catch (error) {
    URL.revokeObjectURL(url);
    throw error;
  } finally {
    link.remove();
  }
  setTimeout(() => URL.revokeObjectURL(url), RELEASE_DELAY_MS);
}
