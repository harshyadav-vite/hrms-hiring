import type { PublicReasonOptions } from "@/app/registry-types";
import { Component, type ComponentType, type ErrorInfo, type ReactNode } from "react";

// The section host of the candidate status page (CONTRACTS 9.5). A module adds a part of the page
// (interviews, documents, offer) by exporting `statusSections` from
// `modules/<m>/statusSections.tsx`; nobody edits a central list. The server sends data only for the
// sections that have something to show (`sections.<id>`), so a section renders only when its id is
// present in the payload. Sections are shown in `order`.

export interface StatusSectionProps {
  /** The status token of the page. Use it for the section's own calls; never store or log it. */
  token: string;
  /** What the server's provider for this id returned (a plain object, already free of internal fields). */
  data: unknown;
  /** Load the page again (after the candidate acted inside the section). */
  refresh(): void;
  /** The candidate-facing reason lists of the page (U54); empty lists mean a plain text box. */
  reasonOptions?: PublicReasonOptions | undefined;
}

export interface StatusSection {
  id: string;
  order: number;
  Component: ComponentType<StatusSectionProps>;
}

type Modules = Record<string, { statusSections?: StatusSection[] | undefined }>;

/** Collect the registrations. A duplicate id is a programming error: it throws when `strict`. */
export function collectSections(mods: Modules, strict: boolean): StatusSection[] {
  const seen = new Map<string, string>();
  const out: StatusSection[] = [];
  for (const [file, mod] of Object.entries(mods).sort(([a], [b]) => a.localeCompare(b))) {
    for (const section of mod.statusSections ?? []) {
      const first = seen.get(section.id);
      if (first) {
        const message = `Duplicate status section "${section.id}" in ${file} (first in ${first})`;
        if (strict) throw new Error(message);
        console.error(message);
        continue;
      }
      seen.set(section.id, file);
      out.push(section);
    }
  }
  return out.sort((a, b) => a.order - b.order || a.id.localeCompare(b.id));
}

export const registeredSections: StatusSection[] = collectSections(
  import.meta.glob<{ statusSections?: StatusSection[] }>("/src/modules/*/statusSections.tsx", {
    eager: true,
  }),
  import.meta.env.DEV,
);

interface BoundaryState {
  failed: boolean;
}

/** One broken section shows a small notice instead of taking the page down. */
class SectionBoundary extends Component<{ id: string; children: ReactNode }, BoundaryState> {
  override state: BoundaryState = { failed: false };

  static getDerivedStateFromError(): BoundaryState {
    return { failed: true };
  }

  override componentDidCatch(error: Error, info: ErrorInfo): void {
    // Name the section, not the data: the payload may hold dates and places of a candidate.
    console.error(
      `status section "${this.props.id}" failed: ${error.message}`,
      info.componentStack,
    );
  }

  override render(): ReactNode {
    if (this.state.failed) {
      return (
        <div role="alert" className="rounded-lg border border-line bg-surface-2 p-4 text-ink-2">
          This part could not be shown. Please reload the page in a little while.
        </div>
      );
    }
    return this.props.children;
  }
}

export function SectionHost(props: {
  token: string;
  sections: Record<string, unknown>;
  refresh(): void;
  reasonOptions?: PublicReasonOptions | undefined;
  /** Tests pass their own list; the page uses what the modules registered. */
  registered?: StatusSection[];
}) {
  const list = [...(props.registered ?? registeredSections)].sort(
    (a, b) => a.order - b.order || a.id.localeCompare(b.id),
  );
  return (
    <>
      {list
        .filter((s) => Object.prototype.hasOwnProperty.call(props.sections, s.id))
        .map((s) => (
          <SectionBoundary key={s.id} id={s.id}>
            <div data-status-section={s.id}>
              <s.Component
                token={props.token}
                data={props.sections[s.id]}
                refresh={props.refresh}
                reasonOptions={props.reasonOptions}
              />
            </div>
          </SectionBoundary>
        ))}
    </>
  );
}
