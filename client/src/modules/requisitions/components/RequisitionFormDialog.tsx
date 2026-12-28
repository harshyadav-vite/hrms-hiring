import { zodResolver } from "@hookform/resolvers/zod";
import { Alert, Button, Dialog, DialogActions, DialogContent, DialogTitle } from "@mui/material";
import { useCallback, useEffect, useId, useMemo, useState } from "react";
import { FormProvider, useForm, useWatch } from "react-hook-form";
import { toast } from "sonner";
import { applyFieldErrors, normalizeError } from "@/api/errors";
import { useMasterOptions } from "@/api/hooks/masters";
import { useSaveRequisition, type Requisition } from "@/api/hooks/requisitions";
import { useConfirm } from "@/shared/components/confirm";
import {
  DateField,
  MoneyField,
  SelectField,
  TextField,
  focusFirstInvalid,
} from "@/shared/components/fields";
import { FieldGroup } from "@/shared/components/layout-kit";
import { onCtrlEnter } from "@/shared/layout/shortcuts";
import {
  LIMITS,
  REASON_OPTIONS,
  emptyValues,
  requisitionSchema,
  toFormValues,
  toInput,
  type RequisitionFormValues,
} from "../schemas";

export interface RequisitionFormDialogProps {
  company: string;
  /** Present = edit this requisition; absent = raise a new one. */
  requisition?: Requisition | undefined;
  open: boolean;
  onClose(): void;
  onSaved?(saved: Requisition): void;
}

const JUSTIFICATION_HINT: Record<string, string> = {
  replacement: "Why this replacement is needed",
  rehire: "Why this person is being rehired",
};
const justificationHint = (reason: string) =>
  JUSTIFICATION_HINT[reason] ?? "Why this role is needed";

/**
 * Raise or edit a requisition (draft or returned). Ctrl+Enter saves, server field errors land on the
 * fields, and closing with unsaved changes asks first. "Replacing whom", grade and justification are
 * required when the reason is a replacement (F01). A rehire needs the former employee and a
 * justification.
 */
