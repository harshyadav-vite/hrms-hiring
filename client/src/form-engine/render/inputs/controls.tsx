import {
  Button,
  Checkbox,
  FormControlLabel,
  InputAdornment,
  NativeSelect,
  OutlinedInput,
  Radio,
  RadioGroup,
} from "@mui/material";
import { useEffect, useRef, useState, type ReactNode } from "react";
import {
  formatDateText,
  groupIndian,
  parseDateText,
  parseMoneyText,
} from "@/shared/components/fields/parsers";
import type { FileRef, Question } from "../../schema";
import { RequiredMark, type ControlA11y } from "../Frame";

export interface ControlProps {
  q: Question;
  a11y: ControlA11y;
  value: unknown;
  /** Next value; `undefined` removes the answer. */
  onChange: (next: unknown) => void;
  onBlur: () => void;
  disabled: boolean;
  readOnly: boolean;
  /**
   * Change the answer from its latest stored value (needed by async work such as uploads, which finish
   * after the render that started them). Returning `undefined` removes the answer.
   */
  update: (fn: (prev: unknown) => unknown) => void;
  mode: "apply" | "preview" | "checklist" | "readonly";
  uploader?: ((file: File, q: Question) => Promise<FileRef>) | undefined;
  fileViewer?: ((ref: FileRef) => void) | undefined;
}

/** 44 px touch targets (WCAG 2.5.5 / M04) for every tappable control. */
const touch = { minHeight: 44 } as const;
const hit = { p: "10px" } as const;

function a11yInput(a: ControlA11y, extra: Record<string, unknown> = {}) {
  return {
    "aria-describedby": a["aria-describedby"],
    "aria-invalid": a["aria-invalid"],
    "aria-required": a["aria-required"],
    ...extra,
  };
}

// ---- one-line and multi-line text, number, link, phone, email ----

export function TextControl({
  q,
  a11y,
  value,
  onChange,
  onBlur,
  disabled,
  readOnly,
}: ControlProps) {
  const text = typeof value === "string" ? value : typeof value === "number" ? String(value) : "";
  const multiline = q.type === "paragraph";
  let type = "text";
  let inputMode: "text" | "numeric" | "decimal" | "tel" | "email" | "url" = "text";
  let autoComplete: string | undefined;
  if (q.system === "email") {
    type = "email";
    inputMode = "email";
    autoComplete = "email";
  } else if (q.system === "phone") {
    type = "tel";
    inputMode = "tel";
    autoComplete = "tel";
  } else if (q.system === "full_name") autoComplete = "name";
  else if (q.type === "number") inputMode = "decimal";
  else if (q.type === "link") {
    type = "url";
    inputMode = "url";
  }
  return (
    <OutlinedInput
      id={a11y.id}
      name={q.id}
      value={text}
      onChange={(e) => onChange(e.target.value === "" ? undefined : e.target.value)}
      onBlur={onBlur}
      disabled={disabled}
      readOnly={readOnly}
      multiline={multiline}
      minRows={multiline ? 4 : undefined}
      type={multiline ? undefined : type}
      error={a11y["aria-invalid"]}
      fullWidth
      autoComplete={autoComplete}
      placeholder={q.type === "link" ? "https://" : undefined}
      sx={touch}
      inputProps={a11yInput(a11y, { inputMode, ...(readOnly ? { "aria-readonly": true } : {}) })}
    />
  );
}

// ---- date: typed DD-MM-YYYY, value ISO (D01) ----

/**
 * A date typed as DD-MM-YYYY (also 30/11/2026). Emits the ISO date when complete, `undefined` when
 * empty and the raw text while it is half-typed, so the engine reports it as not a real date.
 */
export function DateTextInput({
  id,
  name,
  value,
  onChange,
  onBlur,
  disabled,
  readOnly,
  invalid,
  a11y,
  ariaLabel,
}: {
  id: string;
  name?: string;
  value: unknown;
  onChange: (next: string | undefined) => void;
  onBlur?: () => void;
  disabled?: boolean;
  readOnly?: boolean;
  invalid?: boolean;
  a11y?: ControlA11y;
  ariaLabel?: string;
}) {
  const iso = typeof value === "string" ? value : "";
  const [text, setText] = useState(() => formatDateText(iso) || iso);
  const last = useRef<unknown>(value);
  useEffect(() => {
    if (value !== last.current) {
      last.current = value;
      setText(typeof value === "string" ? formatDateText(value) || value : "");
    }
  }, [value]);
  const emit = (next: string | undefined) => {
    last.current = next;
    onChange(next);
  };
  return (
    <OutlinedInput
      id={id}
      name={name}
      value={text}
      placeholder="DD-MM-YYYY"
      onChange={(e) => {
        const t = e.target.value;
        setText(t);
        const p = parseDateText(t);
        emit(p.kind === "ok" ? p.value : p.kind === "empty" ? undefined : t);
      }}
      onBlur={() => {
        const p = parseDateText(text);
        if (p.kind === "ok") setText(formatDateText(p.value));
        onBlur?.();
      }}
      disabled={disabled}
      readOnly={readOnly}
      error={invalid ?? a11y?.["aria-invalid"] ?? false}
      fullWidth
      sx={touch}
      inputProps={{
        ...(a11y ? a11yInput(a11y) : {}),
        ...(ariaLabel ? { "aria-label": ariaLabel } : {}),
        inputMode: "numeric",
        autoComplete: "off",
        maxLength: 10,
      }}
    />
  );
}

