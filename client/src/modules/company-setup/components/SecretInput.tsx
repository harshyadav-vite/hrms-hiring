import { Button, OutlinedInput } from "@mui/material";
import { useState } from "react";
import { useController, type FieldValues } from "react-hook-form";
import { FieldShell } from "@/shared/components/fields";
import { useFieldControl, type BaseFieldProps } from "@/shared/components/fields/TextField";

export interface SecretInputProps<T extends FieldValues> extends BaseFieldProps<T> {
  /** True when the server already holds a value. It is never sent to the browser. */
  isSet: boolean;
}

/**
 * A write-only secret. When one is stored the field shows "••••••••" and a Replace button; the real
 * value is never fetched, never pre-filled and never shown again. Left empty = keep what is stored.
 */
export function SecretInput<T extends FieldValues>(props: SecretInputProps<T>) {
  const control = useFieldControl(props.control);
  const { field, fieldState } = useController({ name: props.name, control });
  const [replacing, setReplacing] = useState(false);
  const error = fieldState.error?.message;
  const showInput = !props.isSet || replacing;
  return (
    <FieldShell label={props.label} required={props.required} hint={props.hint} error={error}>
      {(a11y) =>
        showInput ? (
          <div className="flex items-center gap-2">
            <OutlinedInput
              id={a11y.id}
              name={field.name}
              type="password"
              value={(field.value as string | undefined) ?? ""}
              onChange={field.onChange}
              onBlur={field.onBlur}
              inputRef={field.ref}
              disabled={props.disabled}
              error={Boolean(error)}
              fullWidth
              inputProps={{
                autoComplete: "new-password",
                "aria-describedby": a11y["aria-describedby"],
                "aria-invalid": a11y["aria-invalid"],
                "aria-required": a11y["aria-required"],
              }}
            />
            {props.isSet ? (
              <Button
                variant="text"
                onClick={() => {
                  field.onChange("");
                  setReplacing(false);
                }}
              >
                Keep saved
              </Button>
            ) : null}
          </div>
        ) : (
          <div className="flex items-center gap-2">
            <span
              id={a11y.id}
              aria-describedby={a11y["aria-describedby"]}
              className="inline-flex h-10 w-full items-center rounded-ui border border-line-strong bg-surface-2 px-3 text-ink-3"
            >
              <span aria-hidden="true">••••••••</span>
              <span className="sr-only">
                A password is saved. Choose Replace to enter a new one.
              </span>
            </span>
            <Button variant="outlined" onClick={() => setReplacing(true)}>
              Replace
            </Button>
          </div>
        )
      }
    </FieldShell>
  );
}
