import { Alert, Button, Dialog, DialogActions, DialogContent, DialogTitle } from "@mui/material";
import { useId } from "react";
import { Link } from "react-router";
import { useOpenApplications, type BlacklistEntry } from "@/api/hooks/blacklist";
import { Icon } from "@/shared/components/feedback";
import { formatDateTime } from "@/shared/utils/format";
import { ReasonChip, StatusChip } from "../chips";

export interface EntryDialogProps {
  company: string;
  /** The entry as the list or the add response gave it (masked values). */
  entry: BlacklistEntry;
  /** Opened straight after an add: leads with the outcome. */
  justAdded?: boolean;
  onClose(): void;
}

function Detail({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div className="flex flex-col">
      <dt className="text-xs text-ink-3">{label}</dt>
      <dd className="m-0 text-sm text-ink-1">{children}</dd>
    </div>
  );
}

/**
 * One blacklist entry with the open applications of that contact. Nothing here rejects anyone: HR
 * opens each application in Applicants and decides (plan "Effect"). Counts for other companies are a
 * number only.
 */
export function EntryDialog({ company, entry, justAdded, onClose }: EntryDialogProps) {
  const titleId = useId();
  const open = useOpenApplications(company, entry.active ? entry.id : undefined);
  const mine = open.data?.results ?? [];
  const others = open.data?.otherCompanyCount ?? 0;
  const total = mine.length + others;

  return (
    <Dialog open onClose={onClose} fullWidth maxWidth="md" aria-labelledby={titleId}>
      <DialogTitle id={titleId}>
        {justAdded ? "Added to the blacklist" : "Blacklist entry"}
      </DialogTitle>
      <DialogContent className="flex flex-col gap-3">
        <dl className="m-0 grid grid-cols-2 gap-3 md:grid-cols-3">
          <Detail label="Email">{entry.emailMasked || "—"}</Detail>
          <Detail label="Phone">{entry.phoneMasked || "—"}</Detail>
          <Detail label="Status">
            <StatusChip value={entry.active ? "active" : "removed"} />
          </Detail>
          <Detail label="Reason">
            <ReasonChip value={entry.reason} />
          </Detail>
          <Detail label="Added">
            {formatDateTime(entry.addedAt)} by {entry.addedBy?.name ?? "—"} in{" "}
            {entry.addedInCompany.name}
          </Detail>
          <Detail label="Note">{entry.note || "—"}</Detail>
          {!entry.active ? (
            <>
              <Detail label="Removed">
                {formatDateTime(entry.removedAt)} by {entry.removedBy?.name ?? "—"}
              </Detail>
              <Detail label="Removal reason">{entry.removeReason || "—"}</Detail>
            </>
          ) : null}
        </dl>

        {entry.active ? (
          <section aria-labelledby={`${titleId}-open`} className="flex flex-col gap-2">
            <h3 id={`${titleId}-open`} className="m-0 text-base font-semibold">
              Open applications from this contact
            </h3>
            {open.isLoading ? (
              <p className="m-0 text-sm text-ink-2" role="status">
                Loading…
              </p>
            ) : open.isError ? (
              <Alert severity="error">The open applications could not be loaded.</Alert>
            ) : (
              <>
                {total === 0 ? (
                  <p className="m-0 text-sm text-ink-2">No open applications from this contact.</p>
                ) : (
                  <Alert severity="info" icon={<Icon name="Info" size={18} decorative />}>
                    {total} open {total === 1 ? "application" : "applications"} from this contact.
                    Nothing has been rejected: open each one in Applicants and reject it or keep it.
                  </Alert>
                )}
                {mine.length > 0 ? (
                  <table className="w-full border-collapse text-sm">
                    <caption className="sr-only">Open applications in this company</caption>
                    <thead>
                      <tr className="text-left text-ink-3">
                        <th scope="col" className="py-1 pr-3 font-medium">
                          Application
                        </th>
                        <th scope="col" className="py-1 pr-3 font-medium">
                          Job
                        </th>
                        <th scope="col" className="py-1 pr-3 font-medium">
                          Stage
                        </th>
                        <th scope="col" className="py-1 font-medium">
                          Applied
                        </th>
                      </tr>
                    </thead>
                    <tbody>
                      {mine.map((a) => (
                        <tr key={a.applicationId} className="border-t border-line">
                          <td className="py-1 pr-3">
                            <Link
                              className="font-mono text-brand underline"
                              to={`/c/${a.companySlug}/applicants/${a.applicationId}`}
                              onClick={onClose}
                            >
                              {a.number}
                            </Link>
                          </td>
                          <td className="py-1 pr-3">{a.jobTitle}</td>
                          <td className="py-1 pr-3">{a.stageLabel}</td>
                          <td className="py-1">{formatDateTime(a.submittedAt)}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                ) : null}
                {others > 0 ? (
                  <p className="m-0 text-sm text-ink-2">
                    {others} more open {others === 1 ? "application" : "applications"} in other
                    companies. Their HR admins have been told.
                  </p>
                ) : null}
              </>
            )}
          </section>
        ) : null}
      </DialogContent>
      <DialogActions>
        <Button variant="contained" onClick={onClose}>
          Close
        </Button>
      </DialogActions>
    </Dialog>
  );
}
