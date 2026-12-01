import { Tooltip } from "@mui/material";
import { useMemo } from "react";
import { NavLink } from "react-router";
import { useRegistry } from "@/app/RegistryContext";
import { Icon } from "@/shared/components/feedback/Icon";
import { groupBySection, resolveTo, visibleNav } from "./navModel";
import { useViewer } from "./useViewer";

/**
 * The left menu: items grouped by section, filtered by the permission keys the user holds in the
 * current company (and admin items by technical-admin status). Collapsed = icons only; the text stays
 * in the accessible name.
 */
export function SidebarNav({
  collapsed,
  onNavigate,
}: {
  collapsed: boolean;
  onNavigate?: () => void;
}) {
  const viewer = useViewer();
  const registry = useRegistry();
  const groups = useMemo(
    () => groupBySection(visibleNav(registry.nav, viewer)),
    [registry, viewer],
  );

  return (
    <nav aria-label="Primary" className="flex flex-col gap-3 py-2">
      {groups.length === 0 ? (
        <p className={collapsed ? "sr-only" : "px-3 text-ink-3"}>
          No screens are available to you yet.
        </p>
      ) : null}
      {groups.map((group) => {
        const headingId = `nav-${group.section.toLowerCase()}`;
        return (
          <div key={group.section}>
            <p
              id={headingId}
              className={
                collapsed
                  ? "sr-only"
                  : "px-3 pb-1 text-xs font-semibold uppercase tracking-wide text-ink-3"
              }
            >
              {group.section}
            </p>
            <ul aria-labelledby={headingId} className="m-0 list-none p-0">
              {group.items.map((item) => {
                const to = resolveTo(item.to, item.area, viewer.slug);
                const link = (
                  <NavLink
                    to={to}
                    onClick={onNavigate}
                    className={({ isActive }) =>
                      [
                        "relative flex h-8 items-center gap-2 rounded-ui text-ink-2 no-underline hover:bg-surface-3",
                        collapsed ? "justify-center px-0" : "px-3",
                        isActive ? "bg-surface-3 font-semibold text-brand-text" : "",
                      ].join(" ")
                    }
                  >
                    {({ isActive }) => (
                      <>
                        {isActive ? (
                          <span
                            aria-hidden="true"
                            className="absolute left-0 top-1 h-6 w-1 rounded-r bg-accent"
                          />
                        ) : null}
                        <Icon name={item.icon} decorative />
                        <span className={collapsed ? "sr-only" : "truncate"}>{item.label}</span>
                      </>
                    )}
                  </NavLink>
                );
                return (
                  <li key={item.id} className="px-1">
                    {collapsed ? (
                      <Tooltip title={item.label} placement="right">
                        {link}
                      </Tooltip>
                    ) : (
                      link
                    )}
                  </li>
                );
              })}
            </ul>
          </div>
        );
      })}
    </nav>
  );
}
