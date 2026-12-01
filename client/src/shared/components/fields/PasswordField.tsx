import { IconButton, InputAdornment } from "@mui/material";
import { useState } from "react";
import type { FieldValues } from "react-hook-form";
import { Icon } from "@/shared/components/feedback/Icon";
import { TextField, type TextFieldProps } from "./TextField";

/** Password input with a Show/Hide toggle (the toggle is a real button with a name and state). */
export function PasswordField<T extends FieldValues>(
  props: Omit<TextFieldProps<T>, "type" | "endAdornment">,
) {
  const [visible, setVisible] = useState(false);
  return (
    <TextField<T>
      {...props}
      type={visible ? "text" : "password"}
      endAdornment={
        <InputAdornment position="end">
          <IconButton
            aria-label={
              visible ? `Hide ${props.label.toLowerCase()}` : `Show ${props.label.toLowerCase()}`
            }
            aria-pressed={visible}
            onClick={() => setVisible((v) => !v)}
            edge="end"
          >
            <Icon name={visible ? "EyeOff" : "Eye"} decorative size={16} />
          </IconButton>
        </InputAdornment>
      }
    />
  );
}

export const MIN_PASSWORD_LENGTH = 12;

export interface PasswordRule {
  id: string;
  text: string;
  ok: boolean;
}

/** The rules a new password must meet, evaluated live. The server also rejects common passwords. */
export function passwordRules(args: {
  value: string;
  current?: string;
  confirm?: string;
}): PasswordRule[] {
  const rules: PasswordRule[] = [
    {
      id: "length",
      text: `At least ${MIN_PASSWORD_LENGTH} characters`,
      ok: args.value.length >= MIN_PASSWORD_LENGTH,
    },
  ];
  if (args.current !== undefined) {
    rules.push({
      id: "different",
      text: "Different from your current password",
      ok: args.value.length > 0 && args.value !== args.current,
    });
  }
  if (args.confirm !== undefined) {
    rules.push({
      id: "match",
      text: "Both entries match",
      ok: args.value.length > 0 && args.value === args.confirm,
    });
  }
  return rules;
}

/** Visible rule list: each rule says "met" or "not met" in words, never by colour alone. */
export function PasswordRules({ rules }: { rules: PasswordRule[] }) {
  return (
    <ul aria-label="Password rules" className="m-0 flex list-none flex-col gap-0.5 p-0 text-xs">
      {rules.map((r) => (
        <li
          key={r.id}
          className={`flex items-center gap-1 ${r.ok ? "text-success" : "text-ink-3"}`}
        >
          <Icon name={r.ok ? "Check" : "X"} decorative size={12} />
          <span>
            {r.text}
            <span className="sr-only">{r.ok ? " (met)" : " (not met)"}</span>
          </span>
        </li>
      ))}
    </ul>
  );
}
