// Validation options per question type, exactly as the plan's "Tab 2" table (and "Tab 5" for uploads).
import { Checkbox, FormControlLabel } from "@mui/material";
import type { FileKind, Question, Validation } from "../schema";
import { patternError } from "./check";
import { PATTERN_MAX } from "../engine/pattern";
import { DateInput, Fieldset, NumberInput, SelectInput, TextInput } from "./inputs";
import { DEFAULT_FILE_MAX_MB, DEFAULT_MAX_FILES, FILE_KINDS, FILE_KIND_LABEL, LIMITS, MAX_FILE_MB } from "./rules";

interface Props {
  question: Question;
  disabled: boolean;
  onChange: (validation: Validation) => void;
}

export function ValidationEditor({ question, disabled, onChange }: Props) {
  const v: Validation = question.validation ?? {};
  /** Set one key; `undefined` removes it. */
  const set = <K extends keyof Validation>(key: K, value: Validation[K] | undefined) => {
    const next: Validation = { ...v };
    if (value === undefined || value === "") delete next[key];
    else next[key] = value;
    onChange(next);
  };

  switch (question.type) {
    case "short_text":
      return (
        <Section title="Answer rules">
          <SelectInput
            label="Format"
            value={v.format ?? "none"}
            disabled={disabled}
            onChange={(f) => set("format", f === "none" ? undefined : f)}
            options={[
              { value: "none", label: "Any text" },
              { value: "email", label: "Email address" },
              { value: "url", label: "Web address (URL)" },
              { value: "number", label: "Number" },
            ]}
          />
          <NumberInput label="Minimum length" value={v.minLength} min={0} disabled={disabled} onChange={(n) => set("minLength", n)} />
          <NumberInput label="Maximum length" value={v.maxLength} min={1} max={LIMITS.textMaxLength} disabled={disabled} onChange={(n) => set("maxLength", n === undefined ? undefined : Math.min(LIMITS.textMaxLength, Math.max(1, n)))} />
          <TextInput
            label="Pattern (regular expression)"
            value={v.pattern ?? ""}
            disabled={disabled}
            onChange={(t) => set("pattern", t)}
            error={v.pattern ? (patternError(v.pattern) ?? undefined) : undefined}
            maxLength={PATTERN_MAX}
            hint="Optional. The answer must match, for example ^[A-Z]{5}[0-9]{4}[A-Z]$"
          />
          <TextInput
            label="Message when the pattern does not match"
            maxLength={LIMITS.label}
            value={v.patternMessage ?? ""}
            disabled={disabled || !v.pattern}
            onChange={(t) => set("patternMessage", t)}
          />
        </Section>
      );
    case "paragraph":
      return (
        <Section title="Answer rules">
          <NumberInput
            label="Maximum length"
            value={v.maxLength}
            min={1}
            disabled={disabled}
            max={LIMITS.textMaxLength}
            onChange={(n) => set("maxLength", n === undefined ? undefined : Math.min(LIMITS.textMaxLength, Math.max(1, n)))}
            hint="Default 2,000 characters, at most 10,000"
          />
        </Section>
      );
    case "checkboxes":
      return (
        <Section title="Answer rules">
          <NumberInput label="Minimum selections" value={v.minSelected} min={0} disabled={disabled} onChange={(n) => set("minSelected", n)} />
          <NumberInput label="Maximum selections" value={v.maxSelected} min={1} disabled={disabled} onChange={(n) => set("maxSelected", n)} />
        </Section>
      );
    case "number":
      return (
        <Section title="Answer rules">
          <NumberInput label="Minimum value" value={v.min} disabled={disabled} onChange={(n) => set("min", n)} step={0.01} />
          <NumberInput label="Maximum value" value={v.max} disabled={disabled} onChange={(n) => set("max", n)} step={0.01} />
          <NumberInput label="Decimal places" value={v.decimals} min={0} max={6} disabled={disabled} onChange={(n) => set("decimals", n)} hint="0 means whole numbers only" />
        </Section>
      );
    case "date":
      return (
        <Section title="Answer rules">
          <DateInput label="Earliest date" value={v.minDate} disabled={disabled} onChange={(d) => set("minDate", d)} />
          <DateInput label="Latest date" value={v.maxDate} disabled={disabled} onChange={(d) => set("maxDate", d)} />
        </Section>
      );
    case "linear_scale":
      return (
        <Section title="Scale">
          <SelectInput
            label="Scale goes from 1 to"
            value={String(v.scaleMax ?? 5) as "5" | "10"}
            disabled={disabled}
            onChange={(s) => set("scaleMax", s === "10" ? 10 : 5)}
            options={[
              { value: "5", label: "5" },
              { value: "10", label: "10" },
            ]}
          />
          <TextInput label="Label for 1" maxLength={LIMITS.label} value={v.minLabel ?? ""} disabled={disabled} onChange={(t) => set("minLabel", t)} />
          <TextInput label="Label for the top value" maxLength={LIMITS.label} value={v.maxLabel ?? ""} disabled={disabled} onChange={(t) => set("maxLabel", t)} />
        </Section>
      );
    case "file": {
      const accept = v.accept ?? [];
      const toggle = (kind: FileKind, on: boolean) => {
        const next = FILE_KINDS.filter((k) => (k === kind ? on : accept.includes(k)));
        onChange({ ...v, accept: next });
      };
      return (
        <Section title="Upload rules">
          <Fieldset legend="Allowed formats">
            <div className="flex flex-wrap gap-x-3">
              {FILE_KINDS.map((k) => (
                <FormControlLabel
                  key={k}
                  label={FILE_KIND_LABEL[k]}
                  disabled={disabled}
                  control={<Checkbox size="small" checked={accept.includes(k)} onChange={(e) => toggle(k, e.target.checked)} />}
                />
              ))}
            </div>
          </Fieldset>
          <NumberInput
            label="Maximum size (MB)"
            value={v.maxSizeMb}
            min={1}
            max={MAX_FILE_MB}
            disabled={disabled}
            onChange={(n) => set("maxSizeMb", n === undefined ? undefined : Math.min(MAX_FILE_MB, Math.max(1, n)))}
            hint={`1 to ${MAX_FILE_MB} MB, default ${DEFAULT_FILE_MAX_MB}`}
          />
          <NumberInput
            label="Maximum files"
            value={v.maxFiles}
            min={1}
            max={10}
            disabled={disabled}
            onChange={(n) => set("maxFiles", n === undefined ? undefined : Math.min(10, Math.max(1, n)))}
            hint={`Default ${DEFAULT_MAX_FILES}`}
          />
        </Section>
      );
    }
    case "link":
      return (
        <Section title="Answer rules">
          <TextInput label="Domain hint" maxLength={LIMITS.label} value={v.domainHint ?? ""} disabled={disabled} onChange={(t) => set("domainHint", t)} hint="Shown to the candidate, for example linkedin.com" />
        </Section>
      );
    case "education":
    case "experience":
      return (
        <Section title="Answer rules">
          <NumberInput label="At least this many rows" value={v.minRows} min={0} max={10} disabled={disabled} onChange={(n) => set("minRows", n)} />
        </Section>
      );
    default:
      return null;
  }
}

function Section({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <Fieldset legend={title}>
      <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">{children}</div>
    </Fieldset>
  );
}
