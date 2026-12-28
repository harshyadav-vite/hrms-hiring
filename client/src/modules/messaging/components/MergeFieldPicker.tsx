import { Button } from "@mui/material";
import type { MergeField } from "@/api/hooks/messages";

/** The merge fields of one email type (CONTRACTS 4.16). Choosing one inserts it at the caret. */
export function MergeFieldPicker({
  fields,
  onInsert,
  disabled,
}: {
  fields: MergeField[];
  onInsert: (field: MergeField) => void;
  disabled?: boolean;
}) {
  return (
    <div role="group" aria-label="Merge fields" className="flex flex-col gap-1">
      <span className="text-xs font-semibold text-ink-2">Merge fields</span>
      <p className="m-0 text-xs text-ink-3">
        Click one to put it into the message where the cursor is. It is replaced by the real value
        when the email is sent.
      </p>
      <div className="flex flex-wrap gap-1">
        {fields.map((f) => (
          <Button
            key={f.key}
            size="small"
            variant="outlined"
            disabled={disabled}
            onClick={() => onInsert(f)}
            title={`Inserts {{ ${f.key} }}`}
          >
            {f.label}
          </Button>
        ))}
      </div>
    </div>
  );
}
