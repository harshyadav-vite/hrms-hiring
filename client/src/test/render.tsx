import { ThemeProvider } from "@mui/material/styles";
import { QueryClientProvider } from "@tanstack/react-query";
import { render, type RenderResult } from "@testing-library/react";
import { useState, type ReactElement, type ReactNode } from "react";
import { MemoryRouter, Route, Routes } from "react-router";
import { createQueryClient, setQueryClient } from "@/app/queryClient";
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
      <ThemeProvider theme={muiTheme}>{children}</ThemeProvider>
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
