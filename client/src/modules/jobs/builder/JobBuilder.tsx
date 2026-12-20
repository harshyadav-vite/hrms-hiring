import { Alert, Button, Tab, Tabs } from "@mui/material";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useBlocker, useNavigate, useSearchParams } from "react-router";
import type { JobBuilderSection, JobBuilderTab } from "@/app/registry-types";
import { useJob } from "@/api/hooks/jobs";
import { holdsPermission, useMe } from "@/shared/auth";
import { ForbiddenPage, Icon, LoadingScreen, NotFoundPage } from "@/shared/components/feedback";
import { PageHeader } from "@/shared/components/PageHeader";
import { ToneChip } from "@/shared/components/chips";
import { normalizeError } from "@/api/errors";
import { useStoredBoolean } from "@/shared/hooks/useStoredBoolean";
import { formatTime } from "@/shared/utils/format";
import { CopyLinkButton } from "../components/CopyLinkButton";
import { QrMenu } from "../components/QrMenu";
import { isLiveState, jobPagePath } from "../jobPaths";
import {
  BuilderProvider,
  type BuilderContextValue,
  type PreviewDraft,
  type SectionStatus,
} from "./BuilderContext";
import { LeaveTabDialog, type LeaveChoice } from "./LeaveTabDialog";
import { PreviewPane } from "./PreviewPane";
import { ReviewBar } from "./ReviewBar";
import { BUILDER_TABS, sectionRegistry, sectionsForTab } from "./sectionRegistry";
import { TabNavBar } from "./TabNavBar";

export interface JobBuilderProps {
  company: string;
  jobId: string;
  /** Tests pass a fake registry; the app uses every `modules/*\/jobBuilderSections.tsx`. */
  sections?: JobBuilderSection[];
}

function SaveIndicator({
  statuses,
  dirty,
  savedAt,
}: {
  statuses: Record<string, SectionStatus>;
  dirty: boolean;
  savedAt: string;
}) {
  const list = Object.values(statuses);
  const saving = list.some((s) => s.saving);
  const error = list.find((s) => s.error)?.error ?? null;
  const unsaved = dirty || list.some((s) => s.dirty);
  let text = `Saved ${formatTime(savedAt)}`;
  let tone = "text-ink-3";
  if (saving) {
    text = "Saving…";
  } else if (error) {
    text = "Could not save";
    tone = "text-danger";
  } else if (unsaved) {
    text = "Unsaved changes";
    tone = "text-ink-2";
  }
  return (
    <p role="status" aria-live="polite" className={`m-0 text-xs ${tone}`}>
      {text}
    </p>
  );
}

/** Remembered show/hide choice for the candidate preview (a UI preference only, no data). */
const PREVIEW_KEY = "hrms.jobBuilder.showPreview";

interface LeaveAsk {
  resolve(choice: LeaveChoice): void;
  /** What was unsaved, and whether the sections can store it, when the question was asked. */
  reasons: string[];
  canSave: boolean;
}

/**
 * Asks before the person leaves the builder for another page while edits would be lost. Needs a data
 * router (`useBlocker`), which the app and the tests provide. Tab changes inside the builder only
 * change the query string, so they are not blocked here (they are asked about by `requestTab`).
 */
function RouteLeaveGuard({ active, ask }: { active: boolean; ask: () => Promise<LeaveChoice> }) {
  const blocker = useBlocker(
    ({ currentLocation, nextLocation }) =>
      active && currentLocation.pathname !== nextLocation.pathname,
  );
  const asking = useRef(false);
  useEffect(() => {
    if (blocker.state !== "blocked" || asking.current) return;
    asking.current = true;
    void ask().then((choice) => {
      asking.current = false;
      if (choice === "stay") blocker.reset();
      else blocker.proceed();
    });
  }, [blocker, ask]);
  return null;
}

/**
 * The job builder: six tabs filled from the section registry (CONTRACTS 9.5), a live candidate
 * preview on the right behind a Show/Hide toggle (hidden by default so the editors get the full
 * width; the choice is remembered), the autosave indicator and the review bar.
 */
