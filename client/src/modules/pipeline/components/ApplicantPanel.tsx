import { Alert, Button, IconButton, Tab, Tabs, Tooltip } from "@mui/material";
import { useEffect, useId, useMemo, useState } from "react";
import { Link } from "react-router";
import type { ApplicantAction, ApplicantTab } from "@/app/registry-types";
import { useApplication } from "@/api/hooks/applications";
import { setKnownBlocked } from "@/modules/blacklist/blockedCache";
import { holdsPermission, useCurrentCompany, usePermission } from "@/shared/auth";
import { Icon } from "@/shared/components/feedback";
import { registeredActions, registeredTabs } from "../registry";
import { ActionButtons } from "./ActionButtons";
import { KnockoutFlags, StageChip, asDetail, asRow } from "./bits";

export interface ApplicantPanelProps {
  company: string;
  applicationId: string;
  /** "drawer" sits beside the grid (~60 %, M02); "page" is the full page under a PageHeader. */
  variant: "drawer" | "page";
  /** Active tab id (the host keeps it, for example in the URL). Default: the first tab. */
  tab?: string;
  onTabChange?(id: string): void;
  onClose?(): void;
  /** J / K. `null` or absent disables the button. */
  onPrevious?: (() => void) | null;
  onNext?: (() => void) | null;
  /** Inject a registry in tests. */
  tabs?: ApplicantTab[];
  actions?: ApplicantAction[];
}

/**
 * The applicant "card": header (number, name, stage, knockout flags, actions), tabs from the
 * `applicantTabs` registry and the panel of the active tab. Hosted by the drawer and the full page.
 */
export function ApplicantPanel({
  company,
  applicationId,
  variant,
  tab,
  onTabChange,
  onClose,
  onPrevious,
  onNext,
  tabs = registeredTabs,
  actions = registeredActions,
}: ApplicantPanelProps) {
  const query = useApplication(company, applicationId);
  const [localTab, setLocalTab] = useState<string | undefined>(undefined);
  const chosen = tab ?? localTab;
  const changeTab = (id: string) => {
    setLocalTab(id);
    onTabChange?.(id);
  };
  const current = useCurrentCompany();
  const canHistory = usePermission("messages.history.view");
  const baseId = useId();
  const headingRef = useId();

  const visibleTabs = useMemo(() => {
    const held = new Set(current?.permissions ?? []);
    return tabs
      .filter((t) => holdsPermission(held, t.permission))
      .sort((a, b) => a.order - b.order);
  }, [tabs, current]);
  const activeId = visibleTabs.some((t) => t.id === chosen) ? chosen : visibleTabs[0]?.id;
  const active = visibleTabs.find((t) => t.id === activeId);

  // Moving to another applicant starts on the same tab; a missing tab falls back to the first.
  useEffect(() => {
    if (tab && activeId && tab !== activeId) onTabChange?.(activeId);
  }, [tab, activeId, onTabChange]);

  if (query.isLoading) {
    return (
      <div className="p-4 text-sm text-ink-3" role="status" aria-live="polite">
        Loading applicant…
      </div>
    );
  }
  if (query.isError || !query.data) {
    return (
      <div className="p-4">
        <Alert
          severity="warning"
          action={
            onClose ? (
              <Button color="inherit" size="small" onClick={onClose}>
                Close
              </Button>
            ) : undefined
          }
        >
          This application is not available. It may have been removed or is outside your access.
        </Alert>
      </div>
    );
  }
  const application = query.data;
  const row = asRow(application);
  // The server says whether the candidate is blacklisted (null = this viewer may not manage the
  // blacklist). Feeding the sync cache here lets the "Blacklist" action read "Already blacklisted"
  // without waiting for its dialog to be opened (U19 follow-up).
  if (application.blacklisted !== null && application.blacklisted !== undefined) {
    setKnownBlocked(company, application.id, application.blacklisted);
  }

  return (
    <div className="flex h-full min-h-0 flex-col" data-testid="applicant-panel">
      <header className="flex shrink-0 flex-col gap-1.5 border-b border-line px-3 py-2">
        <div className="flex items-start justify-between gap-2">
          <div className="min-w-0">
            {variant === "drawer" ? (
              <h2 id={headingRef} className="m-0 truncate text-base font-semibold">
                <span className="font-mono">{application.number}</span> ·{" "}
                {application.candidateName}
              </h2>
            ) : (
              <p className="m-0 truncate text-base font-semibold">{application.candidateName}</p>
            )}
            <p className="m-0 text-xs text-ink-3">
              {application.jobTitle} · {application.departmentName}
            </p>
          </div>
          <div className="flex shrink-0 items-center gap-0.5">
            <Tooltip title="Previous applicant (K)">
              <span>
                <IconButton
                  size="small"
                  aria-label="Previous applicant"
                  disabled={!onPrevious}
                  onClick={() => onPrevious?.()}
                >
                  <Icon name="ArrowUp" size={16} decorative />
                </IconButton>
              </span>
            </Tooltip>
            <Tooltip title="Next applicant (J)">
              <span>
                <IconButton
                  size="small"
                  aria-label="Next applicant"
                  disabled={!onNext}
                  onClick={() => onNext?.()}
                >
                  <Icon name="ArrowDown" size={16} decorative />
                </IconButton>
              </span>
            </Tooltip>
            {variant === "drawer" ? (
              <Tooltip title="Open full page">
                <IconButton
                  size="small"
                  aria-label={`Open full page for ${application.number}`}
                  component={Link}
                  to={`/c/${company}/applicants/${application.id}`}
                >
                  <Icon name="ExternalLink" size={16} decorative />
                </IconButton>
              </Tooltip>
            ) : null}
            {onClose ? (
              <Tooltip title="Close (Esc)">
                <IconButton size="small" aria-label="Close applicant" onClick={onClose}>
                  <Icon name="X" size={16} decorative />
                </IconButton>
              </Tooltip>
            ) : null}
          </div>
        </div>
        <div className="flex min-w-0 items-center gap-2">
          <span className="shrink-0">
            <StageChip stage={application.stage} label={application.stageLabel} />
          </span>
          <ActionButtons
            company={company}
            row={row}
            actions={actions}
            canViewSentHistory={canHistory}
            collapse
          />
        </div>
        <KnockoutFlags flags={application.knockoutFlags} />
      </header>
      <Tabs
        value={activeId ?? false}
        onChange={(_, id: string) => changeTab(id)}
        variant="scrollable"
        scrollButtons="auto"
        aria-label="Applicant sections"
        className="shrink-0 border-b border-line"
        sx={{ minHeight: 36, "& .MuiTab-root": { minHeight: 36, py: 0.5, textTransform: "none" } }}
      >
        {visibleTabs.map((t) => (
          <Tab
            key={t.id}
            value={t.id}
            label={t.label}
            id={`${baseId}-tab-${t.id}`}
            aria-controls={`${baseId}-panel-${t.id}`}
          />
        ))}
      </Tabs>
      <div
        role="tabpanel"
        id={active ? `${baseId}-panel-${active.id}` : undefined}
        aria-labelledby={active ? `${baseId}-tab-${active.id}` : undefined}
        data-testid="applicant-panel-body"
        className="min-h-0 flex-1 overflow-y-auto p-3"
      >
        {active ? (
          <active.Component
            company={company}
            applicationId={application.id}
            application={asDetail(application)}
          />
        ) : null}
      </div>
    </div>
  );
}
