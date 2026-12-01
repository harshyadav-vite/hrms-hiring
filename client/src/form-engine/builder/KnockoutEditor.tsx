// "Flag the application if the answer ..." (F11): a flag only. The wording never suggests the
// application is rejected or moved; recruiters filter on the flag.
import { FormControlLabel, Switch } from "@mui/material";
import type { ConditionOp, KnockoutRule, Question } from "../schema";
import { Fieldset, SelectInput, TextInput } from "./inputs";
import { canKnockout, LIMITS, OP_LABEL, opsFor } from "./rules";
import { useBuilderStoreApi } from "./store";
import { ValueEditor } from "./ValueEditor";

export function KnockoutEditor({ question, disabled }: { question: Question; disabled: boolean }) {
  const store = useBuilderStoreApi();
  if (!canKnockout(question.type)) return null;
  const rule = question.knockout ?? null;
  // `is_empty` never flags (an unanswered question is not flagged: AS-105), so it is not offered.
  const ops: ConditionOp[] = opsFor(question.type).filter((op) => op !== "is_empty");
  const save = (next: KnockoutRule | null) => store.getState().updateQuestion(question.id, { knockout: next });

  return (
    <Fieldset legend="Knockout flag">
      <FormControlLabel
        label="Flag the application if the answer…"
        disabled={disabled}
        control={
          <Switch
            size="small"
            checked={rule !== null}
            onChange={(e) => save(e.target.checked ? { op: ops[0] ?? "is_answered", label: "" } : null)}
          />
        }
      />
      {rule ? (
        <div className="mt-1 grid grid-cols-1 gap-2 md:grid-cols-[11rem_1fr_1fr]">
          <SelectInput
            label="Flag when the answer"
            value={ops.includes(rule.op) ? rule.op : ""}
            placeholder="Pick again"
            disabled={disabled}
            onChange={(op) => {
              const { value: _old, ...rest } = rule;
              void _old;
              save({ ...rest, op });
            }}
            options={ops.map((op) => ({ value: op, label: OP_LABEL[op] }))}
          />
          <ValueEditor
            target={question}
            op={rule.op}
            value={rule.value}
            name="Knockout"
            disabled={disabled}
            onChange={(value) => {
              const { value: _old, ...rest } = rule;
              void _old;
              save({ ...rest, ...(value === undefined ? {} : { value }) });
            }}
          />
          <TextInput
            label="Flag label"
            required
            maxLength={LIMITS.label}
            value={rule.label}
            disabled={disabled}
            hint="Recruiters see and filter by this. It only marks the application; nothing happens automatically."
            onChange={(label) => save({ ...rule, label })}
          />
        </div>
      ) : null}
    </Fieldset>
  );
}
