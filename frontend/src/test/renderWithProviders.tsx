import type { ReactElement } from "react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, type RenderResult } from "@testing-library/react";

/** 以全新的 QueryClient 渲染元件，測試之間不會共用快取。 */
export function renderWithProviders(ui: ReactElement): RenderResult {
  const queryClient = new QueryClient();

  return render(<QueryClientProvider client={queryClient}>{ui}</QueryClientProvider>);
}