export function DateControl({
  q,
  a11y,
  value,
  onChange,
  onBlur,
  disabled,
  readOnly,
}: ControlProps) {
  return (
    <DateTextInput
      id={a11y.id}
      name={q.id}
      value={value}
      onChange={onChange}
      onBlur={onBlur}
      disabled={disabled}
      readOnly={readOnly}
      a11y={a11y}
    />
  );
}

// ---- compensation: whole rupees with Indian grouping (D04) ----

export function MoneyControl({
  q,
  a11y,
  value,
  onChange,
  onBlur,
  disabled,
  readOnly,
}: ControlProps) {
  const amount =
    value && typeof value === "object" && "amount" in value
      ? (value as { amount: unknown }).amount
      : null;
  const numeric = typeof amount === "number" ? amount : null;
  const [focused, setFocused] = useState(false);
  const [raw, setRaw] = useState(amount === null || amount === undefined ? "" : String(amount));
  useEffect(() => {
    if (!focused) setRaw(amount === null || amount === undefined ? "" : String(amount));
  }, [amount, focused]);
  const shown = focused ? raw : numeric !== null ? groupIndian(numeric) : raw;
  return (
    <OutlinedInput
      id={a11y.id}
      name={q.id}
      value={shown}
      onFocus={() => setFocused(true)}
      onChange={(e) => {
        const t = e.target.value;
        setRaw(t);
        const p = parseMoneyText(t);
        onChange(
          p.kind === "ok" ? { amount: p.value } : p.kind === "empty" ? undefined : { amount: t },
        );
      }}
      onBlur={() => {
        setFocused(false);
        onBlur();
      }}
      disabled={disabled}
      readOnly={readOnly}
      error={a11y["aria-invalid"]}
      fullWidth
      startAdornment={<InputAdornment position="start">₹</InputAdornment>}
      sx={touch}
      inputProps={a11yInput(a11y, {
        inputMode: "numeric",
        autoComplete: "off",
        style: { textAlign: "right" },
      })}
    />
  );
}

// ---- choices ----

export function DropdownControl({
  q,
  a11y,
  value,
  onChange,
  onBlur,
  disabled,
  readOnly,
}: ControlProps) {
  return (
    <NativeSelect
      value={typeof value === "string" ? value : ""}
      onChange={(e) => onChange(e.target.value === "" ? undefined : e.target.value)}
      onBlur={onBlur}
      disabled={disabled || readOnly}
      error={a11y["aria-invalid"]}
      input={<OutlinedInput sx={touch} fullWidth />}
      inputProps={a11yInput(a11y, { id: a11y.id, name: q.id })}
    >
      <option value="">Select an option</option>
      {(q.options ?? []).map((o) => (
        <option key={o.id} value={o.id}>
          {o.label}
        </option>
      ))}
    </NativeSelect>
  );
}

function ClearButton({ onClick, label }: { onClick: () => void; label: string }) {
  return (
    <Button
      type="button"
      variant="text"
      size="small"
      onClick={onClick}
      aria-label={label}
      sx={{ alignSelf: "flex-start", minHeight: 44 }}
    >
      Clear answer
    </Button>
  );
}

export function MultipleChoiceControl({
  q,
  a11y,
  value,
  onChange,
  onBlur,
  disabled,
  readOnly,
}: ControlProps) {
  const current =
    value && typeof value === "object" ? (value as { optionId?: string; other?: string }) : {};
  const selected = typeof current.optionId === "string" ? current.optionId : "";
  const otherId = `${a11y.id}-other`;
  return (
    <div className="flex flex-col gap-1">
      <RadioGroup
        name={q.id}
        value={selected}
        onChange={(e) => {
          const id = e.target.value;
          onChange(
            id === "other" ? { optionId: "other", other: current.other ?? "" } : { optionId: id },
          );
        }}
        onBlur={onBlur}
        aria-describedby={a11y["aria-describedby"]}
        aria-invalid={a11y["aria-invalid"]}
        aria-required={a11y["aria-required"]}
        id={a11y.id}
      >
        {(q.options ?? []).map((o) => (
          <FormControlLabel
            key={o.id}
            value={o.id}
            control={<Radio sx={hit} />}
            label={o.label}
            disabled={disabled || readOnly}
            sx={touch}
          />
        ))}
        {q.allowOther ? (
          <FormControlLabel
            value="other"
            control={<Radio sx={hit} />}
            label="Other"
            disabled={disabled || readOnly}
            sx={touch}
          />
        ) : null}
      </RadioGroup>
      {q.allowOther && selected === "other" ? (
        <OutlinedInput
          id={otherId}
          value={current.other ?? ""}
          onChange={(e) => onChange({ optionId: "other", other: e.target.value })}
          onBlur={onBlur}
          disabled={disabled}
          readOnly={readOnly}
          fullWidth
          sx={touch}
          placeholder="Please specify"
          inputProps={{ "aria-label": `${q.label}: other, please specify` }}
        />
      ) : null}
      {!q.required && selected && !disabled && !readOnly ? (
        <ClearButton onClick={() => onChange(undefined)} label={`Clear answer to ${q.label}`} />
      ) : null}
    </div>
  );
}

