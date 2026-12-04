import { zodResolver } from "@hookform/resolvers/zod";
import { Alert, Button, Dialog, DialogActions, DialogContent, DialogTitle } from "@mui/material";
import { useQuery } from "@tanstack/react-query";
import { useEffect, useId, useMemo, useState } from "react";
import { FormProvider, useForm } from "react-hook-form";
import { toast } from "sonner";
import { normalizeError, toastApiError, useIdempotentMutation } from "@/api/errors";
import type { ApplicationRow } from "@/api/hooks/applications";
import { senderLabel, useSenders } from "@/api/hooks/companies";
import { checklistKey, fetchJobChecklist } from "@/api/hooks/checklists";
import {
  bulkRequestDocuments,
  useCreateDocumentRequest,
  useDocumentEligibility,
  type RequestInput,
} from "@/api/hooks/documents";
import { FormBuilder } from "@/form-engine/builder";
import type { FormSchema } from "@/form-engine/schema";
import { usePermission } from "@/shared/auth";
import { selectionBody, type BulkResult, type Selection } from "@/shared/components/bulk";
import { DateField, SelectField, TextField, focusFirstInvalid } from "@/shared/components/fields";
import { SentHistoryIcon, useRepeatSendCheck } from "@/shared/components/sent-history";
import { onCtrlEnter } from "@/shared/layout/shortcuts";
import { splitAddresses } from "@/modules/pipeline/schemas";
import { defaultDueDate, requestSchema, type RequestFormValues } from "./schemas";

interface Props {
  company: string;
  rows: ApplicationRow[];
  /** Several rows or a selection: the bulk request (each job's checklist as it is, one due date). */
  selection?: Selection;
  onDone(result?: BulkResult): void;
  onClose(): void;
}

const same = (a: unknown, b: unknown) => JSON.stringify(a) === JSON.stringify(b);

/** The checklist as the candidate will see it, one line each. */
function ItemSummary({ schema }: { schema: FormSchema }) {
  const items = schema.sections.flatMap((s) => s.items);
  if (items.length === 0)
    return <p className="m-0 text-sm text-ink-3">The checklist has no items.</p>;
  return (
    <ul className="m-0 flex list-none flex-col gap-1 p-0" aria-label="Documents to request">
      {items.map((q) => (
        <li key={q.id} className="flex items-center justify-between gap-2 text-sm">
          <span>{q.label}</span>
          <span className="text-xs text-ink-3">{q.required ? "Required" : "Optional"}</span>
        </li>
      ))}
    </ul>
  );
}

/**
 * Request documents (H06): the job's checklist, which can be changed for this candidate only, a due
 * date (default today + 7 days, I01), a company sender and CC/BCC on company addresses (J06). The server
 * checks the gate again and answers `GATE_NOT_MET` in plain words. Shows the (i) history icon and the
 * J09 warning when the same email went out in the last 24 hours.
 */
