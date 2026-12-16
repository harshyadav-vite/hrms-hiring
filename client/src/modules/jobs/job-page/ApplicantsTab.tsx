import { Alert, Tab, Tabs, ToggleButton, ToggleButtonGroup } from "@mui/material";
import { useMemo } from "react";
import { useSearchParams } from "react-router";
import type { ApplicantAction, ApplicantTab } from "@/app/registry-types";
import { useBoard, useStageCounts } from "@/api/hooks/applications";
import type { JobDetail } from "@/api/hooks/jobs";
import { usePermission } from "@/shared/auth";
import { ApplicantsGrid } from "../../pipeline/components/ApplicantsGrid";
import { Board } from "../../pipeline/kanban/Board";
import { registeredActions, registeredTabs } from "../../pipeline/registry";
import { OPEN_TAB, activeStageTab, buildStageTabs } from "./stageTabs";

/** Grid id of this tab: its URL names are `job-applicants.*`, apart from the company-wide grid. */
export const JOB_GRID_ID = "job-applicants";

// Not a Set of keys read from the URL: both lists are fixed here.
const HIDDEN_COLUMNS = ["job", "department"] as const;
const NO_FILTER_COLUMNS = ["stage"] as const;

export interface ApplicantsTabProps {
  company: string;
  job: JobDetail;
  tabs?: ApplicantTab[];
  actions?: ApplicantAction[];
}

function LayoutSwitch({
  layout,
  onChange,
}: {
  layout: "list" | "board";
  onChange(next: "list" | "board"): void;
}) {
  return (
    <ToggleButtonGroup
      exclusive
      size="small"
      value={layout}
      aria-label="Applicant layout"
      onChange={(_e, next: "list" | "board" | null) => {
        if (next) onChange(next);
      }}
    >
      <ToggleButton value="list">List</ToggleButton>
      <ToggleButton value="board">Board</ToggleButton>
    </ToggleButtonGroup>
  );
}

function BoardView({
  company,
  jobId,
  actions,
}: {
  company: string;
  jobId: string;
  actions: ApplicantAction[];
}) {
  const query = useBoard(company, jobId);
  if (query.isLoading) return <p className="m-0 text-sm text-ink-3">Loading the board…</p>;
  if (query.isError || !query.data) {
    return <Alert severity="error">The board is not available for this job.</Alert>;
  }
  return <Board company={company} jobId={jobId} board={query.data} actions={actions} />;
}

/**
 * Applicants of one job: stage tabs with counts, the shared applicant grid pinned to this job, and a
 * List / Board switch. The job and the stage are `fixedParams` built here from the route id and the
 * server's own stage keys; nothing the URL says can change them. The server scopes every call again.
 */
export function ApplicantsTab({
  company,
  job,
  tabs = registeredTabs,
  actions = registeredActions,
}: ApplicantsTabProps) {
  const [params, setParams] = useSearchParams();
  // The tab itself needs applications.read; the Board endpoint does too (a panel seat is not enough).
  const canBoard = usePermission("applications.read");
  const layout = canBoard && params.get("layout") === "board" ? "board" : "list";
  const counts = useStageCounts(company, job.id);
  const stageTabs = useMemo(() => buildStageTabs(counts.data), [counts.data]);
  const active = activeStageTab(stageTabs, params.get("stage"));

  const fixedParams = useMemo(() => ({ job: job.id, ...active.params }), [job.id, active.params]);

  const setLayout = (next: "list" | "board") =>
    setParams(
      (prev) => {
        const out = new URLSearchParams(prev);
        if (next === "board") out.set("layout", "board");
        else out.delete("layout");
        out.delete("open");
        out.delete("tab");
        return out;
      },
      { replace: true },
    );

  const setStage = (id: string) =>
    setParams(
      (prev) => {
        const out = new URLSearchParams(prev);
        if (id === OPEN_TAB) out.delete("stage");
        else out.set("stage", id);
        // A different list: the open applicant and the page cursor belong to the old one.
        out.delete("open");
        out.delete("tab");
        out.delete(`${JOB_GRID_ID}.cursor`);
        return out;
      },
      { replace: true },
    );

  const switcher = canBoard ? <LayoutSwitch layout={layout} onChange={setLayout} /> : null;

  if (layout === "board") {
    return (
      <div className="flex min-h-0 flex-1 flex-col gap-3">
        <div className="flex justify-end">{switcher}</div>
        <BoardView company={company} jobId={job.id} actions={actions} />
      </div>
    );
  }

  return (
    <div className="flex min-h-0 flex-1 flex-col gap-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <Tabs
          value={active.id}
          onChange={(_e, value: string) => setStage(value)}
          variant="scrollable"
          scrollButtons="auto"
          aria-label="Applicant stages"
          className="min-w-0 flex-1"
        >
          {stageTabs.map((t) => (
            <Tab
              key={t.id}
              value={t.id}
              id={`stage-tab-${t.id}`}
              label={t.count === null ? t.label : `${t.label} (${t.count})`}
              {...(t.id === active.id ? { "aria-controls": "stage-panel" } : {})}
            />
          ))}
        </Tabs>
        {switcher}
      </div>
      <div
        role="tabpanel"
        id="stage-panel"
        aria-labelledby={`stage-tab-${active.id}`}
        className="flex min-h-0 flex-1 flex-col"
      >
        <ApplicantsGrid
          id={JOB_GRID_ID}
          label={`Applicants: ${active.label}`}
          exportScreen={`Applicants of ${job.title}`}
          tabs={tabs}
          actions={actions}
          fixedParams={fixedParams}
          hideColumns={HIDDEN_COLUMNS}
          noFilterColumns={NO_FILTER_COLUMNS}
        />
      </div>
    </div>
  );
}