export function CheckboxesControl({
  q,
  a11y,
  value,
  onChange,
  onBlur,
  disabled,
  readOnly,
}: ControlProps) {
  const selected = Array.isArray(value) ? (value as string[]) : [];
  const toggle = (id: string, on: boolean) => {
    const next = (q.options ?? [])
      .map((o) => o.id)
      .filter((oid) => (oid === id ? on : selected.includes(oid)));
    onChange(next.length === 0 ? undefined : next);
  };
  return (
    <div className="flex flex-col" id={a11y.id}>
      {(q.options ?? []).map((o) => (
        <FormControlLabel
          key={o.id}
          control={
            <Checkbox
              sx={hit}
              checked={selected.includes(o.id)}
              onChange={(e) => toggle(o.id, e.target.checked)}
              onBlur={onBlur}
              name={q.id}
              value={o.id}
              slotProps={{ input: { "aria-invalid": a11y["aria-invalid"] } }}
            />
          }
          label={o.label}
          disabled={disabled || readOnly}
          sx={touch}
        />
      ))}
    </div>
  );
}

export function YesNoControl({
  q,
  a11y,
  value,
  onChange,
  onBlur,
  disabled,
  readOnly,
}: ControlProps) {
  const current = typeof value === "boolean" ? (value ? "yes" : "no") : "";
  const pill = {
    ...touch,
    m: 0,
    mr: 1.5,
    pr: 2,
    border: "1px solid var(--line-strong)",
    borderRadius: "var(--radius)",
    "&:has(.Mui-checked)": { borderColor: "var(--brand)", background: "var(--surface-2)" },
  } as const;
  return (
    <div className="flex flex-col gap-1">
      <RadioGroup
        row
        name={q.id}
        value={current}
        onChange={(e) => onChange(e.target.value === "yes")}
        onBlur={onBlur}
        aria-describedby={a11y["aria-describedby"]}
        aria-invalid={a11y["aria-invalid"]}
        aria-required={a11y["aria-required"]}
        id={a11y.id}
      >
        <FormControlLabel
          value="yes"
          control={<Radio sx={hit} />}
          label="Yes"
          disabled={disabled || readOnly}
          sx={pill}
        />
        <FormControlLabel
          value="no"
          control={<Radio sx={hit} />}
          label="No"
          disabled={disabled || readOnly}
          sx={pill}
        />
      </RadioGroup>
      {!q.required && current && !disabled && !readOnly ? (
        <ClearButton onClick={() => onChange(undefined)} label={`Clear answer to ${q.label}`} />
      ) : null}
    </div>
  );
}

export function ScaleControl({
  q,
  a11y,
  value,
  onChange,
  onBlur,
  disabled,
  readOnly,
}: ControlProps) {
  const max = q.validation?.scaleMax ?? 5;
  const current =
    typeof value === "number" ? String(value) : typeof value === "string" ? value : "";
  return (
    <div className="flex flex-col gap-1">
      <RadioGroup
        row
        name={q.id}
        value={current}
        onChange={(e) => onChange(Number(e.target.value))}
        onBlur={onBlur}
        aria-describedby={a11y["aria-describedby"]}
        aria-invalid={a11y["aria-invalid"]}
        aria-required={a11y["aria-required"]}
        id={a11y.id}
        sx={{ gap: 0.5 }}
      >
        {Array.from({ length: max }, (_, i) => i + 1).map((n) => (
          <FormControlLabel
            key={n}
            value={String(n)}
            control={<Radio sx={hit} />}
            label={String(n)}
            labelPlacement="top"
            disabled={disabled || readOnly}
            sx={{ m: 0, minWidth: 44 }}
          />
        ))}
      </RadioGroup>
      {!q.required && current && !disabled && !readOnly ? (
        <ClearButton onClick={() => onChange(undefined)} label={`Clear answer to ${q.label}`} />
      ) : null}
    </div>
  );
}

/** A single checkbox whose label is the question (the declaration, or a yes/no with mustBeTrue). */
export function DeclarationControl({
  q,
  a11y,
  value,
  onChange,
  onBlur,
  disabled,
  readOnly,
}: ControlProps): ReactNode {
  return (
    <FormControlLabel
      sx={{ ...touch, alignItems: "flex-start", m: 0 }}
      control={
        <Checkbox
          id={a11y.id}
          name={q.id}
          sx={hit}
          checked={value === true}
          onChange={(e) => onChange(e.target.checked)}
          onBlur={onBlur}
          disabled={disabled || readOnly}
          slotProps={{ input: a11yInput(a11y) }}
        />
      }
      label={
        <span className="whitespace-pre-line text-sm font-medium text-ink-1">
          {q.label}
          <RequiredMark required={q.required} />
        </span>
      }
    />
  );
}
