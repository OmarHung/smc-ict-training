import { cleanup } from "@testing-library/react";
import { afterEach } from "vitest";

// 沒有開啟 vitest 的全域 API，Testing Library 不會自動清理，這裡統一在每個測試之後卸載元件。
afterEach(() => {
  cleanup();
});