export function RequisitionFormDialog({
  company,
  requisition,
  open,
  onClose,
  onSaved,
}: RequisitionFormDialogProps) {
  const titleId = useId();
  const confirm = useConfirm();
  const save = useSaveRequisition(company);
  const departments = useMasterOptions(company, "departments");
  const [formError, setFormError] = useState<string | null>(null);
  const form = useForm<RequisitionFormValues>({
    resolver: zodResolver(requisitionSchema),
    defaultValues: emptyValues,
  });
  const { reset } = form;
  const reason = useWatch({ control: form.control, name: "reason" });
  const dirty = form.formState.isDirty;
  const replacement = reason === "replacement";
  const rehire = reason === "rehire";

  useEffect(() => {
    if (open) {
      reset(requisition ? toFormValues(requisition) : emptyValues);
      setFormError(null);
    }
  }, [open, requisition, reset]);

  // The browser's own prompt covers a closed tab or a reload while there are unsaved changes.
  useEffect(() => {
    if (!open || !dirty) return undefined;
    const warn = (e: BeforeUnloadEvent) => e.preventDefault();
    window.addEventListener("beforeunload", warn);
    return () => window.removeEventListener("beforeunload", warn);
  }, [open, dirty]);

  const departmentOptions = useMemo(() => {
    const options = (departments.data ?? []).map((d) => ({
      value: d.id,
      label: d.code ? `${d.label} (${d.code})` : d.label,
    }));
    // An edited requisition keeps its department even if it has been deactivated since.
    if (requisition && !options.some((o) => o.value === requisition.departmentId)) {
      options.push({ value: requisition.departmentId, label: requisition.departmentName });
    }
    return options;
  }, [departments.data, requisition]);

  const close = useCallback(async () => {
    if (dirty) {
      const ok = await confirm({
        title: "Discard your changes?",
        body: "You have unsaved changes to this requisition. If you close now they are lost.",
        confirmLabel: "Discard changes",
        tone: "danger",
      });
      if (!ok) return;
    }
    onClose();
  }, [dirty, confirm, onClose]);

  const submit = form.handleSubmit(
    async (values) => {
      setFormError(null);
      try {
        const saved = await save.mutateAsync({
          ...(requisition ? { id: requisition.id, expectedUpdatedAt: requisition.updatedAt } : {}),
          values: toInput(values),
        });
        toast.success(requisition ? "Requisition saved" : "Requisition saved as a draft");
        reset(values); // not dirty any more, so closing does not ask
        onSaved?.(saved);
        onClose();
      } catch (e) {
        const error = normalizeError(e);
        if (error.code === "STALE_WRITE") {
          setFormError(
            "Someone else changed this requisition while you were editing. Close this window, reopen it and try again.",
          );
        } else if (error.code === "REQUISITION_LOCKED") {
          setFormError(
            "This requisition is approved and locked. For more openings, raise a new requisition.",
          );
        } else if (!applyFieldErrors(e, form.setError)) {
          setFormError(error.detail || error.title);
        }
      }
    },
    (errors) => focusFirstInvalid(errors, form.setFocus),
  );

  return (
    <Dialog
      open={open}
      onClose={() => void close()}
      fullWidth
      maxWidth="md"
      aria-labelledby={titleId}
      onKeyDown={onCtrlEnter(() => void submit())}
      slotProps={{ transition: { onEntered: () => form.setFocus("roleTitle") } }}
    >
      <DialogTitle id={titleId}>{requisition ? "Edit requisition" : "New requisition"}</DialogTitle>
      <FormProvider {...form}>
        <form onSubmit={(e) => void submit(e)} noValidate>
          <DialogContent className="flex flex-col gap-3">
            {formError ? (
              <Alert severity="error" role="alert">
                {formError}
              </Alert>
            ) : null}
            {requisition?.state === "returned" && requisition.decisionNote ? (
              <Alert severity="warning">
                Returned by {requisition.decidedByName ?? "the approver"}:{" "}
                {requisition.decisionNote}
              </Alert>
            ) : null}
            <FieldGroup title="Role">
              <TextField<RequisitionFormValues>
                name="roleTitle"
                label="Role title"
                required
                autoComplete="off"
                maxLength={LIMITS.roleTitle}
              />
              <SelectField<RequisitionFormValues>
                name="department"
                label="Department"
                required
                options={departmentOptions}
                placeholder={departments.isLoading ? "Loading…" : "Select a department"}
              />
              <SelectField<RequisitionFormValues>
                name="reason"
                label="Reason"
                required
                options={REASON_OPTIONS}
                placeholder="Select a reason"
              />
              <TextField<RequisitionFormValues>
                name="grade"
                label="Grade or level"
                required={replacement}
                autoComplete="off"
                maxLength={LIMITS.grade}
              />
              {replacement ? (
                <TextField<RequisitionFormValues>
                  name="replacingWhom"
                  label="Replacing whom"
                  required
                  autoComplete="off"
                  maxLength={LIMITS.replacingWhom}
                />
              ) : null}
              {rehire ? (
                <>
                  <TextField<RequisitionFormValues>
                    name="formerEmployeeName"
                    label="Former employee name"
                    required
                    autoComplete="off"
                    maxLength={LIMITS.formerEmployeeName}
                  />
                  <TextField<RequisitionFormValues>
                    name="formerEmployeeId"
                    label="Former employee ID"
                    required
                    autoComplete="off"
                    maxLength={LIMITS.formerEmployeeId}
                    hint="Their employee ID from when they worked here"
                  />
                </>
              ) : null}
            </FieldGroup>
            <FieldGroup title="Openings, budget and dates">
              <TextField<RequisitionFormValues>
                name="openings"
                label="Openings"
                required
                inputMode="numeric"
                autoComplete="off"
                maxLength={4}
                hint="How many people to hire for this role"
              />
              <DateField<RequisitionFormValues>
                name="targetJoining"
                label="Target joining date"
                hint="DD-MM-YYYY, when the new hire should ideally start"
              />
              <MoneyField<RequisitionFormValues>
                name="budgetMin"
                label="Budget from (₹ per year)"
                hint="Whole rupees, for example 6,00,000"
              />
              <MoneyField<RequisitionFormValues>
                name="budgetMax"
                label="Budget to (₹ per year)"
                hint="Whole rupees, for example 9,00,000"
              />
            </FieldGroup>
            <FieldGroup title="Justification" columns={1}>
              <TextField<RequisitionFormValues>
                name="justification"
                label="Justification"
                required={replacement || rehire}
                multiline
                rows={3}
                maxLength={LIMITS.justification}
                hint={justificationHint(reason)}
              />
            </FieldGroup>
          </DialogContent>
          <DialogActions>
            <Button variant="text" onClick={() => void close()}>
              Cancel
            </Button>
            <Button type="submit" variant="contained" disabled={save.isPending}>
              {save.isPending ? "Saving…" : "Save"}
            </Button>
          </DialogActions>
        </form>
      </FormProvider>
    </Dialog>
  );
}
