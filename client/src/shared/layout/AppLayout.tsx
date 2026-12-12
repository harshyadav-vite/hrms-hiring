import { Drawer, useMediaQuery } from "@mui/material";
import { Suspense, useEffect, useState } from "react";
import { Outlet } from "react-router";
import { useMeSync } from "@/api/hooks/me";
import { useCurrentCompany, useMe } from "@/shared/auth/permissions";
import { LoadingScreen } from "@/shared/components/feedback/Screens";
import { useUiStore } from "@/shared/store/ui";
import { applyBranding } from "@/theme/branding";
import { CommandPalette } from "./CommandPalette";
import { RouteAnnouncer, SkipLink } from "./RouteAnnouncer";
import { SidebarNav } from "./Sidebar";
import { TopBar } from "./TopBar";

/**
 * Staff shell (M01): top bar, collapsible left menu, one <main>. The menu collapses to icons on
 * tablets and becomes a drawer on phones. Company branding is applied while a company is open.
 */
export function AppLayout() {
  const me = useMe();
  const company = useCurrentCompany();
  const isPhone = useMediaQuery("(max-width:639px)");
  const isTablet = useMediaQuery("(max-width:1023px)");
  const preferCollapsed = useUiStore((s) => s.sidebarCollapsed);
  const toggleSidebar = useUiStore((s) => s.toggleSidebar);
  const [drawerOpen, setDrawerOpen] = useState(false);
  const collapsed = !isPhone && (preferCollapsed || isTablet);
  useMeSync(me.pollSeconds);

  const primary = company?.branding.primary;
  const accent = company?.branding.accent;
  const headingFont = company?.branding.headingFont;
  const bodyFont = company?.branding.bodyFont;
  useEffect(() => {
    applyBranding({
      ...(primary ? { primary } : {}),
      ...(accent ? { accent } : {}),
      ...(headingFont ? { headingFont } : {}),
      ...(bodyFont ? { bodyFont } : {}),
    });
    return () => applyBranding(null);
  }, [primary, accent, headingFont, bodyFont]);

  return (
    <div className="flex h-dvh flex-col">
      <SkipLink />
      <TopBar
        collapsed={collapsed}
        isPhone={isPhone}
        onToggleMenu={() => (isPhone ? setDrawerOpen(true) : toggleSidebar())}
      />
      <div className="flex min-h-0 flex-1">
        {isPhone ? (
          <Drawer
            open={drawerOpen}
            onClose={() => setDrawerOpen(false)}
            slotProps={{ paper: { sx: { width: 260 } } }}
          >
            <SidebarNav collapsed={false} onNavigate={() => setDrawerOpen(false)} />
          </Drawer>
        ) : (
          // Fixed width (64 px collapsed, 240 px open); only vertical scrolling. The scrollbar gutter is
          // reserved so a classic Windows scrollbar never squeezes the items into a sideways scroll.
          <aside
            className={`relative shrink-0 overflow-y-auto overflow-x-hidden border-r border-line bg-surface-2 [scrollbar-gutter:stable] [scrollbar-width:thin] ${collapsed ? "w-16" : "w-60"}`}
          >
            <SidebarNav collapsed={collapsed} />
          </aside>
        )}
        {/* `relative`: absolutely positioned helpers inside a page (sr-only file inputs, labels) take
            the scroll area as their containing block, so they cannot stretch the window below the
            frame and make the whole page scroll. */}
        <main id="main" tabIndex={-1} className="relative min-w-0 flex-1 overflow-auto p-4">
          <Suspense fallback={<LoadingScreen />}>
            <Outlet />
          </Suspense>
        </main>
      </div>
      <RouteAnnouncer />
      <CommandPalette />
    </div>
  );
}
