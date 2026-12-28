import { Button, FormLabel } from "@mui/material";
import { useId, useRef } from "react";
import { toast } from "sonner";
import { Icon } from "@/shared/components/feedback/Icon";

export interface CopyFieldProps {
  label: string;
  value: string;
  /** Toast on success. Default "Link copied". */
  copiedMessage?: string;
  /** Hint under the field. */
  hint?: string;
}

/**
 * A read-only text with a Copy button, for links people paste elsewhere (job link, web address).
 * Clicking or tabbing into the box selects everything. If the browser blocks the clipboard the text
 * stays selected and the toast says how to copy by hand. Never use this for secrets.
 */
export function CopyField({ label, value, copiedMessage = "Link copied", hint }: CopyFieldProps) {
  const id = useId();
  const input = useRef<HTMLInputElement>(null);

  const selectAll = () => input.current?.select();

  const copy = async () => {
    try {
      await navigator.clipboard.writeText(value);
      toast.success(copiedMessage);
    } catch {
      input.current?.focus();
      selectAll();
      toast.message("Press Ctrl+C to copy");
    }
  };

  return (
    <div className="flex flex-col gap-1">
      <FormLabel component="label" htmlFor={id} className="text-xs text-ink-3">
        {label}
      </FormLabel>
      <div className="flex items-center gap-2">
        {/* eslint-disable-next-line jsx-a11y/control-has-associated-label -- labelled by the FormLabel above (htmlFor) */}
        <input
          ref={input}
          id={id}
          type="text"
          readOnly
          value={value}
          onClick={selectAll}
          onFocus={selectAll}
          aria-describedby={hint ? `${id}-hint` : undefined}
          className="h-8 min-w-0 flex-1 rounded-ui border border-line-strong bg-surface-2 px-2 font-mono text-xs text-ink-1"
        />
        <Button
          variant="outlined"
          startIcon={<Icon name="Copy" size={14} decorative />}
          onClick={() => void copy()}
        >
          Copy
        </Button>
      </div>
      {hint ? (
        <p id={`${id}-hint`} className="m-0 text-xs text-ink-3">
          {hint}
        </p>
      ) : null}
    </div>
  );
}
