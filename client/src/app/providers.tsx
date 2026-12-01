import { GlobalStyles, StyledEngineProvider } from "@mui/material";
import { ThemeProvider } from "@mui/material/styles";
import { QueryClientProvider } from "@tanstack/react-query";
import { Component, type ErrorInfo, type ReactNode } from "react";
import { Toaster } from "sonner";
import { getQueryClient } from "@/app/queryClient";
import { ConfirmProvider } from "@/shared/components/confirm/ConfirmProvider";
import { AuthBootstrap } from "@/shared/auth/AuthBootstrap";
import { muiTheme } from "@/theme/muiTheme";

/** Last line of defence: an error above the router (a provider, the router itself). */
class AppErrorBoundary extends Component<{ children: ReactNode }, { failed: boolean }> {
  override state = { failed: false };
  static getDerivedStateFromError(): { failed: boolean } {
    return { failed: true };
  }
  override componentDidCatch(error: Error, info: ErrorInfo): void {
    if (import.meta.env.DEV) console.error(error, info.componentStack);
  }
  override render(): ReactNode {
    if (!this.state.failed) return this.props.children;
    return (
      <main id="main" tabIndex={-1} style={{ padding: 32, textAlign: "center" }}>
        <h1>Something went wrong</h1>
        <p>The app could not start. Reloading usually fixes it.</p>
        <button type="button" onClick={() => window.location.reload()}>
          Reload page
        </button>
      </main>
    );
  }
}

/**
 * Canonical nesting (frontend guide): error boundary, styles, query client, theme, session bootstrap,
 * then the router. The toaster is a sibling so toasts survive route changes.
 */
export function AppProviders({ children }: { children: ReactNode }) {
  return (
    <AppErrorBoundary>
      <StyledEngineProvider enableCssLayer>
        <GlobalStyles styles="@layer theme, base, mui, components, utilities;" />
        <ThemeProvider theme={muiTheme}>
          <QueryClientProvider client={getQueryClient()}>
            <ConfirmProvider>
              <AuthBootstrap>{children}</AuthBootstrap>
            </ConfirmProvider>
            <Toaster position="top-right" closeButton />
          </QueryClientProvider>
        </ThemeProvider>
      </StyledEngineProvider>
    </AppErrorBoundary>
  );
}
