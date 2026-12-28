import { Alert, Button } from "@mui/material";
import { useState } from "react";
import { useParams } from "react-router";
import { toast } from "sonner";
import { toastApiError } from "@/api/errors";
import {
  useRequisition,
  useRequisitionAction,
  type Requisition,
  type RequisitionAction,
} from "@/api/hooks/requisitions";
import { useCurrentCompany, usePermission } from "@/shared/auth";
import { useConfirm } from "@/shared/components/confirm";
import { Icon, LoadingScreen, MessageScreen, NotFoundPage } from "@/shared/components/feedback";
import { HistoryTimeline, useHistory } from "@/shared/components/history";
import { PageHeader } from "@/shared/components/PageHeader";
import { DetailList, RecordSection, SectionCard } from "@/shared/components/layout-kit";
import { StatusBadge } from "@/shared/status";
import { formatDate, formatINR, formatNumber } from "@/shared/utils/format";
import { reasonLabel } from "../chips";
import { RequisitionFormDialog } from "../components/RequisitionFormDialog";

function budget(r: Requisition): string {
  if (r.budgetMin === null && r.budgetMax === null) return "—";
  if (r.budgetMin === null || r.budgetMax === null) return formatINR(r.budgetMax ?? r.budgetMin);
  return `${formatINR(r.budgetMin)} – ${formatINR(r.budgetMax)}`;
}

