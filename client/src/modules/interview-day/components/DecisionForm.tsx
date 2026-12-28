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
import { useId, useMemo, useState } from "react";
import { Controller, FormProvider, useForm, useWatch } from "react-hook-form";
import { toast } from "sonner";
import { applyFieldErrors, normalizeError } from "@/api/errors";
import { useForwardSalary, useRecordDecision, type PacketPayload } from "@/api/hooks/interviews";
import { useMe } from "@/shared/auth";
import { MoneyField, SelectField, TextField, focusFirstInvalid } from "@/shared/components/fields";
import { onCtrlEnter } from "@/shared/layout/shortcuts";
import { formatScore } from "@/shared/utils/format";
import {
  DECISION_OPTIONS,
  SALARY_BASIS_OPTIONS,
  decisionSchema,
  isUnchanged,
  type DecisionFormValues,
  type ExistingDecision,
} from "../schemas";

/**
 * The decision form on the packet. Save stays disabled until a decision and a valid score are
 * filled (and, for a change, a reason). Panel-present boxes default to the recorder, who cannot be
 * unticked (H12). Ctrl+Enter saves (D13). Nothing here moves a stage. While the decision is
 * Qualified, the optional negotiated salary can be sent with it (shown only to a panel member who
 * took part): the decision is saved first, then the salary.
 */
export function DecisionForm({ company, packet }: { company: string; packet: PacketPayload }) {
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
    />
  );
}

function DecisionFormInner({
  company,
  packet,
  interviewId,
  existing,
}: {
  company: string;
  packet: PacketPayload;
  interviewId: string;
  existing: PacketPayload["decisions"][number] | null;
}) {
  const me = useMe();
  const recorderId = me.user.id;
  const record = useRecordDecision(company);
  const forward = useForwardSalary(company);
  const canSalary = packet.canForwardSalary;
  // H07: only a candidate who was present can be Qualified or Not qualified; a no-show or an
  // unmarked attendance leaves On hold (the server enforces the same).
  const attendance = packet.interview?.attendance ?? null;
  const present = attendance === "present";
  const salaryExists = packet.salaryForwarded !== null;
  const [formError, setFormError] = useState<string | null>(null);
  const headingId = useId();
  const current = useMemo<ExistingDecision | null>(
    () =>
      existing
        ? {
            decision: existing.decision,
            score: String(existing.score),
            note: existing.note,
            panelPresentIds: existing.panelPresent.map((p) => p.id),
          }
        : null,
    [existing],
  );
  const schema = useMemo(
    () => decisionSchema(packet.scoreMax, recorderId, current, salaryExists),
    [packet.scoreMax, recorderId, current, salaryExists],
  );
  const form = useForm<DecisionFormValues>({
    resolver: zodResolver(schema),
    defaultValues: {
      decision: existing?.decision ?? "",
      score: existing ? String(existing.score) : "",
      panelPresentIds: existing ? existing.panelPresent.map((p) => p.id) : [recorderId],
      note: existing?.note ?? "",
      changeReason: "",
      salaryAmount: null,
      salaryBasis: "",
      salaryNote: "",
      salaryCorrectionReason: "",
    },
  });
  const values = useWatch({ control: form.control });
  const ready = schema.safeParse({
    decision: values.decision ?? "",
    score: values.score ?? "",
    panelPresentIds: values.panelPresentIds ?? [],
    note: values.note ?? "",
    changeReason: values.changeReason ?? "",
    salaryAmount: canSalary ? (values.salaryAmount ?? null) : null,
    salaryBasis: values.salaryBasis ?? "",
    salaryNote: values.salaryNote ?? "",
    salaryCorrectionReason: values.salaryCorrectionReason ?? "",
  }).success;
  const showSalary = canSalary && values.decision === "qualified";

  const submit = form.handleSubmit(
    async (v) => {
      setFormError(null);
      if (v.decision === "") return;
      const sendSalary = canSalary && v.decision === "qualified" && v.salaryAmount !== null;
      const repeat = current !== null && isUnchanged(v, current);
      try {
        if (!repeat) {
          await record.mutateAsync({
            id: interviewId,
            decision: v.decision,
            score: Number(v.score.trim()),
            panelPresentIds: v.panelPresentIds,
            ...(v.note.trim() ? { note: v.note.trim() } : {}),
            ...(existing ? { changeReason: v.changeReason.trim() } : {}),
          });
          toast.success(existing ? "Decision changed" : "Decision saved");
        }
      } catch (e) {
        if (!applyFieldErrors(e, form.setError)) {
          const err = normalizeError(e);
          setFormError(err.detail || err.title);
        }
        return;
      }
      if (sendSalary && v.salaryAmount !== null && v.salaryBasis !== "") {
        try {
          await forward.mutateAsync({
            id: interviewId,
            amount: v.salaryAmount,
            basis: v.salaryBasis,
            ...(v.salaryNote.trim() ? { note: v.salaryNote.trim() } : {}),
            ...(salaryExists ? { correctionReason: v.salaryCorrectionReason.trim() } : {}),
          });
          toast.success("Salary forwarded to HR");
        } catch (e) {
          const err = normalizeError(e);
          toast.error(`The salary was not forwarded: ${err.detail || err.title}`);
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
        {!present ? (
          <Alert severity="info" data-testid="attendance-gate">
            {attendance === "absent"
              ? "The candidate was marked absent, so only On hold can be recorded here."
              : packet.canAttend
                ? "Mark the candidate Present at the top of this page before choosing Qualified or Not qualified."
                : "The hiring manager or recruiter marks the candidate Present or Absent first; until then only On hold can be recorded."}
          </Alert>
        ) : null}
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
                    disabled={!present && o.value !== "on_hold"}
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
        {showSalary ? (
          <fieldset className="m-0 flex flex-col gap-3 rounded border border-line p-3">
            <legend className="px-1 text-sm font-semibold">Negotiated salary (optional)</legend>
            <p className="m-0 text-xs text-ink-3">
              Goes to HR only. It is never shown on this page, in messages or to the candidate.
            </p>
            {salaryExists ? (
              <p className="m-0 text-xs text-ink-2" data-testid="salary-already">
                A salary was forwarded already. A new figure replaces it and needs a reason.
              </p>
            ) : null}
            <MoneyField<DecisionFormValues> name="salaryAmount" label="Amount (₹)" />
            <SelectField<DecisionFormValues>
              name="salaryBasis"
              label="Counted as"
              hint="What the amount stands for: monthly pay, yearly pay or yearly cost to company."
              options={[...SALARY_BASIS_OPTIONS]}
              placeholder="Choose"
              required={values.salaryAmount != null}
            />
            <TextField<DecisionFormValues>
              name="salaryNote"
              label="Note for HR"
              multiline
              rows={2}
            />
            {salaryExists ? (
              <TextField<DecisionFormValues>
                name="salaryCorrectionReason"
                label="Reason for the correction"
                required={values.salaryAmount != null}
                multiline
                rows={2}
              />
            ) : null}
          </fieldset>
        ) : null}
        <div className="flex items-center gap-3">
          <Button
            type="submit"
            variant="contained"
            disabled={!ready || record.isPending || forward.isPending}
          >
            {record.isPending || forward.isPending
              ? "Saving…"
              : existing
                ? "Save change"
                : "Save decision"}
          </Button>
          <span className="text-xs text-ink-3">Ctrl+Enter saves</span>
        </div>
      </form>
    </FormProvider>
  );
}
