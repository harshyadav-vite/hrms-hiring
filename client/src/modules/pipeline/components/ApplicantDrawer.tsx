import { useCallback, useEffect, useRef } from "react";
import { useSearchParams } from "react-router";
import type { ApplicantAction, ApplicantTab } from "@/app/registry-types";
import { useApplication } from "@/api/hooks/applications";
import { ApplicantPanel } from "./ApplicantPanel";

/** The open applicant lives in the URL: `?open=<application id>&tab=<panel tab>`. */
export function useOpenApplicant() {
  const [params, setParams] = useSearchParams();
  const openId = params.get("open") ?? undefined;
  const tab = params.get("tab") ?? undefined;

  /** Open an application (optionally on a panel tab), or close the drawer with `undefined`. */
  const setOpen = useCallback(
    (id: string | undefined, replace = false, panelTab?: string) =>
      setParams(
        (prev) => {
          const next = new URLSearchParams(prev);
          if (id) {
            next.set("open", id);
            if (panelTab) next.set("tab", panelTab);
          } else {
            next.delete("open");
            next.delete("tab");
          }
          return next;
        },
        { replace },
      ),
    [setParams],
  );
  const setTab = useCallback(
    (id: string) =>
      setParams(
        (prev) => {
          const next = new URLSearchParams(prev);
          next.set("tab", id);
          return next;
        },
        { replace: true },
      ),
    [setParams],
  );
  return { openId, tab, setOpen, setTab };
}

export interface ApplicantDrawerProps {
  company: string;
  openId: string | undefined;
  tab: string | undefined;
  setOpen(id: string | undefined, replace?: boolean): void;
  setTab(id: string): void;
  tabs: ApplicantTab[];
  actions: ApplicantAction[];
  /**
   * The job a pinned grid belongs to. `?open=` is a URL anyone can edit: if the application that
   * loads belongs to another job, the drawer is not shown and `open` is dropped, so a job page
   * never shows another job's applicant. (The server decides what this viewer may read at all.)
   */
  pinnedJobId?: string;
  onPrevious?: (() => void) | null;
  onNext?: (() => void) | null;
}

/**
 * Phones: a full-screen overlay. Desktop: a sticky column that fills the visible height below the
 * top bar (3 rem) and the page padding (1 rem each side), so its tab body scrolls on its own
 * whatever the height of the page above the grid. Keep `DRAWER_HEIGHT` in step with `AppLayout`.
 */
export const DRAWER_HEIGHT = "lg:h-[calc(100dvh-5rem)]";
/** A grid row hosting the drawer is at least as tall as the drawer, so the sticky column can stick. */
export const DRAWER_ROW_MIN_HEIGHT = "lg:min-h-[calc(100dvh-5rem)]";
const DRAWER_CLASS = `scroll-mt-4 fixed bottom-0 right-0 top-0 z-30 w-full overflow-hidden border-l border-line bg-surface shadow-lg lg:sticky lg:bottom-auto lg:right-auto lg:top-4 lg:z-auto lg:w-[60%] lg:max-w-[60%] lg:shrink-0 lg:self-start lg:rounded lg:border lg:shadow-none ${DRAWER_HEIGHT}`;

/** The applicant drawer beside a grid (M02). */
export function ApplicantDrawer({
  company,
  openId,
  tab,
  setOpen,
  setTab,
  tabs,
  actions,
  pinnedJobId,
  onPrevious,
  onNext,
}: ApplicantDrawerProps) {
  // Same query key as the panel's own read, so this adds no request.
  const detail = useApplication(company, pinnedJobId ? openId : undefined);
  const foreign = Boolean(pinnedJobId && detail.data && detail.data.jobId !== pinnedJobId);
  useEffect(() => {
    if (foreign) setOpen(undefined, true);
  }, [foreign, setOpen]);

  // Opening an applicant from a row far down the page brings the panel to the top of the view; from
  // then on it is sticky. (`scrollIntoView` is missing in jsdom.)
  const asideRef = useRef<HTMLElement>(null);
  const shown = Boolean(openId) && !foreign;
  useEffect(() => {
    if (shown) asideRef.current?.scrollIntoView?.({ block: "start" });
  }, [shown]);

  if (!openId || foreign) return null;
  return (
    <aside ref={asideRef} aria-label="Applicant details" className={DRAWER_CLASS}>
      <ApplicantPanel
        key={openId}
        company={company}
        applicationId={openId}
        variant="drawer"
        {...(tab ? { tab } : {})}
        onTabChange={setTab}
        onClose={() => setOpen(undefined)}
        {...(onPrevious !== undefined ? { onPrevious } : {})}
        {...(onNext !== undefined ? { onNext } : {})}
        tabs={tabs}
        actions={actions}
      />
    </aside>
  );
}
