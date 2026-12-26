import { fireEvent, screen } from "@testing-library/react";
import type { Mock } from "vitest";

/** 填一個欄位（輸入框、文字框或選單）。 */
export function fill(label: string | RegExp, value: string): void {
  fireEvent.change(screen.getByLabelText(label), { target: { value } });
}

export function press(name: string): void {
  fireEvent.click(screen.getByRole("button", { name }));
}

/** 送到某個路徑的 POST 的內容；沒有送出時是 undefined，沒有內容時是 null。 */
export function postedBody(fetchMock: Mock, path: string): unknown {
  const call = fetchMock.mock.calls.find(
    ([input, init]) => input === path && init?.method === "POST",
  );
  if (call === undefined) {
    return undefined;
  }
  const body: unknown = call[1]?.body;
  return typeof body === "string" ? JSON.parse(body) : null;
}
