/**
 * 把已經下載到頁面裡的內容交給瀏覽器存檔（等同使用者點了一個下載連結）。
 * 只能在瀏覽器裡呼叫。
 */
export function saveFile(blob: Blob, filename: string): void {
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = filename;
  try {
    link.click();
  } finally {
    URL.revokeObjectURL(url);
  }
}
