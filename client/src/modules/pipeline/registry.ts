import type { ApplicantAction, ApplicantTab } from "@/app/registry-types";

/**
 * The applicant drawer's two composition registries (CONTRACTS 9.5). Other modules plug in by adding
 * a file next to their routes; nobody edits a list here:
 *
 *   modules/<m>/applicantTabs.tsx     export const applicantTabs: ApplicantTab[]
 *   modules/<m>/applicantActions.tsx  export const applicantActions: ApplicantAction[]
 *
 * Tabs appear in the drawer and on the full page in `order`; actions appear in the drawer header,
 * in the grid's bulk bar (when the action gives a `Bulk` component) and in the kanban card menu.
 * Own ids: tabs overview, answers, resume, emails, notes, history; actions move, reject, restore, tag.
 */

type TabModules = Record<string, { applicantTabs?: ApplicantTab[] }>;
type ActionModules = Record<string, { applicantActions?: ApplicantAction[] }>;

function collect<T extends { id: string; order: number }>(
  entries: [string, T[] | undefined][],
  what: string,
  strict: boolean,
): T[] {
  const seen = new Map<string, string>();
  const out: T[] = [];
  const problems: string[] = [];
  for (const [file, items] of entries.sort(([a], [b]) => a.localeCompare(b))) {
    for (const item of items ?? []) {
      const first = seen.get(item.id);
      if (first) {
        problems.push(`Duplicate ${what} id "${item.id}" in ${file} (first in ${first})`);
        continue;
      }
      seen.set(item.id, file);
      out.push(item);
    }
  }
  if (problems.length > 0) {
    const message = `Applicant registry problems:\n- ${problems.join("\n- ")}`;
    if (strict) throw new Error(message);
    console.error(message);
  }
  return out.sort((a, b) => a.order - b.order || a.id.localeCompare(b.id));
}

export function collectTabs(mods: TabModules, strict: boolean): ApplicantTab[] {
  return collect(
    Object.entries(mods).map(([file, m]) => [file, m.applicantTabs]),
    "tab",
    strict,
  );
}

export function collectActions(mods: ActionModules, strict: boolean): ApplicantAction[] {
  return collect(
    Object.entries(mods).map(([file, m]) => [file, m.applicantActions]),
    "action",
    strict,
  );
}

export const registeredTabs: ApplicantTab[] = collectTabs(
  import.meta.glob<{ applicantTabs?: ApplicantTab[] }>("/src/modules/*/applicantTabs.tsx", {
    eager: true,
  }),
  import.meta.env.DEV,
);

export const registeredActions: ApplicantAction[] = collectActions(
  import.meta.glob<{ applicantActions?: ApplicantAction[] }>(
    "/src/modules/*/applicantActions.tsx",
    { eager: true },
  ),
  import.meta.env.DEV,
);
