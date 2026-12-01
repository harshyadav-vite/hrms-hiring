import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { type RenderResult } from "@testing-library/react";
import { useState, type ReactElement, type ReactNode } from "react";
import { MemoryRouter, Route, Routes, useLocation } from "react-router";
import { renderWithProviders as renderApp } from "@/test/render";
import { makeMe, signInAs } from "@/test/fixtures";

// Test helpers shared by the U03 tests (not imported by app code). Components render through the
// shell's `src/test/render` (theme, confirm provider, query client, signed-in user); `Providers` is a
// lighter wrapper for renderHook.

export { axeViolations } from "@/test/axe";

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

export function LocationProbe(): null {
  const loc = useLocation();
  lastLocation = `${loc.pathname}${loc.search}`;
  return null;
}

export interface ProvidersOptions {
  route?: string;
  /** Route pattern; default has the :company param. */
  path?: string;
}

/** Signed in as the default test user (company vdtc) inside a memory router and a query client. */
export function Providers({
  children,
  route = "/c/vdtc/things",
  path = "/c/:company/*",
  queryClient,
}: ProvidersOptions & { children: ReactNode; queryClient?: QueryClient }): ReactElement {
  const [client] = useState(() => {
    signInAs(makeMe());
    return queryClient ?? makeQueryClient();
  });
  return (
    <QueryClientProvider client={client}>
      <MemoryRouter initialEntries={[route]}>
        <LocationProbe />
        <Routes>
          <Route path={path} element={children} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>
  );
}

/** Render a component inside the shell's providers, signed in, at `route` (default /c/vdtc/things). */
export function renderWithProviders(
  ui: ReactElement,
  options: ProvidersOptions = {},
): RenderResult {
  return renderApp(
    <>
      <LocationProbe />
      {ui}
    </>,
    { me: true, route: options.route ?? "/c/vdtc/things", path: options.path ?? "/c/:company/*" },
  );
}
