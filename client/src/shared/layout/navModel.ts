import { SECTION_ORDER, type Registry } from "@/app/registry";
import type { ModuleCommand, ModuleRoute, NavItem, NavSection } from "@/app/registry-types";
import { holdsPermission } from "@/shared/auth/permissions";

/** Who is looking at the menu: the company keys they hold and whether they are a technical admin. */
export interface Viewer {
  slug: string | null;
  permissions: ReadonlySet<string>;
  isTechnicalAdmin: boolean;
}

function isAbsolute(to: string): boolean {
  return to.startsWith("/c/") || to === "/admin" || to.startsWith("/admin/");
}

/** Turn a NavItem/command `to` into a router path. Relative values hang off the area root. */
export function resolveTo(to: string, area: "company" | "admin", slug: string | null): string {
  if (isAbsolute(to)) return to;
  const clean = to.replace(/^\/+/, "");
  if (area === "admin") return clean ? `/admin/${clean}` : "/admin/";
  return slug ? (clean ? `/c/${slug}/${clean}` : `/c/${slug}/`) : "/";
}

/** Can this viewer open something that needs `permission` in `area`? */
export function mayOpen(
  area: "company" | "admin",
  permission: string | string[] | undefined,
  viewer: Viewer,
): boolean {
  if (area === "admin") return viewer.isTechnicalAdmin;
  if (!viewer.slug) return false;
  return holdsPermission(viewer.permissions, permission);
}

export function visibleNav(nav: readonly NavItem[], viewer: Viewer): NavItem[] {
  return nav.filter((item) => mayOpen(item.area, item.permission, viewer));
}

export interface NavGroup {
  section: NavSection;
  items: NavItem[];
}

/** Sidebar structure: sections in fixed order, items in registered order, empty sections dropped. */
export function groupBySection(items: readonly NavItem[]): NavGroup[] {
  return SECTION_ORDER.map((section) => ({
    section,
    items: items.filter((i) => i.section === section),
  })).filter((g) => g.items.length > 0);
}

/**
 * Is `pathname` inside the screen a menu item opens? Compares the first path segment after the area
 * root, or the first two for `settings/...` screens, so `settings/masters/skills` counts as inside
 * the Masters item (`settings/masters/departments`) and `jobs/12/build` as inside Jobs.
 */
export function isUnderItem(pathname: string, itemPath: string): boolean {
  const root = (p: string) => {
    const m = /^\/(c\/[^/]+|admin)\/?(.*)$/.exec(p);
    if (!m) return null;
    const rest = (m[2] ?? "").split("/").filter(Boolean);
    const keep = rest[0] === "settings" ? 2 : 1;
    return `${m[1]}/${rest.slice(0, keep).join("/")}`;
  };
  const a = root(pathname);
  const b = root(itemPath);
  return (
    a !== null && b !== null && a === b && b.split("/").length > (b.startsWith("admin") ? 1 : 2)
  );
}

/** "Find a screen": every word of the query must appear in the item's label or group name. */
export function matchesQuery(item: NavItem, query: string): boolean {
  const hay = `${item.label} ${item.section}`.toLowerCase();
  return query
    .toLowerCase()
    .split(/\s+/)
    .filter(Boolean)
    .every((w) => hay.includes(w));
}

/** AS-26: the landing page is the first menu item the user may open. */
export function firstPermitted(
  nav: readonly NavItem[],
  area: "company" | "admin",
  viewer: Viewer,
): NavItem | null {
  return (
    visibleNav(
      nav.filter((n) => n.area === area),
      viewer,
    )[0] ?? null
  );
}

export interface PaletteEntry {
  id: string;
  label: string;
  hint: string;
  to?: string;
  run?: () => void;
}

/** Everything Ctrl+K can reach: permitted nav items and permitted module commands. */
export function paletteEntries(
  registry: Pick<Registry, "nav" | "commands">,
  viewer: Viewer,
): PaletteEntry[] {
  const fromNav: PaletteEntry[] = visibleNav(registry.nav, viewer).map((item) => ({
    id: `nav:${item.id}`,
    label: item.label,
    hint: item.section,
    to: resolveTo(item.to, item.area, viewer.slug),
  }));
  const fromCommands: PaletteEntry[] = registry.commands
    .filter((c: ModuleCommand) => holdsPermission(viewer.permissions, c.permission))
    .map((c) => {
      const entry: PaletteEntry = { id: `cmd:${c.id}`, label: c.label, hint: "Command" };
      if (c.to !== undefined) entry.to = resolveTo(c.to, "company", viewer.slug);
      if (c.run) entry.run = c.run;
      return entry;
    });
  return [...fromNav, ...fromCommands];
}

/**
 * Where to go when the user switches company: keep the current section (first path segment after
 * /c/<company>/, e.g. "jobs" or "settings/smtp") if the new company has a plain route for it and the
 * user may open it there,
 * otherwise the new company's start page.
 */
export function switchCompanyPath(args: {
  pathname: string;
  newSlug: string;
  routes: readonly ModuleRoute[];
  newCompanyPermissions: ReadonlySet<string>;
}): string {
  const { pathname, newSlug, routes, newCompanyPermissions } = args;
  const rest = pathname
    .replace(/^\/c\/[^/]+\/?/, "")
    .split("/")
    .filter(Boolean);
  // Longest leading run of segments that is a plain (parameter-free) company list route.
  for (let n = rest.length; n >= 1; n--) {
    const candidate = rest.slice(0, n).join("/");
    const route = routes.find((r) => r.area === "company" && r.path === candidate);
    if (route && holdsPermission(newCompanyPermissions, route.permission)) {
      return `/c/${newSlug}/${candidate}`;
    }
  }
  return `/c/${newSlug}/`;
}
