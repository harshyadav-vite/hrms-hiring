import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, type RenderResult } from "@testing-library/react";
import axe from "axe-core";
import type { ReactElement, ReactNode } from "react";
import { MemoryRouter, Route, Routes, useLocation } from "react-router";

// Test helpers shared by the U03 component tests (not imported by app code).

export function makeQueryClient(): QueryClient {
  return new QueryClient({
    defaultOptions: {
      queries: { retry: false, staleTime: 0, gcTime: 0 },
      mutations: { retry: false },
    },
  });
}

let lastLocation = "";
/** The current "pathname?search" as seen by the router. */
export function currentUrl(): string {
  return lastLocation;
}

function LocationProbe(): null {
  const loc = useLocation();
  lastLocation = `${loc.pathname}${loc.search}`;
  return null;
}

export interface ProvidersOptions {
  route?: string;
  /** Route pattern; default has the :company param. */
  path?: string;
  queryClient?: QueryClient;
}

export function Providers({
  children,
  route = "/c/vdtc/things",
  path = "/c/:company/*",
  queryClient,
}: ProvidersOptions & { children: ReactNode }): ReactElement {
  const qc = queryClient ?? makeQueryClient();
  return (
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={[route]}>
        <LocationProbe />
        <Routes>
          <Route path={path} element={children} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>
  );
}

export function renderWithProviders(
  ui: ReactElement,
  options: ProvidersOptions = {},
): RenderResult {
  return render(<Providers {...options}>{ui}</Providers>);
}

/** Runs axe on a rendered container and returns the violations (empty array = clean). */
export async function axeViolations(container: Element): Promise<string[]> {
  const result = await axe.run(container, {
    // jsdom has no layout engine: colour contrast and "region" need a real browser (Playwright smoke).
    rules: { "color-contrast": { enabled: false }, region: { enabled: false } },
  });
  return result.violations.map(
    (v) => `${v.id}: ${v.help} (${v.nodes.map((n) => n.target.join(" ")).join(", ")})`,
  );
}
