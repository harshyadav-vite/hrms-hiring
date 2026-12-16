import { zodResolver } from "@hookform/resolvers/zod";
import { Alert, Button, Dialog, DialogActions, DialogContent, DialogTitle } from "@mui/material";
import { useEffect, useId, useMemo, useState } from "react";
import { FormProvider, useForm } from "react-hook-form";
import { toast } from "sonner";
import { normalizeError } from "@/api/errors";
import {
  masterText,
  useSaveMaster,
  type MasterInput,
  type MasterKindConfig,
  type MasterRow,
} from "@/api/hooks/masters";
import { SelectField, TextField, focusFirstInvalid } from "@/shared/components/fields";
import { onCtrlEnter } from "@/shared/layout/shortcuts";
import { EMPTY_FORM_VALUES, labelMaxLength, masterSchema, type MasterFormValues } from "../schemas";

export interface MasterFormDialogProps {
  company: string;
  config: MasterKindConfig;
  /** Present = edit this row; absent = create. */
  row?: MasterRow | undefined;
  open: boolean;
  onClose(): void;
}

/** Create or edit one master row. Ctrl+Enter saves; server field errors land on the fields. */
export function MasterFormDialog({ company, config, row, open, onClose }: MasterFormDialogProps) {
  const titleId = useId();
  const save = useSaveMaster(company, config.kind);
  const [formError, setFormError] = useState<string | null>(null);
  // A code can be set once; after that it is shown read-only (the server refuses a change).
  const codeLocked = Boolean(row?.code);
  const schema = useMemo(() => masterSchema(config), [config]);
  const form = useForm<MasterFormValues>({
    resolver: zodResolver(schema),
    defaultValues: EMPTY_FORM_VALUES,
  });
  const { reset } = form;

  useEffect(() => {
    if (open) {
      const values: MasterFormValues = {
        ...EMPTY_FORM_VALUES,
        text: row ? masterText(row, config) : "",
        code: row?.code ?? "",
      };
      for (const f of config.fields) values[f.key] = row?.[f.key] == null ? "" : String(row[f.key]);
      reset(values);
      setFormError(null);
    }
  }, [open, row, config, reset]);

  const submit = form.handleSubmit(
    async (values) => {
      setFormError(null);
      const input: MasterInput = { [config.labelKey]: values.text.trim() };
      if (config.hasCode && !codeLocked) input.code = values.code.trim().toUpperCase();
      const extras: Record<string, string | number> = {};
      for (const f of config.fields) {
        const text = values[f.key].trim();
        extras[f.key] = f.type === "int" ? (text === "" ? 0 : Number(text)) : text;
      }
      Object.assign(input, extras);
      try {
        await save.mutateAsync({
          ...(row ? { id: row.id, expectedUpdatedAt: row.updatedAt } : {}),
          values: input,
        });
        toast.success(row ? `Saved ${config.singular}` : `Added ${config.singular}`);
        onClose();
      } catch (e) {
        const error = normalizeError(e);
        const entries = Object.entries(error.fieldErrors).filter(([, m]) => m.length > 0);
        if (error.code === "STALE_WRITE") {
          setFormError(
            "Someone else changed this record while you were editing. Close this window, reopen it and try again.",
          );
        } else if (entries.length > 0) {
          entries.forEach(([field, messages], index) => {
            const name: keyof MasterFormValues | null =
              field === config.labelKey
                ? "text"
                : field === "code"
                  ? "code"
                  : (config.fields.find((f) => f.key === field)?.key ?? null);
            if (name) {
              form.setError(
                name,
                { type: "server", message: messages.join(" ") },
                { shouldFocus: index === 0 },
              );
            } else setFormError(messages.join(" "));
          });
        } else {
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
      slotProps={{ transition: { onEntered: () => form.setFocus("text") } }}
    >
      <DialogTitle id={titleId}>
        {row ? `Edit ${config.singular}` : `New ${config.singular}`}
      </DialogTitle>
      <FormProvider {...form}>
        <form onSubmit={(e) => void submit(e)} noValidate>
          <DialogContent className="flex flex-col gap-3">
            {formError ? (
              <Alert severity="error" role="alert">
                {formError}
              </Alert>
            ) : null}
            <TextField<MasterFormValues>
              name="text"
              label={config.labelHeader}
              required
              autoComplete="off"
              maxLength={labelMaxLength(config)}
            />
            {config.hasCode ? (
              <TextField<MasterFormValues>
                name="code"
                label="Code"
                required={config.codeRequired}
                autoComplete="off"
                maxLength={16}
                disabled={codeLocked}
                hint={
                  codeLocked
                    ? "The code cannot be changed once it is set."
                    : config.kind === "departments"
                      ? "Shown in application numbers, for example VDTC-AUD-2026-0042."
                      : "Optional short code."
                }
              />
            ) : null}
            {config.fields.map((f) =>
              f.type === "choice" ? (
                <SelectField<MasterFormValues>
                  key={f.key}
                  name={f.key}
                  label={f.label}
                  required={f.required}
                  options={f.options ?? []}
                  placeholder="Choose…"
                />
              ) : (
                <TextField<MasterFormValues>
                  key={f.key}
                  name={f.key}
                  label={f.label}
                  required={f.required}
                  autoComplete="off"
                  {...(f.type === "int"
                    ? { inputMode: "numeric" as const, maxLength: 4 }
                    : { maxLength: f.max })}
                  {...(f.type === "multiline" ? { multiline: true, rows: 3 } : {})}
                  {...(f.hint ? { hint: f.hint } : {})}
                />
              ),
            )}
          </DialogContent>
          <DialogActions>
            <Button variant="text" onClick={onClose}>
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