export function RequestDialog({ company, rows, selection, onDone, onClose }: Props) {
  const titleId = useId();
  const bulk = Boolean(selection);
  const first = rows[0];
  const ids = useMemo(() => rows.map((r) => r.id), [rows]);
  const canHistory = usePermission("messages.history.view");
  const senders = useSenders(company);
  const eligibility = useDocumentEligibility(company, first?.id ?? "", !bulk && Boolean(first));
  const checklist = useQuery({
    queryKey: checklistKey(company, first?.jobId ?? ""),
    queryFn: ({ signal }) => fetchJobChecklist(company, first?.jobId ?? "", signal),
    enabled: !bulk && Boolean(first),
    staleTime: 0,
  });
  const [edited, setEdited] = useState<FormSchema | null>(null);
  const [editing, setEditing] = useState(false);
  const [formError, setFormError] = useState<string | null>(null);
  const single = useCreateDocumentRequest(company);
  const many = useIdempotentMutation<Omit<RequestInput, "schema">, BulkResult>({
    mutationFn: (input, ctx) =>
      bulkRequestDocuments(
        company,
        selectionBody(selection as Selection),
        input,
        ctx.idempotencyKey,
      ),
  });

  const form = useForm<RequestFormValues>({
    resolver: zodResolver(requestSchema),
    defaultValues: { dueDate: defaultDueDate(), senderId: "", cc: "", bcc: "" },
  });
  const defaultSender = senders.data?.find((s) => s.isDefault)?.id ?? senders.data?.[0]?.id ?? "";
  useEffect(() => {
    if (defaultSender && !form.getValues("senderId")) form.setValue("senderId", defaultSender);
  }, [defaultSender, form]);
  const repeat = useRepeatSendCheck(company, ids, "documents_requested");

  const loaded = checklist.data?.schema;
  useEffect(() => {
    if (loaded && edited === null) setEdited(loaded);
  }, [loaded, edited]);
  const changed = loaded !== undefined && edited !== null && !same(loaded, edited);

  const notEligible = !bulk && eligibility.data && !eligibility.data.eligible;
  const count = selection ? (selection.mode === "ids" ? selection.ids.length : selection.count) : 1;
  const pending = single.isPending || many.isPending;
  const waiting = !bulk && (eligibility.isPending || checklist.isPending);

  const submit = form.handleSubmit(
    async (values) => {
      setFormError(null);
      const common = {
        dueDate: values.dueDate,
        senderId: values.senderId || null,
        cc: splitAddresses(values.cc),
        bcc: splitAddresses(values.bcc),
      };
      try {
        if (selection) {
          onDone(await many.mutateAsync(common));
        } else if (first) {
          await single.mutateAsync({
            applicationId: first.id,
            ...common,
            ...(changed && edited ? { schema: edited } : {}),
          });
          toast.success(`Documents requested from ${first.candidateName}`);
          onDone();
        }
      } catch (e) {
        const error = normalizeError(e);
        if (selection) toastApiError(e, "The bulk request failed.");
        else setFormError(error.detail || error.title);
      }
    },
    (errors) => focusFirstInvalid(errors, form.setFocus),
  );

  return (
    <Dialog
      open
      onClose={onClose}
      fullWidth
      maxWidth={editing ? "lg" : "sm"}
      aria-labelledby={titleId}
      onKeyDown={onCtrlEnter(() => void submit())}
    >
      <DialogTitle id={titleId}>
        {bulk ? `Request documents from ${count} candidates` : `Request documents`}
      </DialogTitle>
      <FormProvider {...form}>
        <form onSubmit={(e) => void submit(e)} noValidate>
          <DialogContent className="flex flex-col gap-3">
            {formError ? <Alert severity="error">{formError}</Alert> : null}
            {!bulk && first ? (
              <p className="m-0 text-sm text-ink-2">
                {first.candidateName} · {first.jobTitle}
              </p>
            ) : null}
            {notEligible ? (
              <Alert severity="warning">
                {eligibility.data?.reason ?? "Documents cannot be requested yet."}
              </Alert>
            ) : null}
            {bulk ? (
              <p className="m-0 text-sm text-ink-2">
                Each candidate is asked for the checklist of their own job, as it is now. Anyone who
                is not ready (not Qualified in the last round, or already asked) is skipped and
                listed afterwards.
              </p>
            ) : checklist.isError ? (
              <Alert severity="error">
                {normalizeError(checklist.error).detail ||
                  "We could not load the document checklist for this job."}
              </Alert>
            ) : edited ? (
              <div className="flex flex-col gap-2 rounded border border-line p-3">
                <div className="flex items-center justify-between gap-2">
                  <h3 className="m-0 text-sm font-semibold">Documents to request</h3>
                  <Button size="small" variant="text" onClick={() => setEditing((v) => !v)}>
                    {editing ? "Done editing" : "Change the list for this candidate"}
                  </Button>
                </div>
                {editing ? (
                  <div className="min-h-[420px]">
                    <FormBuilder kind="checklist" value={edited} onChange={setEdited} />
                  </div>
                ) : (
                  <ItemSummary schema={edited} />
                )}
                {changed ? (
                  <p className="m-0 text-xs text-ink-3">
                    Changed for this candidate only. The job&apos;s checklist stays as it was.
                  </p>
                ) : null}
              </div>
            ) : null}
            <DateField<RequestFormValues> name="dueDate" label="Last day to upload" required />
            <div className="flex items-center gap-1">
              <span className="text-sm text-ink-2">Email to the candidate</span>
              <SentHistoryIcon
                company={company}
                {...(bulk ? { applicationIds: ids } : { applicationId: first?.id ?? "" })}
                emailType="documents_requested"
                canView={canHistory}
              />
            </div>
            {repeat.recentIds.length > 0 ? (
              <Alert severity="warning">
                {repeat.recentIds.length === 1
                  ? "A documents request email was already sent to this candidate in the last 24 hours."
                  : `${repeat.recentIds.length} of these candidates were already sent a documents request in the last 24 hours.`}{" "}
                You can still send it.
              </Alert>
            ) : null}
            <SelectField<RequestFormValues>
              name="senderId"
              label="Send from"
              options={(senders.data ?? []).map((s) => ({ value: s.id, label: senderLabel(s) }))}
              placeholder="Company default"
            />
            <TextField<RequestFormValues>
              name="cc"
              label="CC"
              hint="Company email addresses only, separated by commas."
              autoComplete="off"
            />
            <TextField<RequestFormValues>
              name="bcc"
              label="BCC"
              hint="Company email addresses only."
              autoComplete="off"
            />
          </DialogContent>
          <DialogActions>
            <Button variant="text" onClick={onClose}>
              Cancel
            </Button>
            <Button
              type="submit"
              variant="contained"
              disabled={pending || waiting || Boolean(notEligible)}
            >
              {pending ? "Sending…" : bulk ? `Request from ${count}` : "Send request"}
            </Button>
          </DialogActions>
        </form>
      </FormProvider>
    </Dialog>
  );
}
