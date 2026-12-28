import type { ModuleCommand, ModuleRoute, NavItem, NavSection } from "./registry-types";

export interface Registry {
  routes: ModuleRoute[];
  nav: NavItem[];
  commands: ModuleCommand[];
}

type Loaded<K extends string, T> = Record<string, Partial<Record<K, T[]>>>;

export interface RegistryInput {
  /** `import.meta.glob("/src/modules/*\/routes.tsx", { eager: true })` or a test double. */
  routes: Loaded<"routes", ModuleRoute>;
  nav: Loaded<"navItems", NavItem>;
  commands: Loaded<"commands", ModuleCommand>;
}

/** Daily work first; the groups people open now and then come last and fold away. */
export const SECTION_ORDER: readonly NavSection[] = [
  "Main",
  "Hiring",
  "Interviews",
  "Hiring setup",
  "Company and messages",
  "Administration",
];

/** How each menu group is shown: a visible heading, and whether it folds away. */
export const SECTION_META: Readonly<
  Record<NavSection, { heading: boolean; collapsible: boolean }>
> = {
  Main: { heading: false, collapsible: false },
  Hiring: { heading: true, collapsible: false },
  Interviews: { heading: true, collapsible: false },
  "Hiring setup": { heading: true, collapsible: true },
  "Company and messages": { heading: true, collapsible: true },
  Administration: { heading: true, collapsible: true },
};

function sectionRank(s: NavSection): number {
  const i = SECTION_ORDER.indexOf(s);
  return i === -1 ? SECTION_ORDER.length : i;
}

/**
 * Collect module registrations. Duplicate route paths (same area + path) and duplicate nav/command ids
 * are programming errors: they throw when `strict` (development and tests), otherwise the first
 * registration wins and the clash is logged.
 */
export function buildRegistry(input: RegistryInput, options: { strict: boolean }): Registry {
  const problems: string[] = [];

  const routes: ModuleRoute[] = [];
  const seenRoutes = new Map<string, string>();
  for (const [file, mod] of Object.entries(input.routes).sort(([a], [b]) => a.localeCompare(b))) {
    for (const route of mod.routes ?? []) {
      const key = `${route.area}:${route.path}`;
      const first = seenRoutes.get(key);
      if (first) {
        problems.push(`Duplicate route ${key} in ${file} (first registered in ${first})`);
        continue;
      }
      seenRoutes.set(key, file);
      routes.push(route);
    }
  }

  const nav: NavItem[] = [];
  const seenNav = new Map<string, string>();
  for (const [file, mod] of Object.entries(input.nav).sort(([a], [b]) => a.localeCompare(b))) {
    for (const item of mod.navItems ?? []) {
      const first = seenNav.get(item.id);
      if (first) {
        problems.push(
          `Duplicate nav item id "${item.id}" in ${file} (first registered in ${first})`,
        );
        continue;
      }
      seenNav.set(item.id, file);
      nav.push(item);
    }
  }
  nav.sort(
    (a, b) =>
      sectionRank(a.section) - sectionRank(b.section) ||
      a.order - b.order ||
      a.label.localeCompare(b.label),
  );

  const commands: ModuleCommand[] = [];
  const seenCommands = new Map<string, string>();
  for (const [file, mod] of Object.entries(input.commands).sort(([a], [b]) => a.localeCompare(b))) {
    for (const command of mod.commands ?? []) {
      const first = seenCommands.get(command.id);
      if (first) {
        problems.push(
          `Duplicate command id "${command.id}" in ${file} (first registered in ${first})`,
        );
        continue;
      }
      seenCommands.set(command.id, file);
      commands.push(command);
    }
  }

  if (problems.length > 0) {
    const message = `Registry problems:\n- ${problems.join("\n- ")}`;
    if (options.strict) throw new Error(message);
    console.error(message);
  }
  return { routes, nav, commands };
}

/** The app's registry, built from every module on disk. */
export const registry: Registry = buildRegistry(
  {
    routes: import.meta.glob<{ routes?: ModuleRoute[] }>("/src/modules/*/routes.tsx", {
      eager: true,
    }),
    nav: import.meta.glob<{ navItems?: NavItem[] }>("/src/modules/*/nav.ts", { eager: true }),
    commands: import.meta.glob<{ commands?: ModuleCommand[] }>("/src/modules/*/commands.ts", {
      eager: true,
    }),
  },
  { strict: import.meta.env.DEV },
);
