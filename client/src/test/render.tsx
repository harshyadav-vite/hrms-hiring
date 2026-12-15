import { ThemeProvider } from "@mui/material/styles";
import { QueryClientProvider } from "@tanstack/react-query";
import { render, type RenderResult } from "@testing-library/react";
import { useState, type ReactElement, type ReactNode } from "react";
import { MemoryRouter, Route, RouterProvider, Routes, createMemoryRouter } from "react-router";
import { RegistryProvider } from "@/app/RegistryContext";
import type { Registry } from "@/app/registry";
import { buildRoutes } from "@/app/router";
import { createQueryClient, setQueryClient } from "@/app/queryClient";
import { ConfirmProvider } from "@/shared/components/confirm/ConfirmProvider";
import { muiTheme } from "@/theme/muiTheme";
import type { Me } from "@/api/hooks/me";
import { resetAuthStore, signInAs } from "./fixtures";

export interface RenderOptions {
  /** Initial URL, e.g. "/c/vdtc/requisitions". */
  route?: string;
  /** Route pattern the element is mounted on, e.g. "/c/:company/requisitions". Default: match anything. */
  path?: string;
  /** Sign in with this profile (true = makeMe() defaults). Omit/false = anonymous. */
  me?: Me | true | false;
  /** Start in the "booting" state (session restore in progress). */
  booting?: boolean;
}

function Providers({ children }: { children: ReactNode }) {
  const [client] = useState(() => {
    const c = createQueryClient();
    setQueryClient(c);
    return c;
  });
  return (
    <QueryClientProvider client={client}>
      <ThemeProvider theme={muiTheme}>
        <ConfirmProvider>{children}</ConfirmProvider>
      </ThemeProvider>
    </QueryClientProvider>
  );
}

/**
 * Render with the app's providers (query client, MUI theme) inside a memory router.
 * Signed in when `me` is given. For whole-app tests use the real router from `@/app/router`.
 */
export function renderWithProviders(ui: ReactElement, options: RenderOptions = {}): RenderResult {
  if (options.me) signInAs(options.me === true ? undefined : options.me);
  else resetAuthStore(options.booting ? "booting" : "anonymous");
  return render(
    <Providers>
      <MemoryRouter initialEntries={[options.route ?? "/"]}>
        <Routes>
          <Route path={options.path ?? "*"} element={ui} />
        </Routes>
      </MemoryRouter>
    </Providers>,
  );
}

/**
 * Like `renderWithProviders`, but inside a data router (`createMemoryRouter`), as in the app: for
 * screens that use `useBlocker` or other data-router hooks. `router` lets a test navigate and read
 * the location.
 */
export function renderWithDataRouter(
  ui: ReactElement,
  options: RenderOptions = {},
): RenderResult & { router: ReturnType<typeof createMemoryRouter> } {
  if (options.me) signInAs(options.me === true ? undefined : options.me);
  else resetAuthStore(options.booting ? "booting" : "anonymous");
  const router = createMemoryRouter([{ path: options.path ?? "*", element: ui }], {
    initialEntries: [options.route ?? "/"],
  });
  const result = render(
    <Providers>
      <RouterProvider router={router} />
    </Providers>,
  );
  return Object.assign(result, { router });
}

/**
 * Render the real route tree for a registry (use a small fake one) in a memory router, with the
 * layouts, guards and redirects exactly as in the app, minus session bootstrap.
 */
export function renderApp(
  registry: Registry,
  options: Omit<RenderOptions, "path"> = {},
): RenderResult & { router: ReturnType<typeof createMemoryRouter> } {
  if (options.me) signInAs(options.me === true ? undefined : options.me);
  else resetAuthStore(options.booting ? "booting" : "anonymous");
  const router = createMemoryRouter(buildRoutes(registry), {
    initialEntries: [options.route ?? "/"],
  });
  const result = render(
    <Providers>
      <RegistryProvider value={registry}>
        <RouterProvider router={router} />
      </RegistryProvider>
    </Providers>,
  );
  return Object.assign(result, { router });
}