function RequisitionBody({ requisition, company }: { requisition: Requisition; company: string }) {
  const confirm = useConfirm();
  const canCreate = usePermission("requisitions.create");
  const canApprove = usePermission("requisitions.approve");
  const [editing, setEditing] = useState(false);
  const submit = useRequisitionAction(company, "submit");
  const approve = useRequisitionAction(company, "approve");
  const returnIt = useRequisitionAction(company, "return");
  const close = useRequisitionAction(company, "close");
  const history = useHistory(`/requisitions/${requisition.id}/history`);
  const r = requisition;
  const name = r.number ?? "this draft";
  const busy = submit.isPending || approve.isPending || returnIt.isPending || close.isPending;

  const run = async (
    action: RequisitionAction,
    mutate: (vars: { id: string; comment?: string }) => Promise<unknown>,
    options: Parameters<typeof confirm>[0],
    done: string,
  ) => {
    const answer = await confirm(options);
    if (!answer) return;
    try {
      await mutate({ id: r.id, ...(answer.reason ? { comment: answer.reason } : {}) });
      toast.success(done);
    } catch (e) {
      toastApiError(e, `Could not ${action} the requisition`);
    }
  };

  const onSubmit = () =>
    run(
      "submit",
      submit.mutateAsync,
      {
        title: "Send for approval?",
        body: `Send ${name} (${r.roleTitle}) to the HR admin. You cannot edit it while it waits for a decision.`,
        confirmLabel: "Send for approval",
      },
      "Sent for approval",
    );
  const onApprove = () =>
    run(
      "approve",
      approve.mutateAsync,
      {
        title: `Approve ${name}?`,
        body: `${r.roleTitle}, ${r.openings} ${r.openings === 1 ? "opening" : "openings"}. An approved requisition is locked: it cannot be edited, and more openings need a new requisition.`,
        confirmLabel: "Approve",
        reason: { label: "Note (optional)", required: false },
      },
      `Approved ${name}`,
    );
  const onReturn = () =>
    run(
      "return",
      returnIt.mutateAsync,
      {
        title: `Return ${name}?`,
        body: `${r.raisedByName} can edit it and submit it again. Say what to change.`,
        confirmLabel: "Return",
        reason: { label: "Comment", required: true, minLength: 3 },
      },
      `Returned ${name}`,
    );
  const onClose = () =>
    run(
      "close",
      close.mutateAsync,
      {
        title: `Close ${name}?`,
        body: "A closed requisition no longer takes new job posts. This cannot be undone.",
        confirmLabel: "Close requisition",
        tone: "danger",
        reason: { label: "Note (optional)", required: false },
      },
      `Closed ${name}`,
    );

  // The server says what is possible now (state, separation of duties); the keys gate the buttons too.
  const a = {
    edit: r.actions.edit && canCreate,
    submit: r.actions.submit && canCreate,
    approve: r.actions.approve && canApprove,
    return: r.actions.return && canApprove,
    close: r.actions.close && canApprove,
  };
  const actions = (
    <div className="flex flex-wrap items-center gap-2">
      {a.edit ? (
        <Button
          variant="outlined"
          startIcon={<Icon name="Pencil" size={15} decorative />}
          onClick={() => setEditing(true)}
        >
          Edit
        </Button>
      ) : null}
      {a.submit ? (
        <Button variant="contained" disabled={busy} onClick={() => void onSubmit()}>
          Send for approval
        </Button>
      ) : null}
      {a.return ? (
        <Button variant="outlined" disabled={busy} onClick={() => void onReturn()}>
          Return…
        </Button>
      ) : null}
      {a.approve ? (
        <Button variant="contained" disabled={busy} onClick={() => void onApprove()}>
          Approve
        </Button>
      ) : null}
      {a.close ? (
        <Button variant="outlined" color="error" disabled={busy} onClick={() => void onClose()}>
          Close requisition
        </Button>
      ) : null}
    </div>
  );

  return (
    <>
      <PageHeader
        title={r.number ? `Requisition ${r.number}` : "Draft requisition"}
        subtitle={`${r.roleTitle} · ${r.departmentName}`}
        breadcrumbs={[
          { label: "Requisitions", to: `/c/${company}/requisitions` },
          { label: r.number ?? "Draft" },
        ]}
        actions={actions}
      />
      <div className="mb-3 flex flex-wrap items-center gap-2">
        <StatusBadge kind="requisition" value={r.state} />
        {r.locked ? (
          <span className="inline-flex items-center gap-1 text-sm text-ink-2">
            <Icon name="Lock" size={14} decorative />
            Locked: it can no longer be edited
          </span>
        ) : null}
      </div>
      {r.state === "returned" && r.decisionNote ? (
        <Alert severity="warning" className="mb-3">
          Returned by {r.decidedByName ?? "the approver"}
          {r.decidedAt ? ` on ${formatDate(r.decidedAt)}` : ""}: {r.decisionNote}
        </Alert>
      ) : null}
      <div className="flex flex-col gap-3">
        <SectionCard title="Role">
          <DetailList
            items={[
              { label: "Role", value: r.roleTitle },
              { label: "Department", value: `${r.departmentName} (${r.departmentCode})` },
              { label: "Reason", value: reasonLabel(r.reason) },
              ...(r.reason === "replacement"
                ? [{ label: "Replacing whom", value: r.replacingWhom }]
                : []),
              ...(r.reason === "rehire"
                ? [
                    { label: "Former employee", value: r.formerEmployeeName },
                    { label: "Former employee ID", value: r.formerEmployeeId },
                  ]
                : []),
              { label: "Grade or level", value: r.grade },
            ]}
          />
        </SectionCard>
        <SectionCard title="Openings, budget and dates">
          <DetailList
            items={[
              { label: "Openings", value: formatNumber(r.openings) },
              { label: "Budget (₹ per year)", value: budget(r) },
              { label: "Target joining", value: formatDate(r.targetJoining) },
            ]}
          />
        </SectionCard>
        <SectionCard title="Justification">
          <p className="m-0 whitespace-pre-wrap text-ink-1">{r.justification || "—"}</p>
          {r.decisionNote && r.state !== "returned" ? (
            <div className="mt-3">
              <DetailList columns={1} items={[{ label: "Decision note", value: r.decisionNote }]} />
            </div>
          ) : null}
        </SectionCard>
        <SectionCard title="History">
          {history.isLoading ? <p className="m-0 text-ink-3">Loading history…</p> : null}
          {history.isError ? (
            <Alert severity="error">The history could not be loaded. Try again later.</Alert>
          ) : null}
          {history.data ? <HistoryTimeline items={history.data} /> : null}
        </SectionCard>
        <RecordSection
          referenceLabel="Requisition no."
          referenceNo={r.number}
          createdBy={r.raisedByName}
          createdAt={r.createdAt}
          updatedAt={r.updatedAt}
          decidedBy={r.decidedByName}
          decidedAt={r.decidedAt}
        />
      </div>
      {a.edit ? (
        <RequisitionFormDialog
          company={company}
          requisition={r}
          open={editing}
          onClose={() => setEditing(false)}
        />
      ) : null}
    </>
  );
}

/** Route `requisitions/:id`: the fields, the actions this user may take now, and the history. */
export default function RequisitionDetailPage() {
  const { id } = useParams();
  const company = useCurrentCompany()?.slug;
  const query = useRequisition(company ?? "", id);
  if (!company || !id) return <NotFoundPage />;
  if (query.isLoading) return <LoadingScreen label="Loading requisition…" />;
  if (query.isError) {
    if (query.error.status === 404) return <NotFoundPage />;
    return (
      <MessageScreen title="The requisition could not be loaded">
        {query.error.detail || query.error.title}
      </MessageScreen>
    );
  }
  if (!query.data) return <NotFoundPage />;
  return <RequisitionBody requisition={query.data} company={company} />;
}
