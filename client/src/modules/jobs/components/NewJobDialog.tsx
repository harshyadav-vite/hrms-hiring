import { zodResolver } from "@hookform/resolvers/zod";
import { Alert, Button, Dialog, DialogActions, DialogContent, DialogTitle } from "@mui/material";
import { useEffect, useId, useMemo, useState } from "react";
import { FormProvider, useForm } from "react-hook-form";
import { Link } from "react-router";
import { z } from "zod";
import { applyFieldErrors, normalizeError } from "@/api/errors";
import { useCreateJob, useEligibleRequisitions } from "@/api/hooks/jobs";
import { usePermission } from "@/shared/auth";
import { SelectField, TextField, focusFirstInvalid } from "@/shared/components/fields";
import { onCtrlEnter } from "@/shared/layout/shortcuts";
import { MAX_OPENINGS, MAX_TITLE } from "../schemas";

interface NewJobValues {
  requisitionId: string;
  title: string;
  openings: string;
}

const schema = z.object({
  requisitionId: z.string().min(1, "Choose an approved requisition"),
  title: z.string().trim().max(MAX_TITLE, `Use ${MAX_TITLE} characters or fewer`),
  openings: z
    .string()
    .trim()
    .refine((v) => /^\d+$/.test(v) && Number(v) >= 1 && Number(v) <= MAX_OPENINGS, {
      message: "Enter a whole number, 1 or more",
    }),
});

export interface NewJobDialogProps {
  company: string;
  open: boolean;
  onClose(): void;
  /** Called with the new draft's id. */
  onCreated(id: string): void;
}

/** A job post starts from an approved requisition with free openings (F03). */
export function NewJobDialog({ company, open, onClose, onCreated }: NewJobDialogProps) {
  const titleId = useId();
  const canSeeRequisitions = usePermission("requisitions.view");
  const eligible = useEligibleRequisitions(company, open);
  const create = useCreateJob(company);
  const [formError, setFormError] = useState<string | null>(null);
  const form = useForm<NewJobValues>({
    resolver: zodResolver(schema),
    defaultValues: { requisitionId: "", title: "", openings: "1" },
    mode: "onChange",
  });
  const { reset, setValue } = form;
  const requisitionId = form.watch("requisitionId");
  const rows = useMemo(() => eligible.data ?? [], [eligible.data]);
  const chosen = rows.find((r) => r.id === requisitionId);

  useEffect(() => {
    if (open) {
      reset({ requisitionId: "", title: "", openings: "1" });
      setFormError(null);
    }
  }, [open, reset]);
  useEffect(() => {
    // The post starts with the requisition's role and the openings still free; both can be changed.
    if (chosen) {
      setValue("title", chosen.roleTitle);
      setValue("openings", String(chosen.remaining), { shouldValidate: true });
    }
  }, [chosen, setValue]);

  const options = useMemo(
    () =>
      rows.map((r) => ({
        value: r.id,
        label: `${r.number ?? "Requisition"} · ${r.roleTitle} · ${r.departmentName} · ${r.remaining} of ${r.openings} openings free`,
      })),
    [rows],
  );

  const submit = form.handleSubmit(
    async (values) => {
      setFormError(null);
      try {
        const job = await create.mutateAsync({
          requisitionId: values.requisitionId,
          ...(values.title.trim() ? { title: values.title.trim() } : {}),
          openings: Number(values.openings),
        });
        onCreated(job.id);
      } catch (e) {
        if (!applyFieldErrors(e, form.setError)) {
          const err = normalizeError(e);
          setFormError(err.detail || err.title);
        }
      }
    },
    (errors) => focusFirstInvalid(errors, form.setFocus),
  );

  const noneEligible = !eligible.isLoading && !eligible.isError && rows.length === 0;
  const remaining = chosen?.remaining;

  return (
    <Dialog
      open={open}
      onClose={onClose}
      fullWidth
      maxWidth="sm"
      aria-labelledby={titleId}
      onKeyDown={onCtrlEnter(() => void submit())}
      slotProps={{ transition: { onEntered: () => form.setFocus("requisitionId") } }}
    >
      <DialogTitle id={titleId}>New job post</DialogTitle>
      <FormProvider {...form}>
        <form onSubmit={(e) => void submit(e)} noValidate>
          <DialogContent className="flex flex-col gap-3">
            <p className="m-0 text-sm text-ink-2">
              A job post is created from an approved requisition. Its openings cannot go beyond the
              requisition&apos;s.
            </p>
            {formError ? (
              <Alert severity="error" role="alert">
                {formError}
              </Alert>
            ) : null}
            {eligible.isError ? (
              <Alert severity="error" role="alert">
                Could not load the requisitions. Close this window and try again.
              </Alert>
            ) : null}
            {noneEligible ? (
              <Alert severity="info">
                No approved requisition has openings left.{" "}
                {canSeeRequisitions ? (
                  <Link to={`/c/${company}/requisitions`} className="text-brand-text">
                    Go to requisitions
                  </Link>
                ) : (
                  "Ask the HR admin to approve one."
                )}
              </Alert>
            ) : null}
            <SelectField<NewJobValues>
              name="requisitionId"
              label="Requisition"
              required
              options={options}
              placeholder={eligible.isLoading ? "Loading…" : "Choose an approved requisition"}
              disabled={noneEligible}
            />
            {chosen?.reason === "rehire" ? (
              <Alert severity="info" data-testid="rehire-defaults-note">
                Rehire defaults will be applied: its own stage template, Link only visibility, a
                shorter application form and no test set. You can change these in the job.
              </Alert>
            ) : null}
            <TextField<NewJobValues>
              name="title"
              label="Job title"
              maxLength={MAX_TITLE}
              hint="Starts as the requisition's role. You can change it later."
            />
            <TextField<NewJobValues>
              name="openings"
              label="Openings"
              required
              inputMode="numeric"
              maxLength={String(MAX_OPENINGS).length}
              hint={
                remaining !== undefined
                  ? `Up to ${remaining} still free on this requisition.`
                  : undefined
              }
            />
          </DialogContent>
          <DialogActions>
            <Button variant="text" onClick={onClose}>
              Cancel
            </Button>
            <Button type="submit" variant="contained" disabled={create.isPending || noneEligible}>
              {create.isPending ? "Creating…" : "Create draft"}
            </Button>
          </DialogActions>
        </form>
      </FormProvider>
    </Dialog>
  );
}
