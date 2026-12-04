/* eslint-disable jsx-a11y/no-noninteractive-element-interactions -- Ctrl+Enter saves the form (D13) */
import { zodResolver } from "@hookform/resolvers/zod";
import {
  Alert,
  Button,
  Checkbox,
  FormControl,
  FormControlLabel,
  FormHelperText,
  FormLabel,
  Radio,
  RadioGroup,
} from "@mui/material";
import { useId, useMemo, useState, type ReactNode } from "react";
import { Controller, FormProvider, useForm, useWatch } from "react-hook-form";
import { toast } from "sonner";
import { applyFieldErrors, normalizeError } from "@/api/errors";
import { useRecordDecision, type PacketPayload } from "@/api/hooks/interviews";
import { useMe } from "@/shared/auth";
import { TextField, focusFirstInvalid } from "@/shared/components/fields";
import { onCtrlEnter } from "@/shared/layout/shortcuts";
import { formatScore } from "@/shared/utils/format";
import { DECISION_OPTIONS, decisionSchema, type DecisionFormValues } from "../schemas";

/**
 * The decision form on the packet. Save stays disabled until a decision and a valid score are
 * filled (and, for a change, a reason). Panel-present boxes default to the recorder, who cannot be
 * unticked (H12). Ctrl+Enter saves (D13). Nothing here moves a stage.
 */
export function DecisionForm({
  company,
  packet,
  salarySlot,
}: {
  company: string;
  packet: PacketPayload;
  /** The optional salary fields (shown while the decision is Qualified). */
  salarySlot?: (decision: DecisionFormValues["decision"]) => ReactNode;
}) {
  const interview = packet.interview;
  const existing = packet.decisions.find((d) => d.interviewId === interview?.id && d.isLatest);
  if (!packet.canDecide || !interview) {
    return packet.decideBlockedReason ? (
      <Alert severity="info">{packet.decideBlockedReason}</Alert>
    ) : null;
  }
  return (
    <DecisionFormInner
      key={existing?.id ?? "new"}
      company={company}
      packet={packet}
      interviewId={interview.id}
      existing={existing ?? null}
      {...(salarySlot ? { salarySlot } : {})}
    />
  );
}

function DecisionFormInner({
  company,
  packet,
  interviewId,
  existing,
  salarySlot,
}: {
  company: string;
  packet: PacketPayload;
  interviewId: string;
  existing: PacketPayload["decisions"][number] | null;
  salarySlot?: (decision: DecisionFormValues["decision"]) => ReactNode;
}) {
  const me = useMe();
  const recorderId = me.user.id;
  const record = useRecordDecision(company);
  const [formError, setFormError] = useState<string | null>(null);
  const headingId = useId();
  const schema = useMemo(
    () => decisionSchema(packet.scoreMax, recorderId, existing !== null),
    [packet.scoreMax, recorderId, existing],
  );
  const form = useForm<DecisionFormValues>({
    resolver: zodResolver(schema),
    defaultValues: {
      decision: existing?.decision ?? "",
      score: existing ? String(existing.score) : "",
      panelPresentIds: existing ? existing.panelPresent.map((p) => p.id) : [recorderId],
      note: existing?.note ?? "",
      changeReason: "",
    },
  });
  const values = useWatch({ control: form.control });
  const ready = schema.safeParse({
    decision: values.decision ?? "",
    score: values.score ?? "",
    panelPresentIds: values.panelPresentIds ?? [],
    note: values.note ?? "",
    changeReason: values.changeReason ?? "",
  }).success;

  const submit = form.handleSubmit(
    async (v) => {
      setFormError(null);
      if (v.decision === "") return;
      try {
        await record.mutateAsync({
          id: interviewId,
          decision: v.decision,
          score: Number(v.score.trim()),
          panelPresentIds: v.panelPresentIds,
          ...(v.note.trim() ? { note: v.note.trim() } : {}),
          ...(existing ? { changeReason: v.changeReason.trim() } : {}),
        });
        toast.success(existing ? "Decision changed" : "Decision saved");
      } catch (e) {
        if (!applyFieldErrors(e, form.setError)) {
          const err = normalizeError(e);
          setFormError(err.detail || err.title);
        }
      }
    },
    (errors) => focusFirstInvalid(errors, form.setFocus),
  );

  return (
    <FormProvider {...form}>
      <form
        aria-labelledby={headingId}
        noValidate
        onSubmit={(e) => {
          e.preventDefault();
          void submit();
        }}
        onKeyDown={onCtrlEnter(() => {
          if (ready) void submit();
        })}
        className="flex flex-col gap-3"
      >
        <h2 id={headingId} className="m-0 text-sm font-semibold">
          {existing ? "Change the decision" : "Record the panel's decision"}
        </h2>
        {formError ? <Alert severity="error">{formError}</Alert> : null}
        <Controller
          control={form.control}
          name="decision"
          render={({ field, fieldState }) => (
            <FormControl error={Boolean(fieldState.error)} required>
              <FormLabel id={`${headingId}-decision`}>Decision</FormLabel>
              <RadioGroup
                row
                aria-labelledby={`${headingId}-decision`}
                value={field.value}
                onChange={field.onChange}
              >
                {DECISION_OPTIONS.map((o) => (
                  <FormControlLabel
                    key={o.value}
                    value={o.value}
                    control={
                      <Radio
                        slotProps={o.value === "qualified" ? { input: { ref: field.ref } } : {}}
                      />
                    }
                    label={o.label}
                  />
                ))}
              </RadioGroup>
              {fieldState.error ? (
                <FormHelperText>{fieldState.error.message}</FormHelperText>
              ) : null}
            </FormControl>
          )}
        />
        <TextField<DecisionFormValues>
          name="score"
          label={`Score (out of ${formatScore(packet.scoreMax)})`}
          required
          inputMode="decimal"
          maxLength={5}
          hint="One decimal, for example 7.5"
        />
        <Controller
          control={form.control}
          name="panelPresentIds"
          render={({ field, fieldState }) => (
            <FormControl error={Boolean(fieldState.error)} component="fieldset" required>
              <FormLabel component="legend">Panel present</FormLabel>
              <div className="flex flex-wrap gap-x-4">
                {packet.panel.map((p) => {
                  const mine = p.id === recorderId;
                  return (
                    <FormControlLabel
                      key={p.id}
                      label={mine ? `${p.name} (you)` : p.name}
                      control={
                        <Checkbox
                          checked={field.value.includes(p.id)}
                          disabled={mine}
                          onChange={(e) =>
                            field.onChange(
                              e.target.checked
                                ? [...field.value, p.id]
                                : field.value.filter((id) => id !== p.id),
                            )
                          }
                        />
                      }
                    />
                  );
                })}
              </div>
              {fieldState.error ? (
                <FormHelperText>{fieldState.error.message}</FormHelperText>
              ) : null}
            </FormControl>
          )}
        />
        <TextField<DecisionFormValues>
          name="note"
          label="Note (team only)"
          multiline
          rows={3}
          hint="Visible to the team, never to the candidate"
        />
        {existing ? (
          <TextField<DecisionFormValues>
            name="changeReason"
            label="Reason for the change"
            required
            multiline
            rows={2}
          />
        ) : null}
        {salarySlot ? salarySlot(values.decision ?? "") : null}
        <div className="flex items-center gap-3">
          <Button type="submit" variant="contained" disabled={!ready || record.isPending}>
            {record.isPending ? "Saving…" : existing ? "Save change" : "Save decision"}
          </Button>
          <span className="text-xs text-ink-3">Ctrl+Enter saves</span>
        </div>
      </form>
    </FormProvider>
  );
}
