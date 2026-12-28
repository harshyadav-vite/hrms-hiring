import {
  Alert,
  Button,
  Dialog,
  DialogActions,
  DialogContent,
  DialogTitle,
  OutlinedInput,
} from "@mui/material";
import { useId, useState } from "react";
import { toast } from "sonner";
import { normalizeError, toastApiError } from "@/api/errors";
import { useDeactivateCompany, type AdminCompany } from "@/api/hooks/adminCompanies";
import { FieldShell } from "@/shared/components/fields";
import { onCtrlEnter } from "@/shared/layout/shortcuts";

const MIN_REASON = 5;
const MAX_REASON = 500;

interface Props {
  company: AdminCompany | null;
  onClose(): void;
}

/**
 * Deactivate a company: a typed reason and a plain statement of what happens. The server refuses
 * while any job is published (409 COMPANY_HAS_PUBLISHED_JOBS, jobs listed in `fieldErrors.jobs`);
 * the dialog then shows those jobs and stays open so the admin can close them and try again.
 */
export function DeactivateDialog({ company, onClose }: Props) {
  // Remount per company so a stale reason or job list never shows for another one.
  return company ? <DeactivateForm key={company.id} company={company} onClose={onClose} /> : null;
}

function DeactivateForm({ company, onClose }: { company: AdminCompany; onClose(): void }) {
  const titleId = useId();
  const reasonId = useId();
  const deactivate = useDeactivateCompany();
  const [reason, setReason] = useState("");
  const [touched, setTouched] = useState(false);
  const [blockedBy, setBlockedBy] = useState<string[] | null>(null);
  // The server lists at most 20 jobs and ends its message with "and more" when there are others.
  const [moreJobs, setMoreJobs] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);

  const trimmed = reason.trim();
  const reasonError =
    touched && trimmed.length < MIN_REASON
      ? `Give a reason of at least ${MIN_REASON} characters.`
      : undefined;
  const publishedNow = company.openJobs ?? 0;

  const submit = () => {
    setTouched(true);
    setProblem(null);
    if (trimmed.length < MIN_REASON) return;
    deactivate.mutate(
      { id: company.id, reason: trimmed },
      {
        onSuccess: () => {
          toast.success(`${company.name} is deactivated`);
          onClose();
        },
        onError: (e) => {
          const error = normalizeError(e);
          if (error.code === "COMPANY_HAS_PUBLISHED_JOBS") {
            setBlockedBy(error.fieldErrors.jobs ?? []);
            setMoreJobs(/and more/i.test(error.detail));
            return;
          }
          setBlockedBy(null);
          if (error.status === 409 || error.status === 404) {
            setProblem(error.detail || error.title);
            return;
          }
          toastApiError(e, "Could not deactivate the company");
        },
      },
    );
  };

  return (
    <Dialog
      open
      onClose={deactivate.isPending ? undefined : onClose}
      maxWidth="sm"
      fullWidth
      aria-labelledby={titleId}
      onKeyDown={onCtrlEnter(submit)}
    >
      <DialogTitle id={titleId}>Deactivate {company.name}?</DialogTitle>
      <DialogContent>
        <div className="flex flex-col gap-3 pt-1">
          {blockedBy !== null ? (
            <Alert severity="error" role="alert">
              <strong>This company still has published jobs.</strong> Close them first, then
              deactivate. Paused jobs do not block this.
              {blockedBy.length > 0 ? (
                <ul className="m-0 mt-1 pl-5" aria-label="Published jobs">
                  {blockedBy.map((title, index) => (
                    <li key={index}>{title}</li>
                  ))}
                  {moreJobs ? <li>…and more (close every published job)</li> : null}
                </ul>
              ) : null}
            </Alert>
          ) : publishedNow > 0 ? (
            <Alert severity="warning">
              This company has {publishedNow} published {publishedNow === 1 ? "job" : "jobs"}.
              Deactivation is refused until they are closed.
            </Alert>
          ) : null}
          {problem ? (
            <Alert severity="error" role="alert">
              {problem}
            </Alert>
          ) : null}
          <div className="text-sm text-ink-2">
            <p className="m-0">What happens when you deactivate it:</p>
            <ul className="m-0 mt-1 pl-5">
              <li>
                <strong>Its members lose access at once</strong>, including HR admins. Their
                accounts and their access to other companies are not touched.
              </li>
              <li>The company leaves the company selector and its careers site shows not found.</li>
              <li>Candidates who already applied can still open their status link (read-only).</li>
              <li>Nothing is deleted. You can reactivate the company later.</li>
            </ul>
          </div>
          <FieldShell
            label="Reason"
            required
            id={reasonId}
            error={reasonError}
            hint="Kept in the activity log."
            className="flex flex-col gap-1"
          >
            {(a11y) => (
              <OutlinedInput
                id={a11y.id}
                value={reason}
                onChange={(e) => setReason(e.target.value)}
                onBlur={() => setTouched(true)}
                error={Boolean(reasonError)}
                multiline
                rows={2}
                fullWidth
                autoComplete="off"
                inputProps={{
                  maxLength: MAX_REASON,
                  "aria-describedby": a11y["aria-describedby"],
                  "aria-invalid": a11y["aria-invalid"],
                  "aria-required": a11y["aria-required"],
                }}
              />
            )}
          </FieldShell>
        </div>
      </DialogContent>
      <DialogActions>
        <Button onClick={onClose} disabled={deactivate.isPending}>
          Cancel
        </Button>
        <Button variant="contained" color="error" onClick={submit} disabled={deactivate.isPending}>
          {deactivate.isPending ? "Deactivating…" : "Deactivate company"}
        </Button>
      </DialogActions>
    </Dialog>
  );
}
