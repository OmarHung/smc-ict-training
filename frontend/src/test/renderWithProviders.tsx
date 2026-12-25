import type { ReactElement, ReactNode } from "react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, type RenderResult } from "@testing-library/react";

/** 以全新的 QueryClient 渲染元件，測試之間不會共用快取。 */
export function renderWithProviders(ui: ReactElement): RenderResult {
  const queryClient = new QueryClient();

  return render(<QueryClientProvider client={queryClient}>{ui}</QueryClientProvider>);
}

export interface QueryTestContext {
  queryClient: QueryClient;
  /** 傳給 `renderHook` 的 `wrapper`。 */
  wrapper: (props: { children: ReactNode }) => ReactElement;
}

/** 測試 hook 用：全新的 QueryClient，以及把它提供給 hook 的 wrapper。 */
export function createQueryTestContext(): QueryTestContext {
  const queryClient = new QueryClient();
  const wrapper = ({ children }: { children: ReactNode }) => (
    <QueryClientProvider client={queryClient}>{children}</QueryClientProvider>
  );

  return { queryClient, wrapper };
}
