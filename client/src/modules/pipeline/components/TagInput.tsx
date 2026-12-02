import { Button, TextField } from "@mui/material";
import { useId, useState } from "react";
import { useTagOptions } from "@/api/hooks/applications";

/** Type a tag and press Enter or "Add". Existing company tags are suggested. */
export function TagInput({
  company,
  busy,
  onAdd,
}: {
  company: string;
  busy?: boolean;
  onAdd(name: string): void;
}) {
  const inputId = useId();
  const listId = useId();
  const [name, setName] = useState("");
  const options = useTagOptions(company, name.trim());
  const submit = () => {
    const clean = name.trim().replace(/\s+/g, " ");
    if (!clean) return;
    onAdd(clean);
    setName("");
  };
  return (
    <div className="flex items-end gap-2">
      <div className="flex-1">
        <TextField
          id={inputId}
          label="Add a tag"
          size="small"
          fullWidth
          autoComplete="off"
          value={name}
          onChange={(e) => setName(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === "Enter" && !e.ctrlKey && !e.metaKey) {
              e.preventDefault();
              submit();
            }
          }}
          slotProps={{ htmlInput: { list: listId, maxLength: 60 } }}
        />
        <datalist id={listId}>
          {(options.data ?? []).map((t) => (
            <option key={t.id} value={t.name}>
              {t.name}
            </option>
          ))}
        </datalist>
      </div>
      <Button variant="outlined" size="small" disabled={busy || !name.trim()} onClick={submit}>
        Add
      </Button>
    </div>
  );
}
