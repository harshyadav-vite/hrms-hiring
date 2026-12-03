import { zodResolver } from "@hookform/resolvers/zod";
import { Alert, Button, Dialog, DialogActions, DialogContent, DialogTitle } from "@mui/material";
import { useEffect, useId, useState } from "react";
import { FormProvider, useForm } from "react-hook-form";
import { toast } from "sonner";
import { applyFieldErrors, normalizeError } from "@/api/errors";
import { useCreateStage, useUpdateStage, type StageRow } from "@/api/hooks/stages";
import { TextField, focusFirstInvalid } from "@/shared/components/fields";
import { onCtrlEnter } from "@/shared/layout/shortcuts";
import {
  CANDIDATE_LABEL_MAX,
  DEFAULT_CANDIDATE_LABEL,
  STAGE_NAME_MAX,
  stageSchema,
  type StageFormValues,
} from "../schemas";

export interface StageDialogProps {
  company: string;
  /** Present = edit this stage; absent = create. */
  stage?: StageRow | undefined;
  open: boolean;
  onClose(): void;
}

/** Create or edit a custom sub-stage. Ctrl+Enter saves; server field errors land on the fields. */
export function StageDialog({ company, stage, open, onClose }: StageDialogProps) {
  const titleId = useId();
  const create = useCreateStage(company);
  const update = useUpdateStage(company);
  const [formError, setFormError] = useState<string | null>(null);
  const form = useForm<StageFormValues>({
    resolver: zodResolver(stageSchema),
    defaultValues: { name: "", candidateLabel: DEFAULT_CANDIDATE_LABEL },
  });
  const { reset } = form;
  useEffect(() => {
    if (open) {
      reset({
        name: stage?.name ?? "",
        candidateLabel: stage?.candidateLabel ?? DEFAULT_CANDIDATE_LABEL,
      });
      setFormError(null);
    }
  }, [open, stage, reset]);

  const pending = create.isPending || update.isPending;
  const submit = form.handleSubmit(
    async (values) => {
      setFormError(null);
      try {
        if (stage) {
          await update.mutateAsync({ id: stage.id, expectedUpdatedAt: stage.updatedAt, ...values });
          toast.success("Saved stage");
        } else {
          await create.mutateAsync(values);
          toast.success("Added stage");
        }
        onClose();
      } catch (e) {
        const error = normalizeError(e);
        if (error.code === "STALE_WRITE") {
          setFormError(
            "Someone else changed this stage while you were editing. Close this window, reopen it and try again.",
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
      onClose={onClose}
      fullWidth
      maxWidth="xs"
      aria-labelledby={titleId}
      onKeyDown={onCtrlEnter(() => void submit())}
      slotProps={{ transition: { onEntered: () => form.setFocus("name") } }}
    >
      <DialogTitle id={titleId}>{stage ? "Edit stage" : "New stage"}</DialogTitle>
      <FormProvider {...form}>
        <form onSubmit={(e) => void submit(e)} noValidate>
          <DialogContent className="flex flex-col gap-3">
            {formError ? (
              <Alert severity="error" role="alert">
                {formError}
              </Alert>
            ) : null}
            <TextField<StageFormValues>
              name="name"
              label="Stage name"
              required
              autoComplete="off"
              maxLength={STAGE_NAME_MAX}
              hint="Shown to staff as a kanban column and in the stage filter."
            />
            <TextField<StageFormValues>
              name="candidateLabel"
              label="What the candidate sees"
              required
              autoComplete="off"
              maxLength={CANDIDATE_LABEL_MAX}
              hint="The status shown on the candidate's status page while they are in this stage."
            />
          </DialogContent>
          <DialogActions>
            <Button variant="text" onClick={onClose}>
              Cancel
            </Button>
            <Button type="submit" variant="contained" disabled={pending}>
              {pending ? "Saving…" : "Save"}
            </Button>
          </DialogActions>
        </form>
      </FormProvider>
    </Dialog>
  );
}
