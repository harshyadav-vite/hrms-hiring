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
    <nav aria-label="Primary" className={`flex flex-col py-2 ${collapsed ? "gap-0" : "gap-3"}`}>
      {groups.length === 0 ? (
        <p className={collapsed ? "sr-only" : "px-3 text-ink-3"}>
          No screens are available to you yet.
        </p>
      ) : null}
      {groups.map((group, groupIndex) => {
        const headingId = `nav-${group.section.toLowerCase()}`;
        return (
          // collapsed: the section names are hidden, so a thin rule separates the groups instead
          <div
            key={group.section}
            className={
              collapsed && groupIndex > 0 ? "mx-2 mt-2 border-t border-line pt-2" : undefined
            }
          >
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
            <ul
              aria-labelledby={headingId}
              className={`m-0 list-none p-0 ${collapsed ? "flex flex-col gap-1" : ""}`}
            >
              {group.items.map((item) => {
                const to = resolveTo(item.to, item.area, viewer.slug);
                const link = (
                  <NavLink
                    to={to}
                    onClick={onNavigate}
                    className={({ isActive }) =>
                      [
                        "relative flex items-center gap-2 rounded-ui text-ink-2 no-underline hover:bg-surface-3",
                        // collapsed: a 40 px square target per icon (easier to hit, not cramped)
                        collapsed ? "mx-auto h-10 w-10 justify-center px-0" : "h-8 px-3",
                        isActive ? "bg-surface-3 font-semibold text-brand-text" : "",
                      ].join(" ")
                    }
                  >
                    {({ isActive }) => (
                      <>
                        {isActive ? (
                          <span
                            aria-hidden="true"
                            className={`absolute left-0 w-1 rounded-r bg-accent ${collapsed ? "top-2 h-6" : "top-1 h-6"}`}
                          />
                        ) : null}
                        <Icon name={item.icon} size={collapsed ? 20 : 18} decorative />
                        <span className={collapsed ? "sr-only" : "truncate"}>{item.label}</span>
                      </>
                    )}
                  </NavLink>
                );
                return (
                  <li key={item.id} className={collapsed ? "px-0" : "px-1"}>
                    {collapsed ? (
                      // The tooltip wraps a span, not the NavLink: MUI's Tooltip merges the child's
                      // className with clsx, which drops NavLink's className *function*, so the link
                      // lost all its styling when collapsed.
                      <Tooltip title={item.label} placement="right">
                        <span className="block">{link}</span>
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
