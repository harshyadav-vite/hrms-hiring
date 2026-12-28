import { Tooltip } from "@mui/material";
import { useId, useMemo, useState } from "react";
import { NavLink, useLocation } from "react-router";
import { SECTION_META } from "@/app/registry";
import type { NavItem, NavSection } from "@/app/registry-types";
import { useRegistry } from "@/app/RegistryContext";
import { Icon } from "@/shared/components/feedback/Icon";
import { useStoredBoolean } from "@/shared/hooks/useStoredBoolean";
import { groupBySection, isUnderItem, matchesQuery, resolveTo, visibleNav } from "./navModel";
import { useViewer } from "./useViewer";

const itemClass = (collapsed: boolean, isActive: boolean) =>
  [
    "relative flex items-center gap-2 rounded-ui text-ink-2 no-underline hover:bg-primary-50",
    // collapsed: a 40 px square target per icon (easier to hit, not cramped)
    collapsed ? "mx-auto h-10 w-10 justify-center px-0" : "h-8 px-3",
    isActive ? "bg-primary-100 font-semibold text-primary-700 hover:bg-primary-100" : "",
  ].join(" ");

function NavEntry({
  item,
  to,
  collapsed,
  onNavigate,
}: {
  item: NavItem;
  to: string;
  collapsed: boolean;
  onNavigate?: (() => void) | undefined;
}) {
  const link = (
    <NavLink
      to={to}
      end={item.to === ""}
      onClick={onNavigate}
      className={({ isActive }) => itemClass(collapsed, isActive)}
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
    <li className={collapsed ? "px-0" : "px-1"}>
      {collapsed ? (
        // The tooltip wraps a span, not the NavLink: MUI's Tooltip merges the child's className with
        // clsx, which drops NavLink's className *function*, so the link lost all its styling.
        <Tooltip title={item.label} placement="right">
          <span className="block">{link}</span>
        </Tooltip>
      ) : (
        link
      )}
    </li>
  );
}

function NavGroup({
  section,
  items,
  collapsed,
  searching,
  slug,
  pathname,
  onNavigate,
  separated,
}: {
  section: NavSection;
  items: NavItem[];
  collapsed: boolean;
  searching: boolean;
  slug: string | null;
  pathname: string;
  onNavigate?: (() => void) | undefined;
  separated: boolean;
}) {
  const meta = SECTION_META[section];
  const uid = useId();
  const headingId = `${uid}-heading`;
  const listId = `${uid}-list`;
  const [storedOpen, setStoredOpen] = useStoredBoolean(`nav:open:${section}`, false);
  const holdsCurrent = items.some((i) => isUnderItem(pathname, resolveTo(i.to, i.area, slug)));
  // Icons-only and search show every item; a group holding the open page never hides it.
  const foldable = meta.collapsible && !collapsed && !searching;
  const open = !foldable || storedOpen || holdsCurrent;

  const heading = !meta.heading ? null : collapsed ? (
    <p id={headingId} className="sr-only">
      {section}
    </p>
  ) : foldable ? (
    <h2 id={headingId} className="m-0 px-1">
      <button
        type="button"
        aria-expanded={open}
        aria-controls={listId}
        disabled={holdsCurrent}
        onClick={() => setStoredOpen(!storedOpen)}
        className="flex h-7 w-full cursor-pointer items-center justify-between rounded-ui border-0 bg-transparent px-2 text-left font-[inherit] text-xs font-semibold text-ink-3 hover:bg-primary-50 disabled:cursor-default disabled:hover:bg-transparent"
      >
        <span>{section}</span>
        <Icon name={open ? "ChevronDown" : "ChevronRight"} size={14} decorative />
      </button>
    </h2>
  ) : (
    <h2 id={headingId} className="m-0 px-3 pb-1 text-xs font-semibold text-ink-3">
      {section}
    </h2>
  );

  return (
    // collapsed: the group names are hidden, so a thin rule separates the groups instead
    <div className={collapsed && separated ? "mx-2 mt-2 border-t border-line pt-2" : undefined}>
      {heading}
      <ul
        id={listId}
        hidden={!open}
        {...(meta.heading ? { "aria-labelledby": headingId } : { "aria-label": "Start" })}
        className={`m-0 list-none p-0 ${collapsed ? "flex flex-col gap-1" : ""}`}
      >
        {items.map((item) => (
          <NavEntry
            key={item.id}
            item={item}
            to={resolveTo(item.to, item.area, slug)}
            collapsed={collapsed}
            onNavigate={onNavigate}
          />
        ))}
      </ul>
    </div>
  );
}

/**
 * The left menu (v1.7): items grouped by task, filtered by the permission keys the user holds in the
 * current company (and admin items by technical-admin status). Daily work comes first; the setup
 * groups fold away (remembered per browser) and open by themselves when they hold the current page.
 * "Find a screen" filters the menu. Collapsed = icons only; the text stays in the accessible name.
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
  const { pathname } = useLocation();
  const [query, setQuery] = useState("");
  const searching = !collapsed && query.trim() !== "";
  const permitted = useMemo(() => visibleNav(registry.nav, viewer), [registry, viewer]);
  const groups = useMemo(
    () => groupBySection(searching ? permitted.filter((i) => matchesQuery(i, query)) : permitted),
    [permitted, searching, query],
  );

  return (
    <nav aria-label="Primary" className={`flex flex-col py-2 ${collapsed ? "gap-0" : "gap-3"}`}>
      {!collapsed && permitted.length > 6 ? (
        <div className="px-2">
          <div className="relative">
            <span className="pointer-events-none absolute left-2 top-1/2 -translate-y-1/2 text-ink-3">
              <Icon name="Search" size={14} decorative />
            </span>
            <input
              type="search"
              aria-label="Find a screen"
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === "Escape") setQuery("");
              }}
              placeholder="Find a screen"
              autoComplete="off"
              className="h-8 w-full rounded-ui border border-line-strong bg-surface pl-7 pr-2 text-sm text-ink-1 placeholder:text-ink-3"
            />
          </div>
        </div>
      ) : null}
      {permitted.length === 0 ? (
        <p className={collapsed ? "sr-only" : "px-3 text-ink-3"}>
          No screens are open to your role yet. Ask your HR admin for access.
        </p>
      ) : null}
      {searching && groups.length === 0 ? (
        <p role="status" className="m-0 px-3 text-ink-3">
          No screens match “{query.trim()}”.
        </p>
      ) : null}
      {groups.map((group, index) => (
        <NavGroup
          key={group.section}
          section={group.section}
          items={group.items}
          collapsed={collapsed}
          searching={searching}
          slug={viewer.slug}
          pathname={pathname}
          onNavigate={onNavigate}
          separated={index > 0}
        />
      ))}
    </nav>
  );
}
