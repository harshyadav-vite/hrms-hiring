import { zodResolver } from "@hookform/resolvers/zod";
import { Alert, Button, Dialog, DialogActions, DialogContent, DialogTitle } from "@mui/material";
import { useEffect, useId, useState } from "react";
import { FormProvider, useForm } from "react-hook-form";
import { applyFieldErrors, normalizeError } from "@/api/errors";
import {
  useAddBlacklistEntry,
  type BlacklistAdded,
  type BlacklistReason,
} from "@/api/hooks/blacklist";
import { PhoneField, SelectField, TextField, focusFirstInvalid } from "@/shared/components/fields";
import { onCtrlEnter } from "@/shared/layout/shortcuts";
import { REASON_OPTIONS } from "../chips";
import {
  addDefaults,
  addSchema,
  applicationDefaults,
  applicationSchema,
  NOTE_MAX,
  type AddFormValues,
  type ApplicationFormValues,
} from "../schemas";

export interface AddDialogProps {
  company: string;
  /** Drawer mode: the contact is read from this application on the server. */
  application?: {
    id: string;
    number: string;
    candidateName: string;
    /** Masked as the viewer sees it. */
    email: string;
    phone: string;
  };
  /** Drawer mode: why Save is off (already blocked). */
  blockedReason?: string | null;
  onAdded(added: BlacklistAdded): void;
  onClose(): void;
}

const REASON_HINT =
  "Never shown to the candidate. They see the same neutral message as for any refused application.";

/** Add to the blacklist: from the screen (email and/or phone) or for one application (reason + note). */
export function AddDialog({
  company,
  application,
  blockedReason,
  onAdded,
  onClose,
}: AddDialogProps) {
  const titleId = useId();
  const add = useAddBlacklistEntry(company);
  const [formError, setFormError] = useState<string | null>(null);
  const drawer = Boolean(application);

  const manual = useForm<AddFormValues>({
    resolver: zodResolver(addSchema),
    defaultValues: addDefaults,
  });
  const fromApplication = useForm<ApplicationFormValues>({
    resolver: zodResolver(applicationSchema),
    defaultValues: applicationDefaults,
  });
  // Each mode uses its own form; the fields shared by both (reason, note) have the same names.
  const form = (drawer ? fromApplication : manual) as unknown as ReturnType<
    typeof useForm<AddFormValues>
  >;

  useEffect(() => setFormError(null), [drawer]);

  const send = async (body: Parameters<typeof add.mutateAsync>[0]) => {
    setFormError(null);
    try {
      onAdded(await add.mutateAsync(body));
    } catch (e) {
      const error = normalizeError(e);
      if (error.code === "CONFLICT") {
        setFormError("Already blacklisted. Nothing was added.");
      } else if (!applyFieldErrors(e, form.setError)) {
        setFormError(error.detail || error.title);
      }
    }
  };

  const submit = form.handleSubmit(
    async (values) => {
      if (application) {
        if (blockedReason) return;
        await send({
          applicationId: application.id,
          reason: values.reason as BlacklistReason,
          note: values.note.trim(),
        });
        return;
      }
      await send({
        ...(values.email.trim() ? { email: values.email.trim() } : {}),
        ...(values.phone ? { phone: values.phone } : {}),
        reason: values.reason as BlacklistReason,
        note: values.note.trim(),
      });
    },
    (errors) => focusFirstInvalid(errors, form.setFocus),
  );

  const saveDisabled = add.isPending || Boolean(blockedReason);
  return (
    <Dialog
      open
      onClose={onClose}
      fullWidth
      maxWidth="sm"
      aria-labelledby={titleId}
      onKeyDown={onCtrlEnter(() => void submit())}
      slotProps={{
        transition: { onEntered: () => form.setFocus(drawer ? "reason" : "email") },
      }}
    >
      <DialogTitle id={titleId}>
        {drawer ? "Blacklist this email and phone" : "Add to the blacklist"}
      </DialogTitle>
      <FormProvider {...form}>
        <form onSubmit={(e) => void submit(e)} noValidate>
          <DialogContent className="flex flex-col gap-3">
            <p className="m-0 text-sm text-ink-2">
              The block applies to every company. It stops a new application or code request from
              this contact. Applications already open are listed for you to reject or keep; nothing
              is rejected automatically.
            </p>
            {application ? (
              <dl className="m-0 grid grid-cols-2 gap-2 rounded border border-line bg-surface-2 p-2 text-sm">
                <div>
                  <dt className="text-xs text-ink-3">Application</dt>
                  <dd className="m-0">
                    <span className="font-mono">{application.number}</span> ·{" "}
                    {application.candidateName}
                  </dd>
                </div>
                <div>
                  <dt className="text-xs text-ink-3">Contact</dt>
                  <dd className="m-0">
                    {application.email || "—"} · {application.phone || "—"}
                  </dd>
                </div>
              </dl>
            ) : null}
            {blockedReason ? (
              <Alert severity="warning" role="status">
                {blockedReason}
              </Alert>
            ) : null}
            {formError ? (
              <Alert severity="error" role="alert">
                {formError}
              </Alert>
            ) : null}
            {!drawer ? (
              <div className="grid gap-3 md:grid-cols-2">
                <TextField<AddFormValues>
                  name="email"
                  label="Email address"
                  type="email"
                  inputMode="email"
                  autoComplete="off"
                  maxLength={254}
                  hint="Dots, plus-tags and case are ignored"
                />
                <PhoneField<AddFormValues> name="phone" label="Phone number" />
              </div>
            ) : null}
            <SelectField<AddFormValues>
              name="reason"
              label="Reason"
              required
              options={REASON_OPTIONS}
              placeholder="Select a reason"
              hint={REASON_HINT}
            />
            <TextField<AddFormValues>
              name="note"
              label="Note"
              required
              multiline
              rows={3}
              maxLength={NOTE_MAX}
              hint="What happened, for the record. Do not type the email or phone in the note."
            />
          </DialogContent>
          <DialogActions>
            <Button variant="text" onClick={onClose}>
              Cancel
            </Button>
            <Button type="submit" variant="contained" color="error" disabled={saveDisabled}>
              {add.isPending ? "Adding…" : "Add to blacklist"}
            </Button>
          </DialogActions>
        </form>
      </FormProvider>
    </Dialog>
  );
}
