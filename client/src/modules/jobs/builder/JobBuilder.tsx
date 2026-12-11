import { Alert, Button, Tab, Tabs } from "@mui/material";
import { useCallback, useMemo, useRef, useState } from "react";
import { useNavigate, useSearchParams } from "react-router";
import type { JobBuilderSection, JobBuilderTab } from "@/app/registry-types";
import { useJob } from "@/api/hooks/jobs";
import { holdsPermission, useMe } from "@/shared/auth";
import { ForbiddenPage, Icon, LoadingScreen, NotFoundPage } from "@/shared/components/feedback";
import { PageHeader } from "@/shared/components/PageHeader";
import { normalizeError } from "@/api/errors";
import { formatTime } from "@/shared/utils/format";
import { CopyLinkButton } from "../components/CopyLinkButton";
import { QrMenu } from "../components/QrMenu";
import {
  BuilderProvider,
  type BuilderContextValue,
  type PreviewDraft,
  type SectionStatus,
} from "./BuilderContext";
import { PreviewPane } from "./PreviewPane";
import { ReviewBar } from "./ReviewBar";
import { BUILDER_TABS, sectionRegistry, sectionsForTab } from "./sectionRegistry";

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

function readPreviewChoice(): boolean {
  try {
    return window.localStorage.getItem(PREVIEW_KEY) === "1";
  } catch {
    return false;
  }
}

function savePreviewChoice(show: boolean): void {
  try {
    window.localStorage.setItem(PREVIEW_KEY, show ? "1" : "0");
  } catch {
    // storage blocked (private mode): the choice simply isn't remembered
  }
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
  const [showPreview, setShowPreview] = useState(readPreviewChoice);
  const togglePreview = () =>
    setShowPreview((v) => {
      savePreviewChoice(!v);
      return !v;
    });
  const [reloadKey, setReloadKey] = useState(0);
  const dirtyHandlers = useRef(new Map<string, (dirty: boolean) => void>());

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
  const requested = params.get("tab");
  const tab: JobBuilderTab =
    (BUILDER_TABS.find((t) => t.id === requested)?.id as JobBuilderTab | undefined) ?? "details";
  const goToTab = (id: string) =>
    setParams(
      (prev) => {
        const next = new URLSearchParams(prev);
        next.set("tab", id);
        return next;
      },
      { replace: true },
    );
  const readOnly = !job.editable;
  const baseProps = { company, jobId, job, readOnly };
  const tabSections = sectionsForTab(sections, tab, allowed);
  const anyDirty = Object.values(dirtyBy).some(Boolean);

  return (
    <BuilderProvider value={context}>
      <PageHeader
        title={job.title}
        subtitle={`${job.department.name}${job.requisition?.number ? ` · ${job.requisition.number}` : ""}`}
        breadcrumbs={[{ label: "Jobs", to: `/c/${company}/jobs` }, { label: job.title }]}
        actions={
          <div className="flex flex-wrap items-center gap-2">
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
        onGoToTab={goToTab}
        onCloned={(id) => navigate(`/c/${company}/jobs/${id}/build`)}
      />
      {readOnly && job.readOnlyReason ? (
        <Alert severity="info" className="mb-3">
          {job.readOnlyReason}
        </Alert>
      ) : null}
      <div className="flex flex-col gap-4 lg:flex-row lg:items-start">
        <div className="min-w-0 flex-1">
          <Tabs
            value={tab}
            onChange={(_e, value: string) => goToTab(value)}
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
                    <Component {...baseProps} onDirtyChange={dirtyFor(section.id)} />
                  </section>
                );
              })
            )}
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
    </BuilderProvider>
  );
}
