import { zodResolver } from "@hookform/resolvers/zod";
import {
  Alert,
  Button,
  Checkbox,
  DialogActions,
  DialogContent,
  FormControlLabel,
} from "@mui/material";
import { useMemo, useState } from "react";
import { Controller, FormProvider, useForm, useWatch } from "react-hook-form";
import { toast } from "sonner";
import { applyFieldErrors, normalizeError } from "@/api/errors";
import { useRecordScore, type ScoreTab } from "@/api/hooks/assessments";
import { SelectField, TextField, focusFirstInvalid } from "@/shared/components/fields";
import { onCtrlEnter } from "@/shared/layout/shortcuts";
import { EMPTY, formatScore } from "@/shared/utils/format";
import { marksToNumber, scoreSchema, type ScoreFormValues } from "../schemas";

export interface ScoreFormProps {
  company: string;
  applicationId: string;
  candidateName?: string;
  tab: ScoreTab;
  /** "dialog" lays the form out for MUI's DialogContent / DialogActions; "inline" for a page card. */
  layout: "dialog" | "inline";
  /**
   * "Did not take the test" is for a candidate who was present but whose test is waived: the form
   * then needs a reason (for example "test waived"). The server does not require it.
   */
  requireWaiverReason?: boolean;
  onDone(): void;
  onClose?(): void;
}

/**
 * The written-test score form: marks and test set, or "Did not take the test" with a remark. The
 * first entry is plain; a correction of an existing result needs a reason and keeps the old value.
 * Shared by the applicant tab's dialog, the day sheet and the interview packet.
 */
export function ScoreForm({
  company,
  applicationId,
  candidateName,
  tab,
  layout,
  requireWaiverReason = false,
  onDone,
  onClose,
}: ScoreFormProps) {
  const current = tab.result;
  const correcting = current !== null;
  const record = useRecordScore(company, applicationId);
  const [formError, setFormError] = useState<string | null>(null);
  const schema = useMemo(
    () => scoreSchema(tab.maxMarks, tab.setLabels, correcting, requireWaiverReason),
    [tab.maxMarks, tab.setLabels, correcting, requireWaiverReason],
  );
  const form = useForm<ScoreFormValues>({
    resolver: zodResolver(schema),
    defaultValues: {
      attended: current ? current.attended : true,
      marks: current?.marks != null ? formatScore(current.marks) : "",
      setLabel: current?.setLabel ?? "",
      remark: current?.remark ?? "",
      correctionReason: "",
    },
  });
  const attended = useWatch({ control: form.control, name: "attended" });
  const submit = form.handleSubmit(
    async (v) => {
      setFormError(null);
      try {
        await record.mutateAsync({
          attended: v.attended,
          marks: v.attended ? marksToNumber(v.marks) : null,
          setLabel: v.attended ? v.setLabel : "",
          remark: v.remark.trim(),
          ...(current
            ? { correctionReason: v.correctionReason.trim(), expectedRevision: current.revision }
            : {}),
        });
        toast.success(correcting ? "Score corrected" : "Score saved");
        onDone();
      } catch (e) {
        const error = normalizeError(e);
        if (!applyFieldErrors(error, form.setError)) {
          setFormError(
            error.code === "STALE_WRITE"
              ? "Someone else changed this score. Reload and try again."
              : error.detail || error.title,
          );
        }
      }
    },
    (errors) => focusFirstInvalid(errors, form.setFocus),
  );

  const Body = layout === "dialog" ? DialogContent : "div";
  const Footer = layout === "dialog" ? DialogActions : "div";
  const remarkLabel =
    requireWaiverReason && !attended ? "Reason (for example: test waived)" : "Remark";
  return (
    <FormProvider {...form}>
      {/* Ctrl+Enter saves from any field (the shortcut every form here has). */}
      {/* eslint-disable-next-line jsx-a11y/no-noninteractive-element-interactions */}
      <form
        onSubmit={(e) => {
          e.preventDefault();
          void submit();
        }}
        onKeyDown={onCtrlEnter(() => void submit())}
        noValidate
      >
        <Body className="flex flex-col gap-3">
          {candidateName && layout === "dialog" ? (
            <p className="m-0 text-sm text-ink-2">{candidateName}</p>
          ) : null}
          {formError ? <Alert severity="error">{formError}</Alert> : null}
          <Controller
            control={form.control}
            name="attended"
            render={({ field }) => (
              <FormControlLabel
                control={
                  <Checkbox
                    checked={!field.value}
                    onChange={(e) => field.onChange(!e.target.checked)}
                  />
                }
                label="Did not take the test"
              />
            )}
          />
          {attended ? (
            <>
              <TextField<ScoreFormValues>
                name="marks"
                label={`Marks (out of ${tab.maxMarks !== null ? formatScore(tab.maxMarks) : EMPTY})`}
                required
                inputMode="decimal"
                maxLength={7}
                hint={
                  tab.passMarks !== null ? `Pass mark ${formatScore(tab.passMarks)}` : undefined
                }
              />
              {tab.setLabels.length > 0 ? (
                <SelectField<ScoreFormValues>
                  name="setLabel"
                  label="Test set used"
                  required
                  options={tab.setLabels.map((l) => ({ value: l, label: l }))}
                />
              ) : null}
            </>
          ) : null}
          <TextField<ScoreFormValues>
            name="remark"
            label={remarkLabel}
            required={requireWaiverReason && !attended}
            multiline
            rows={2}
          />
          {correcting ? (
            <TextField<ScoreFormValues>
              name="correctionReason"
              label="Reason for the correction"
              required
              multiline
              rows={2}
              hint="The earlier score stays in the history."
            />
          ) : null}
        </Body>
        <Footer className={layout === "inline" ? "flex justify-end gap-2" : undefined}>
          {onClose ? (
            <Button variant="text" onClick={onClose}>
              Close
            </Button>
          ) : null}
          <Button type="submit" variant="contained" disabled={record.isPending}>
            {correcting ? "Save correction" : "Save score"}
          </Button>
        </Footer>
      </form>
    </FormProvider>
  );
}
