// The value half of a condition or knockout rule: the input matches the referenced question's type.
import { Checkbox, FormControlLabel } from "@mui/material";
import type { Condition, ConditionOp, Question } from "../schema";
import { DateInput, Fieldset, NumberInput, SelectInput, TextInput } from "./inputs";
import { LIMITS, valueKind } from "./rules";

type Value = Condition["value"];

interface Props {
  /** The question whose answer is tested. */
  target: Pick<Question, "type" | "options" | "allowOther">;
  op: ConditionOp;
  value: Value;
  onChange: (v: Value) => void;
  /** Accessible-name prefix, e.g. "Condition 2". */
  name: string;
  disabled?: boolean;
}

export function choicesOf(target: Props["target"]): { id: string; label: string }[] {
  const list = (target.options ?? []).map((o) => ({ id: o.id, label: o.label.trim() || "(blank option)" }));
  if (target.type === "multiple_choice" && target.allowOther) list.push({ id: "other", label: "Other" });
  return list;
}

export function ValueEditor({ target, op, value, onChange, name, disabled }: Props) {
  const kind = valueKind(target.type, op);
  switch (kind) {
    case "none":
      return null;
    case "text":
      return (
        <TextInput label={`${name} value`} value={typeof value === "string" ? value : ""} disabled={disabled} maxLength={LIMITS.textValue} onChange={onChange} />
      );
    case "number":
      return (
        <NumberInput label={`${name} value`} value={typeof value === "number" ? value : undefined} disabled={disabled} step={0.01} onChange={(n) => onChange(n)} />
      );
    case "date":
      return (
        <DateInput label={`${name} value`} value={typeof value === "string" ? value : undefined} disabled={disabled} onChange={(d) => onChange(d)} />
      );
    case "boolean":
      return (
        <SelectInput
          label={`${name} value`}
          value={value === true ? "yes" : value === false ? "no" : ""}
          placeholder="Choose…"
          disabled={disabled}
          onChange={(v) => onChange(v === "yes")}
          options={[
            { value: "yes", label: "Yes" },
            { value: "no", label: "No" },
          ]}
        />
      );
    case "option": {
      const choices = choicesOf(target);
      return (
        <SelectInput
          label={`${name} value`}
          value={typeof value === "string" && choices.some((c) => c.id === value) ? value : ""}
          placeholder="Choose an option…"
          disabled={disabled}
          onChange={(v) => onChange(v)}
          options={choices.map((c) => ({ value: c.id, label: c.label }))}
        />
      );
    }
    case "options": {
      const choices = choicesOf(target);
      const selected = Array.isArray(value) ? value : [];
      const full = selected.length >= LIMITS.inValues;
      return (
        <Fieldset legend={`${name} value`}>
          <div className="flex flex-wrap gap-x-3">
            {choices.map((c) => (
              <FormControlLabel
                key={c.id}
                label={c.label}
                disabled={disabled || (full && !selected.includes(c.id))}
                control={
                  <Checkbox
                    size="small"
                    checked={selected.includes(c.id)}
                    onChange={(e) =>
                      onChange(choices.map((x) => x.id).filter((id) => (id === c.id ? e.target.checked : selected.includes(id))))
                    }
                  />
                }
              />
            ))}
          </div>
        </Fieldset>
      );
    }
  }
}
