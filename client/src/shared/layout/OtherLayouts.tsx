import { Suspense } from "react";
import { Outlet } from "react-router";
import { apiUrl } from "@/api/apiBase";
import { LoadingScreen } from "@/shared/components/feedback/Screens";
import { usePublicChrome } from "@/shared/store/publicChrome";
import { RouteAnnouncer, SkipLink } from "./RouteAnnouncer";

/**
 * Candidate-facing pages (careers, apply, status): mobile-first, company branding, heading face for
 * h1-h3 (M03, M04). Pages call `usePublicBranding({ companyName, branding })` to set the header.
 */
export function PublicLayout() {
  const companyName = usePublicChrome((s) => s.companyName);
  const logoUrl = usePublicChrome((s) => s.logoUrl);
  return (
    <div className="public-surface flex min-h-dvh flex-col bg-surface">
      <SkipLink />
      <header className="border-b border-line bg-surface">
        <div className="mx-auto flex max-w-4xl items-center gap-3 px-4 py-3">
          {logoUrl ? (
            <img src={apiUrl(logoUrl)} alt="" className="h-8 w-auto max-w-32 object-contain" />
          ) : null}
          <span
            className="text-lg font-semibold text-brand-text"
            style={{ fontFamily: "var(--font-heading)" }}
          >
            {companyName ?? "Careers"}
          </span>
        </div>
      </header>
      <main id="main" tabIndex={-1} className="mx-auto w-full max-w-4xl flex-1 px-4 py-6">
        <Suspense fallback={<LoadingScreen />}>
          <Outlet />
        </Suspense>
      </main>
      <footer className="border-t border-line px-4 py-4 text-center text-xs text-ink-3">
        {companyName ? `${companyName} · ` : ""}Your information is used only for this application.
      </footer>
      <RouteAnnouncer />
    </div>
  );
}

/** Login, password pages: a centred card on a quiet background. */
export function AuthLayout() {
  return (
    <div className="flex min-h-dvh flex-col bg-surface-2">
      <SkipLink />
      <header className="px-6 py-4">
        <p className="m-0 text-base font-semibold text-brand-text">HRMS · Hiring</p>
      </header>
      <main
        id="main"
        tabIndex={-1}
        className="flex flex-1 items-start justify-center px-4 py-8 sm:items-center"
      >
        <div className="w-full max-w-md rounded-lg border border-line bg-surface p-6 shadow-sm">
          <Suspense fallback={<LoadingScreen />}>
            <Outlet />
          </Suspense>
        </div>
      </main>
      <footer className="px-6 py-4 text-center text-xs text-ink-3">Authorised staff only.</footer>
      <RouteAnnouncer />
    </div>
  );
}

/**
 * Print routes: no chrome, white page, A4 from the print stylesheet. U03's PrintLayout component
 * (header logo + name, "Printed by … · Confidential" footer, H15) goes inside the page it renders.
 */
export function PrintShell() {
  return (
    <main
      id="main"
      tabIndex={-1}
      className="mx-auto min-h-dvh max-w-[210mm] bg-surface p-0 text-ink-1"
    >
      <Suspense fallback={<LoadingScreen />}>
        <Outlet />
      </Suspense>
      <RouteAnnouncer />
    </main>
  );
}
