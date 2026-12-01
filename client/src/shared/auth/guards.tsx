import { Button } from "@mui/material";
import { useEffect, type ReactNode } from "react";
import { Link, Navigate, Outlet, useLocation, useParams } from "react-router";
import { endSession } from "@/api/hooks/auth";
import { LoadingScreen, MessageScreen } from "@/shared/components/feedback/Screens";
import { useUiStore } from "@/shared/store/ui";
import { useAuthStore } from "./authStore";
import { useMaybeMe } from "./permissions";

/** Only same-site paths may be used as a post-login destination (no open redirect). */
export function safeNextPath(next: string | null | undefined): string | null {
  if (!next || !next.startsWith("/") || next.startsWith("//")) return null;
  // Browsers drop tabs and newlines inside a URL ("/<TAB>/evil" becomes "//evil") and read a backslash
  // as a slash, so control characters and backslashes are refused outright.
  // eslint-disable-next-line no-control-regex
  if (/[\u0000-\u001f\u007f\\]/.test(next)) return null;
  try {
    const parsed = new URL(next, window.location.origin);
    if (parsed.origin !== window.location.origin) return null;
  } catch {
    return null;
  }
  return next;
}

export const CHANGE_PASSWORD_PATH = "/change-password";

/**
 * Authentication guard for the whole staff tree: boot spinner, then login (remembering where the
 * user was going, path only: no query string, which could hold a search term), then the forced
 * password change of a first login (C08).
 */
export function ProtectedRoute({ children }: { children?: ReactNode }) {
  const status = useAuthStore((s) => s.status);
  const mustChange = useAuthStore((s) => s.me?.user.mustChangePassword ?? false);
  const location = useLocation();
  if (status === "booting") return <LoadingScreen label="Signing you in…" />;
  if (status === "anonymous") {
    const next = location.pathname === "/" ? "" : `?next=${encodeURIComponent(location.pathname)}`;
    return <Navigate to={`/login${next}`} replace />;
  }
  if (mustChange) return <Navigate to={CHANGE_PASSWORD_PATH} replace />;
  return <>{children ?? <Outlet />}</>;
}

/** 403 for a company in the URL that is not assigned to the user: refused, never silently switched. */
export function CompanyAccessDeniedPage() {
  const me = useMaybeMe();
  const { company } = useParams();
  return (
    <MessageScreen
      standalone
      title="You don't have access to this company"
      actions={
        <>
          {me?.companies.map((c) => (
            <Button key={c.slug} component={Link} to={`/c/${c.slug}/`} variant="outlined">
              Open {c.name}
            </Button>
          ))}
          <Button onClick={() => endSession("signed_out")}>Sign out</Button>
        </>
      }
    >
      Your account is not assigned to <strong>{company}</strong>. If you need it, contact the
      administrator.
    </MessageScreen>
  );
}

/**
 * Wraps `/c/:company/*`. Only assigned companies render; others get the 403 page. Remembers the
 * company so company-less pages (account) keep the sidebar.
 */
export function CompanyGate({ children }: { children?: ReactNode }) {
  const me = useMaybeMe();
  const { company } = useParams();
  const assigned = me?.companies.some((c) => c.slug === company) ?? false;
  const setLastCompany = useUiStore((s) => s.setLastCompany);
  useEffect(() => {
    if (assigned && company) setLastCompany(company);
  }, [assigned, company, setLastCompany]);
  if (!assigned) return <CompanyAccessDeniedPage />;
  return <>{children ?? <Outlet />}</>;
}
