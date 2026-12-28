import { Button } from "@mui/material";
import { Suspense } from "react";
import { Navigate } from "react-router";
import { endSession } from "@/api/hooks/auth";
import { useRegistry } from "@/app/RegistryContext";
import type { Registry } from "@/app/registry";
import { lazyWithRetry } from "@/app/lazyWithRetry";
import { useAuthStore } from "@/shared/auth/authStore";
import { CHANGE_PASSWORD_PATH } from "@/shared/auth/guards";
import { useCompany } from "@/shared/auth/permissions";
import { LoadingScreen, MessageScreen } from "@/shared/components/feedback/Screens";
import { firstPermitted, resolveTo, type Viewer } from "@/shared/layout/navModel";
import { useViewer } from "@/shared/layout/useViewer";

/** Plan wording, "Company access per employee". */
export const NO_COMPANY_MESSAGE =
  "Your account has no company access yet. Contact the administrator.";

function SignOutButton() {
  return <Button onClick={() => endSession("signed_out")}>Sign out</Button>;
}

/** A user with zero companies who is not a technical admin cannot use the app. */
export function NoCompanyAccessPage() {
  return (
    <MessageScreen standalone title="No company access" actions={<SignOutButton />}>
      {NO_COMPANY_MESSAGE}
    </MessageScreen>
  );
}

/**
 * `/` after sign-in: the user's default company, else the first assigned one; a technical admin
 * without companies goes to /admin; nobody with nothing assigned gets in.
 */
export function RootRedirect() {
  const status = useAuthStore((s) => s.status);
  const me = useAuthStore((s) => s.me);
  if (status === "booting") return <LoadingScreen label="Signing you in…" />;
  if (status === "anonymous" || !me) return <Navigate to="/login" replace />;
  if (me.user.mustChangePassword) return <Navigate to={CHANGE_PASSWORD_PATH} replace />;
  const slug =
    me.companies.find((c) => c.slug === me.defaultCompany)?.slug ?? me.companies[0]?.slug;
  if (slug) return <Navigate to={`/c/${slug}/`} replace />;
  if (me.user.isTechnicalAdmin) return <Navigate to="/admin/" replace />;
  return <NoCompanyAccessPage />;
}

/** Home (v1.7) is the company root itself; other first items are redirected to (AS-26). */
const HomePage = lazyWithRetry(() => import("@/modules/home/HomePage"));

/** Where `/c/:company/` lands (AS-26): the first menu item the user may open (Home when permitted). */
export function landingPath(
  reg: Pick<Registry, "nav">,
  viewer: Viewer,
  area: "company" | "admin",
): string | null {
  const item = firstPermitted(reg.nav, area, viewer);
  return item ? resolveTo(item.to, item.area, viewer.slug) : null;
}

function EmptyLanding({ title, children }: { title: string; children: string }) {
  return <MessageScreen title={title}>{children}</MessageScreen>;
}

export function CompanyIndexRedirect() {
  const { company } = useCompany();
  const viewer = useViewer();
  const registry = useRegistry();
  const to = landingPath(registry, viewer, "company");
  if (to === `/c/${company.slug}/`)
    return (
      <Suspense fallback={<LoadingScreen />}>
        <HomePage />
      </Suspense>
    );
  if (to) return <Navigate to={to} replace />;
  return (
    <EmptyLanding title={`Welcome to ${company.name}`}>
      There is nothing here for your role yet. Ask your HR admin for access.
    </EmptyLanding>
  );
}

export function AdminIndexRedirect() {
  const viewer = useViewer();
  const registry = useRegistry();
  const to = landingPath(registry, viewer, "admin");
  if (to) return <Navigate to={to} replace />;
  return (
    <EmptyLanding title="Administration">
      There are no administration screens installed yet.
    </EmptyLanding>
  );
}