export function JobBuilder({ company, jobId, sections = sectionRegistry }: JobBuilderProps) {
  const navigate = useNavigate();
  const me = useMe();
  const query = useJob(company, jobId);
  const [params, setParams] = useSearchParams();
  const [statuses, setStatuses] = useState<Record<string, SectionStatus>>({});
  const [dirtyBy, setDirtyBy] = useState<Record<string, boolean>>({});
  const [draft, setDraft] = useState<PreviewDraft | null>(null);
  const [showPreview, setShowPreview] = useStoredBoolean(PREVIEW_KEY, false);
  const togglePreview = () => setShowPreview((v) => !v);
  const [reloadKey, setReloadKey] = useState(0);
  const dirtyHandlers = useRef(new Map<string, (dirty: boolean) => void>());
  // Edits on the open tab that leaving would lose (not autosaved), by section id: the reason shown.
  const [blockingBy, setBlockingBy] = useState<Record<string, string>>({});
  const blockingHandlers = useRef(new Map<string, (reason: string | null) => void>());
  const blockingRef = useRef(blockingBy);
  blockingRef.current = blockingBy;
  const saveHandlers = useRef(new Map<string, () => Promise<boolean>>());
  const [leaveAsk, setLeaveAsk] = useState<LeaveAsk | null>(null);
  const leaveAskRef = useRef<LeaveAsk | null>(null);
  const panelRef = useRef<HTMLDivElement>(null);
  const columnRef = useRef<HTMLDivElement>(null);
  const focusPanelFor = useRef<string | null>(null);

  const held = useMemo(
    () => new Set(me.companies.find((c) => c.slug === company)?.permissions ?? []),
    [me.companies, company],
  );
  // A person who sees this post only as a panel member holds none of their company-wide keys on it
  // (job_permissions): sections that ask for a key are never mounted for them (L3).
  const panelOnly = query.data?.panelOnly ?? false;
  const allowed = useCallback(
    (permission: string | string[] | undefined) =>
      permission === undefined || (!panelOnly && holdsPermission(held, permission)),
    [held, panelOnly],
  );

  const { refetch } = query;
  const context = useMemo<BuilderContextValue>(
    () => ({
      setDraft,
      reportStatus: (id, status) =>
        setStatuses((prev) => {
          if (status === null) {
            if (!(id in prev)) return prev;
            const rest = { ...prev };
            delete rest[id];
            return rest;
          }
          const old = prev[id];
          if (
            old &&
            old.saving === status.saving &&
            old.error === status.error &&
            old.dirty === status.dirty
          ) {
            return prev;
          }
          return { ...prev, [id]: status };
        }),
      reloadJob: () => {
        void refetch().then(() => setReloadKey((k) => k + 1));
      },
      registerBlockingSave: (id, save) => {
        if (save) saveHandlers.current.set(id, save);
        else saveHandlers.current.delete(id);
      },
    }),
    [refetch],
  );

  const dirtyFor = (sectionId: string) => {
    let handler = dirtyHandlers.current.get(sectionId);
    if (!handler) {
      handler = (dirty: boolean) =>
        setDirtyBy((prev) => (prev[sectionId] === dirty ? prev : { ...prev, [sectionId]: dirty }));
      dirtyHandlers.current.set(sectionId, handler);
    }
    return handler;
  };

  const blockingFor = (sectionId: string) => {
    let handler = blockingHandlers.current.get(sectionId);
    if (!handler) {
      handler = (reason: string | null) =>
        setBlockingBy((prev) => {
          if (reason === null) {
            if (!(sectionId in prev)) return prev;
            const rest = { ...prev };
            delete rest[sectionId];
            return rest;
          }
          return prev[sectionId] === reason ? prev : { ...prev, [sectionId]: reason };
        });
      blockingHandlers.current.set(sectionId, handler);
    }
    return handler;
  };

  // One "unsaved changes on this tab" question at a time; a second ask answers the first with "stay".
  const askLeave = useCallback(
    () =>
      new Promise<LeaveChoice>((resolve) => {
        leaveAskRef.current?.resolve("stay");
        const ids = Object.keys(blockingRef.current);
        const next: LeaveAsk = {
          resolve,
          reasons: ids.map((id) => blockingRef.current[id] ?? ""),
          canSave: ids.length > 0 && ids.every((id) => saveHandlers.current.has(id)),
        };
        leaveAskRef.current = next;
        setLeaveAsk(next);
      }),
    [],
  );
  const chooseLeave = (choice: LeaveChoice) => {
    const current = leaveAskRef.current;
    leaveAskRef.current = null;
    setLeaveAsk(null);
    current?.resolve(choice);
  };
  const hasBlocking = Object.keys(blockingBy).length > 0;
  const saveBlocking = async () => {
    for (const id of Object.keys(blockingRef.current)) {
      const save = saveHandlers.current.get(id);
      if (!save || !(await save())) return false;
    }
    return true;
  };
  /** True when the person may leave this tab: nothing to lose, or they chose Discard or Save. */
  const confirmLeaveTab = useCallback(async () => {
    if (Object.keys(blockingRef.current).length === 0) return true;
    return (await askLeave()) !== "stay";
  }, [askLeave]);

  const requested = params.get("tab");
  const tab: JobBuilderTab =
    (BUILDER_TABS.find((t) => t.id === requested)?.id as JobBuilderTab | undefined) ?? "details";

  // After Back / Next: scroll to the top of the tab and move focus into the new panel.
  useEffect(() => {
    if (focusPanelFor.current !== tab) return;
    const panel = panelRef.current;
    if (!panel) return;
    focusPanelFor.current = null;
    panel.focus({ preventScroll: true });
    columnRef.current?.scrollIntoView?.({ block: "start" });
  }, [tab]);

  if (query.isPending) return <LoadingScreen label="Loading the job post…" />;
  if (query.isError || !query.data) {
    const error = normalizeError(query.error);
    if (error.status === 404) return <NotFoundPage />;
    if (error.status === 403) return <ForbiddenPage />;
    return (
      <Alert
        severity="error"
        role="alert"
        action={
          <Button color="inherit" size="small" onClick={() => void query.refetch()}>
            Try again
          </Button>
        }
      >
        {error.detail || "Could not load the job post."}
      </Alert>
    );
  }

  const job = query.data;
  const goToTab = (id: string) =>
    setParams(
      (prev) => {
        const next = new URLSearchParams(prev);
        next.set("tab", id);
        return next;
      },
      { replace: true },
    );
  /** Move to another tab, asking first when edits on this one would be lost. */
  const requestTab = async (id: string, fromNav = false) => {
    if (id === tab) return;
    if (!(await confirmLeaveTab())) return;
    if (fromNav) focusPanelFor.current = id;
    goToTab(id);
  };
  const readOnly = !job.editable;
  const baseProps = { company, jobId, job, readOnly };
  const tabSections = sectionsForTab(sections, tab, allowed);
  const anyDirty = Object.values(dirtyBy).some(Boolean);

  return (
    <BuilderProvider value={context}>
      <PageHeader
        title={job.title}
        subtitle={`${job.department.name}${job.requisition?.number ? ` · ${job.requisition.number}` : ""}`}
        breadcrumbs={[
          { label: "Jobs", to: `/c/${company}/jobs` },
          // Live posts have a job page to go back to (U52).
          ...(isLiveState(job.state) && !job.panelOnly
            ? [{ label: "Job page", to: jobPagePath(company, job.id) }]
            : []),
          { label: job.title },
        ]}
        actions={
          <div className="flex flex-wrap items-center gap-2">
            {job.requisition?.reason === "rehire" ? (
              <ToneChip tone="accent" label="Rehire" />
            ) : null}
            <SaveIndicator statuses={statuses} dirty={anyDirty} savedAt={job.updatedAt} />
            {job.panelOnly ? null : (
              <>
                <QrMenu company={company} job={job} />
                <CopyLinkButton job={job} />
              </>
            )}
            <Button
              variant="outlined"
              aria-expanded={showPreview}
              aria-controls="builder-preview"
              startIcon={<Icon name="Eye" size={15} decorative />}
              onClick={togglePreview}
            >
              {showPreview ? "Hide preview" : "Show preview"}
            </Button>
          </div>
        }
      />
      <ReviewBar
        company={company}
        job={job}
        onGoToTab={(id) => void requestTab(id)}
        onCloned={(id) => navigate(`/c/${company}/jobs/${id}/build`)}
      />
      {readOnly && job.readOnlyReason ? (
        <Alert severity="info" className="mb-3">
          {job.readOnlyReason}
        </Alert>
      ) : null}
      <div className="flex flex-col gap-4 lg:flex-row lg:items-start">
        <div ref={columnRef} className="min-w-0 flex-1">
          <Tabs
            value={tab}
            onChange={(_e, value: string) => void requestTab(value)}
            variant="scrollable"
            scrollButtons="auto"
            aria-label="Job post sections"
          >
            {BUILDER_TABS.map((t, i) => (
              <Tab
                key={t.id}
                value={t.id}
                id={`builder-tab-${t.id}`}
                aria-controls={`builder-panel-${t.id}`}
                label={
                  <span className="flex flex-col items-start leading-tight">
                    <span>{`${i + 1} · ${t.label}`}</span>
                    <span className="text-[11px] font-normal normal-case text-ink-3">
                      {t.audience}
                    </span>
                  </span>
                }
              />
            ))}
          </Tabs>
          <div
            role="tabpanel"
            id={`builder-panel-${tab}`}
            aria-labelledby={`builder-tab-${tab}`}
            ref={panelRef}
            tabIndex={-1}
            className="mt-3 flex flex-col gap-4"
          >
            {tabSections.length === 0 ? (
              <p className="m-0 text-sm text-ink-3">Nothing to set up on this tab yet.</p>
            ) : (
              tabSections.map((section) => {
                const Component = section.Component;
                return (
                  <section
                    key={`${section.id}:${reloadKey}`}
                    aria-labelledby={`section-${section.id}`}
                    className="rounded-lg border border-line bg-surface p-4"
                  >
                    <h2
                      id={`section-${section.id}`}
                      className="m-0 mb-3 text-base font-semibold text-ink-1"
                    >
                      {section.title}
                    </h2>
                    <Component
                      {...baseProps}
                      onDirtyChange={dirtyFor(section.id)}
                      onBlockingChange={blockingFor(section.id)}
                    />
                  </section>
                );
              })
            )}
            <TabNavBar
              tabs={BUILDER_TABS}
              current={tab}
              onGo={(id) => void requestTab(id, true)}
              onDone={() =>
                navigate(isLiveState(job.state) ? jobPagePath(company, job.id) : `/c/${company}/jobs`)
              }
            />
          </div>
        </div>
        <aside
          id="builder-preview"
          aria-label="Candidate preview"
          className={`${showPreview ? "block" : "hidden"} w-full lg:sticky lg:top-4 lg:w-[26rem] lg:shrink-0`}
        >
          <PreviewPane
            job={job}
            draft={draft}
            sections={sections.filter((s) => allowed(s.permission))}
            sectionProps={{ ...baseProps, onDirtyChange: () => undefined }}
          />
        </aside>
      </div>
      <RouteLeaveGuard active={hasBlocking} ask={askLeave} />
      {leaveAsk ? (
        <LeaveTabDialog
          reasons={leaveAsk.reasons}
          canSave={leaveAsk.canSave}
          onSave={saveBlocking}
          onChoose={chooseLeave}
        />
      ) : null}
    </BuilderProvider>
  );
}
