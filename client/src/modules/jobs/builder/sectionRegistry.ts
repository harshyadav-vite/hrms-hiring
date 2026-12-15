import type { JobBuilderSection, JobBuilderTab } from "@/app/registry-types";

/**
 * THE REGISTRATION POINT OF THE JOB BUILDER (CONTRACTS 9.5, hosted by U12).
 *
 * A module adds a section to a tab of the builder by creating `modules/<m>/jobBuilderSections.tsx`
 * that exports `jobBuilderSections: JobBuilderSection[]` (type from `@/app/registry-types`):
 *
 *     export const jobBuilderSections: JobBuilderSection[] = [
 *       { id: "form", tab: "form", order: 10, title: "Application form", permission: "forms.edit",
 *         Component: FormSection, Preview: FormPreview },
 *     ];
 *
 * Nothing else is edited: this file collects every such file with `import.meta.glob`. Rules:
 *  - `id` is unique across all modules (a duplicate throws in development and tests; in production
 *    the first registration wins and the clash is logged).
 *  - `tab` is one of `details | form | test-set | panel | documents | offer-settings`. The six tabs
 *    and their order are fixed by the host (`BUILDER_TABS`); a tab with no section shows "Nothing
 *    here yet".
 *  - Sections in one tab render in ascending `order`. U12 uses: details 10 (job details, tab 1),
 *    panel 10 (panel / scoring / rounds, tab 4), offer-settings 50 (default sender, visibility,
 *    one application per email, confirmation message, tab 6). Use `order` below 50 for an offer
 *    template section so it sits above the settings block.
 *  - `permission` (any-of keys): a section the viewer lacks is not rendered, nor its `Preview`.
 *  - `Component` receives `{ company, jobId, job, readOnly, onDirtyChange }`. `readOnly` is true when
 *    the post is in a state that forbids edits (in review, closed, archived) or the viewer cannot edit.
 *    Call `onDirtyChange(true)` while there are unsaved edits, `false` once saved; the host shows the
 *    autosave indicator. The host asks "You have unsaved changes on this tab" (Stay / Discard / Save)
 *    before Next, Back, the tab strip or leaving the builder ONLY for sections that call the optional
 *    `onBlockingChange(reason)` with a non-null reason: use it for edits that are not saved when the
 *    section unmounts (review-gated edits, a stale write). A section that can store those edits on
 *    request also calls `useBuilder().registerBlockingSave(id, saveFn)` to get the "Save" button.
 *    Edits that autosave on unmount are not blocking. Save through your own API hook; after a save call
 *    `queryClient.invalidateQueries({ queryKey: ["jobs", company, "detail", jobId] })` (or set the data)
 *    so the header, readiness and preview refresh.
 *  - `Preview` (optional) receives the same props and renders in the right-hand "Candidate preview"
 *    pane below the job-details preview, in `tab` then `order` order.
 *  - Editing a public part of an approved/published/paused post (title, description, salary, form)
 *    must call the server's re-review rule itself (U12 does for tab 1, U13 for the form).
 *
 * Sections must not import each other or U12 internals; the types above and `useJob` / `JobDetail`
 * from `@/api/hooks/jobs` are the whole interface.
 */

export interface BuilderTabDef {
  id: JobBuilderTab;
  /** "Details", shown after the tab number. */
  label: string;
  /** Plan tab table: only tabs 1 and 2 are ever shown to candidates. */
  audience: "Public" | "Team only";
}

export const BUILDER_TABS: readonly BuilderTabDef[] = [
  { id: "details", label: "Job details", audience: "Public" },
  { id: "form", label: "Application form", audience: "Public" },
  { id: "test-set", label: "Test set", audience: "Team only" },
  { id: "panel", label: "Panel and scoring", audience: "Team only" },
  { id: "documents", label: "Documents", audience: "Team only" },
  { id: "offer-settings", label: "Offer and settings", audience: "Team only" },
];

const TAB_IDS = new Set<string>(BUILDER_TABS.map((t) => t.id));

type Loaded = Record<string, { jobBuilderSections?: JobBuilderSection[] }>;

/** Collect sections from the loaded module files. Pure, so tests can pass a fake set of modules. */
export function buildSectionRegistry(
  modules: Loaded,
  options: { strict: boolean },
): JobBuilderSection[] {
  const problems: string[] = [];
  const seen = new Map<string, string>();
  const sections: JobBuilderSection[] = [];
  for (const [file, mod] of Object.entries(modules).sort(([a], [b]) => a.localeCompare(b))) {
    for (const section of mod.jobBuilderSections ?? []) {
      if (!TAB_IDS.has(section.tab)) {
        problems.push(`Job builder section "${section.id}" in ${file} has unknown tab "${section.tab}"`);
        continue;
      }
      const first = seen.get(section.id);
      if (first) {
        problems.push(
          `Duplicate job builder section id "${section.id}" in ${file} (first registered in ${first})`,
        );
        continue;
      }
      seen.set(section.id, file);
      sections.push(section);
    }
  }
  if (problems.length > 0) {
    const message = `Job builder registry problems:\n- ${problems.join("\n- ")}`;
    if (options.strict) throw new Error(message);
    console.error(message);
  }
  return sections.sort((a, b) => a.order - b.order || a.id.localeCompare(b.id));
}

/** The app's sections, from every `modules/*\/jobBuilderSections.tsx` on disk. */
export const sectionRegistry: JobBuilderSection[] = buildSectionRegistry(
  import.meta.glob<{ jobBuilderSections?: JobBuilderSection[] }>(
    "/src/modules/*/jobBuilderSections.tsx",
    { eager: true },
  ),
  { strict: import.meta.env.DEV },
);

/** Sections of one tab the viewer may use, in order. */
export function sectionsForTab(
  sections: JobBuilderSection[],
  tab: JobBuilderTab,
  allowed: (permission: string | string[] | undefined) => boolean,
): JobBuilderSection[] {
  return sections
    .filter((s) => s.tab === tab && allowed(s.permission))
    .sort((a, b) => a.order - b.order || a.id.localeCompare(b.id));
}
