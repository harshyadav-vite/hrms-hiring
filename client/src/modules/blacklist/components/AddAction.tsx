import { Alert, Button, Dialog, DialogActions, DialogContent, DialogTitle } from "@mui/material";
import { useEffect, useId, useMemo, useState } from "react";
import type { ApplicationRow } from "@/app/registry-types";
import { useEntriesForApplication, type BlacklistAdded } from "@/api/hooks/blacklist";
import { setKnownBlocked } from "../blockedCache";
import { AddDialog } from "./AddDialog";
import { EntryDialog } from "./EntryDialog";

interface Contact {
  number: string;
  candidateName: string;
  email: string;
  phone: string;
}

function contactOf(row: ApplicationRow): Contact {
  const text = (v: unknown) => (typeof v === "string" ? v : "");
  return {
    number: text(row["number"]),
    candidateName: text(row["candidateName"]),
    email: text(row["email"]),
    phone: text(row["phone"]),
  };
}

/**
 * The drawer's "Blacklist this email/phone". The server reads the candidate's contact (the browser
 * never gets a plain value), so this asks only for reason and note. If the contact is already
 * blocked the dialog says so and Save stays off.
 */
export function AddAction({
  company,
  application,
  onDone,
  onClose,
}: {
  company: string;
  application: ApplicationRow;
  onDone(): void;
  onClose(): void;
}) {
  const titleId = useId();
  const contact = contactOf(application);
  const matches = useEntriesForApplication(company, application.id);
  const [added, setAdded] = useState<BlacklistAdded | null>(null);

  // Covered = every contact the candidate has is on an active entry.
  const covered = useMemo(() => {
    const entries = matches.data ?? [];
    if (!matches.data) return false;
    // `matchedBy` is worked out by the server from the hashes: an entry that matched only the phone
    // does not cover the email, even if the entry also holds some other email.
    const email = entries.some((e) => e.matchedBy.email);
    const phone = contact.phone === "" || entries.some((e) => e.matchedBy.phone);
    return email && phone;
  }, [matches.data, contact.phone]);

  useEffect(() => {
    if (matches.data) setKnownBlocked(company, application.id, covered);
  }, [matches.data, covered, application.id, company]);

  if (added) {
    return (
      <EntryDialog
        company={company}
        entry={added}
        justAdded
        onClose={() => {
          setKnownBlocked(company, application.id, true);
          onDone();
          onClose();
        }}
      />
    );
  }

  if (matches.isLoading || matches.isError) {
    return (
      <Dialog open onClose={onClose} fullWidth maxWidth="xs" aria-labelledby={titleId}>
        <DialogTitle id={titleId}>Blacklist this email and phone</DialogTitle>
        <DialogContent>
          {matches.isError ? (
            <Alert severity="error">
              We could not check whether this contact is already blacklisted. Close and try again.
            </Alert>
          ) : (
            <p className="m-0 text-sm text-ink-2" role="status">
              Checking the blacklist…
            </p>
          )}
        </DialogContent>
        <DialogActions>
          <Button variant="text" onClick={onClose}>
            Close
          </Button>
        </DialogActions>
      </Dialog>
    );
  }

  return (
    <AddDialog
      company={company}
      application={{ id: application.id, ...contact }}
      blockedReason={covered ? "Already blacklisted: this contact is already blocked." : null}
      onAdded={setAdded}
      onClose={onClose}
    />
  );
}
