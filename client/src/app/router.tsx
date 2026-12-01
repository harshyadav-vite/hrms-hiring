import { Outlet, createBrowserRouter, type RouteObject } from "react-router";
import { AdminIndexRedirect, CompanyIndexRedirect, RootRedirect } from "@/app/redirects";
import { RouteErrorBoundary } from "@/app/RouteErrorBoundary";
import { lazyWithRetry } from "@/app/lazyWithRetry";
import { registry, type Registry } from "@/app/registry";
import type { ModuleRoute, RouteArea } from "@/app/registry-types";
import { useAuthStore } from "@/shared/auth/authStore";
import { CompanyGate, ProtectedRoute } from "@/shared/auth/guards";
import {
  holdsPermission,
  useCompanyPermissionSet,
  useHasGlobalAccess,
} from "@/shared/auth/permissions";
import { ForbiddenPage, NotFoundPage } from "@/shared/components/feedback/Screens";
import { AppLayout } from "@/shared/layout/AppLayout";
import { AuthLayout, PrintShell, PublicLayout } from "@/shared/layout/OtherLayouts";
import type { RouteHandle } from "@/shared/layout/RouteAnnouncer";
import type { ReactNode } from "react";

/** Per-route permission check. The server enforces the same keys; this only avoids dead screens. */
function Guarded({
  area,
  permission,
  children,
}: {
  area: RouteArea;
  permission: string | string[] | undefined;
  children: ReactNode;
}) {
  const companyKeys = useCompanyPermissionSet();
  const globalOk = useHasGlobalAccess(permission);
  const allowed = area === "admin" ? globalOk : holdsPermission(companyKeys, permission);
  return allowed ? <>{children}</> : <ForbiddenPage />;
}

/** `/admin/*` is for the technical admin only. */
function AdminGate() {
  const isTechnicalAdmin = useAuthStore((s) => s.me?.user.isTechnicalAdmin ?? false);
  return isTechnicalAdmin ? <Outlet /> : <ForbiddenPage standalone />;
}

function toRoute(route: ModuleRoute): RouteObject {
  const Page = lazyWithRetry(route.load);
  const handle: RouteHandle = { title: route.title };
  const guarded = route.area === "auth" || route.area === "public";
  return {
    path: route.path,
    handle,
    element: guarded ? (
      <Page />
    ) : (
      <Guarded area={route.area} permission={route.permission}>
        <Page />
      </Guarded>
    ),
  };
}

const notFound = (standalone: boolean): RouteObject => ({
  path: "*",
  handle: { title: "Page not found" } satisfies RouteHandle,
  element: <NotFoundPage standalone={standalone} />,
});

/** The chrome stays when a page crashes: errors render inside the layout's content area. */
function inLayout(children: RouteObject[]): RouteObject {
  return {
    element: <AppLayout />,
    children: [{ errorElement: <RouteErrorBoundary />, children }],
  };
}

/**
 * Route tree for a registry (CONTRACTS 9.4). Areas:
 *  auth    -> AuthLayout            /login, /change-password, ...
 *  public  -> PublicLayout          /careers/..., /status/:token
 *  print   -> PrintShell            authenticated, no chrome
 *  company -> AppLayout             /c/:company/<path>   (403 page for a company that is not assigned)
 *  admin   -> AppLayout             /admin/<path>        (technical admin)
 *  staff   -> AppLayout             /account and other company-less staff pages
 */
export function buildRoutes(reg: Registry = registry): RouteObject[] {
  const of = (area: RouteArea) => reg.routes.filter((r) => r.area === area).map(toRoute);
  return [
    {
      path: "/",
      errorElement: <RouteErrorBoundary standalone />,
      children: [
        { index: true, handle: { title: "Home" } satisfies RouteHandle, element: <RootRedirect /> },
        { element: <AuthLayout />, children: of("auth") },
        { element: <PublicLayout />, children: of("public") },
        {
          element: <ProtectedRoute />,
          children: [
            { element: <PrintShell />, children: of("print") },
            {
              path: "c/:company",
              element: <CompanyGate />,
              children: [
                inLayout([
                  {
                    index: true,
                    handle: { title: "Home" } satisfies RouteHandle,
                    element: <CompanyIndexRedirect />,
                  },
                  ...of("company"),
                  notFound(false),
                ]),
              ],
            },
            {
              path: "admin",
              element: <AdminGate />,
              children: [
                inLayout([
                  {
                    index: true,
                    handle: { title: "Administration" } satisfies RouteHandle,
                    element: <AdminIndexRedirect />,
                  },
                  ...of("admin"),
                  notFound(false),
                ]),
              ],
            },
            inLayout(of("staff")),
          ],
        },
        // Typos land on a plain 404 with a way back, not a blank page.
        notFound(true),
      ],
    },
  ];
}

export function createAppRouter() {
  return createBrowserRouter(buildRoutes(registry));
}
