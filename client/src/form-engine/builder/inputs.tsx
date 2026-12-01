// Small controlled inputs used by the editors: compact MUI fields with visible labels. They hold no
// form state of their own beyond what the user is typing (dates), so the builder store stays the truth.
import { IconButton, TextField as MuiTextField, Tooltip, type TextFieldProps } from "@mui/material";
import { useEffect, useId, useRef, useState, type ReactNode } from "react";
import { Icon } from "@/shared/components/feedback/Icon";
import { formatDateText, parseDateText } from "@/shared/components/fields/parsers";
import type { IconName } from "@/shared/icons";

type Common = {
  label: string;
  hint?: string;
  disabled?: boolean;
  error?: string | undefined;
  className?: string;
  inputRef?: TextFieldProps["inputRef"];
};

export function TextInput(
  props: Common & {
    value: string;
    onChange: (v: string) => void;
    multiline?: boolean;
    maxLength?: number;
    required?: boolean;
    placeholder?: string;
  },
) {
  const id = useId();
  const describedBy = [props.hint ? `${id}-hint` : "", props.error ? `${id}-err` : ""].filter(Boolean).join(" ");
  return (
    <MuiTextField
      id={id}
      label={props.label}
      value={props.value}
      onChange={(e) => props.onChange(e.target.value)}
      disabled={props.disabled}
      multiline={props.multiline}
      minRows={props.multiline ? 2 : undefined}
      required={props.required}
      placeholder={props.placeholder}
      error={Boolean(props.error)}
      helperText={props.error ?? props.hint}
      fullWidth
      className={props.className}
      inputRef={props.inputRef}
      slotProps={{
        htmlInput: {
          maxLength: props.maxLength,
          "aria-describedby": describedBy || undefined,
          "aria-invalid": props.error ? true : undefined,
        },
        formHelperText: { id: props.error ? `${id}-err` : `${id}-hint` },
      }}
    />
  );
}

export function NumberInput(
  props: Common & {
    value: number | undefined;
    onChange: (v: number | undefined) => void;
    min?: number;
    max?: number;
    step?: number;
  },
) {
  return (
    <MuiTextField
      type="number"
      label={props.label}
      value={props.value ?? ""}
      onChange={(e) => {
        const raw = e.target.value;
        if (raw === "") return props.onChange(undefined);
        const n = Number(raw);
        if (!Number.isNaN(n)) props.onChange(n);
      }}
      disabled={props.disabled}
      error={Boolean(props.error)}
      helperText={props.error ?? props.hint}
      fullWidth
      className={props.className}
      slotProps={{ htmlInput: { min: props.min, max: props.max, step: props.step ?? 1, inputMode: "numeric" } }}
    />
  );
}

/** A native select: reliable with keyboards and screen readers, and compact. */
export function SelectInput<V extends string>(
  props: Common & {
    value: V | "";
    onChange: (v: V) => void;
    options: ReadonlyArray<{ value: V; label: string; disabled?: boolean }>;
    placeholder?: string;
  },
) {
  return (
    <MuiTextField
      select
      label={props.label}
      value={props.value}
      onChange={(e) => props.onChange(e.target.value as V)}
      disabled={props.disabled}
      error={Boolean(props.error)}
      helperText={props.error ?? props.hint}
      fullWidth
      className={props.className}
      slotProps={{ select: { native: true }, inputLabel: { shrink: true } }}
    >
      {props.placeholder !== undefined && props.value === "" ? (
        <option value="" disabled>
          {props.placeholder}
        </option>
      ) : null}
      {props.options.map((o) => (
        <option key={o.value} value={o.value} disabled={o.disabled}>
          {o.label}
        </option>
      ))}
    </MuiTextField>
  );
}

/** A date typed as DD-MM-YYYY; the value is ISO `YYYY-MM-DD` (D01). */
export function DateInput(props: Common & { value: string | undefined; onChange: (iso: string | undefined) => void }) {
  const [text, setText] = useState(() => formatDateText(props.value));
  const [bad, setBad] = useState(false);
  const last = useRef(props.value);
  useEffect(() => {
    if (props.value !== last.current) {
      last.current = props.value;
      setText(formatDateText(props.value));
      setBad(false);
    }
  }, [props.value]);
  const emit = (v: string | undefined) => {
    last.current = v;
    props.onChange(v);
  };
  return (
    <MuiTextField
      label={props.label}
      value={text}
      onChange={(e) => {
        const next = e.target.value;
        setText(next);
        const parsed = parseDateText(next);
        if (parsed.kind === "ok") {
          setBad(false);
          emit(parsed.value);
        } else {
          if (parsed.kind === "empty") setBad(false);
          emit(undefined);
        }
      }}
      onBlur={() => {
        const parsed = parseDateText(text);
        if (parsed.kind === "ok") setText(formatDateText(parsed.value));
        else setBad(parsed.kind === "invalid");
      }}
      disabled={props.disabled}
      placeholder="DD-MM-YYYY"
      error={bad || Boolean(props.error)}
      helperText={bad ? "Enter a real date as DD-MM-YYYY" : (props.error ?? props.hint ?? "DD-MM-YYYY")}
      fullWidth
      className={props.className}
      slotProps={{ htmlInput: { inputMode: "numeric", maxLength: 10, autoComplete: "off" } }}
    />
  );
}

export function Fieldset(props: { legend: string; children: ReactNode; className?: string }) {
  return (
    <fieldset className={`m-0 min-w-0 border-0 p-0 ${props.className ?? ""}`}>
      <legend className="mb-1 p-0 text-[0.8125rem] font-semibold text-ink-2">{props.legend}</legend>
      {props.children}
    </fieldset>
  );
}


/**
 * Icon-only button with a required accessible name and tooltip. (U02's `IconAction` types `size` as
 * number, which collides with MUI's `size`; see FOLLOWUPS "U03 C8".)
 */
export function IconBtn(props: {
  icon: IconName;
  label: string;
  onClick: () => void;
  disabled?: boolean;
  /** Why it is disabled (shown on hover and read after the name by assistive technology). */
  disabledReason?: string;
  size?: number;
}) {
  const reasonId = useId();
  const reason = props.disabled ? props.disabledReason : undefined;
  return (
    <Tooltip title={props.disabled ? (reason ?? "") : props.label}>
      <span className="inline-flex">
        <IconButton
          size="small"
          aria-label={props.label}
          aria-describedby={reason ? reasonId : undefined}
          disabled={props.disabled}
          onClick={props.onClick}
        >
          <Icon name={props.icon} decorative size={props.size ?? 16} />
        </IconButton>
        {reason ? (
          <span id={reasonId} className="sr-only">
            {reason}
          </span>
        ) : null}
      </span>
    </Tooltip>
  );
}
