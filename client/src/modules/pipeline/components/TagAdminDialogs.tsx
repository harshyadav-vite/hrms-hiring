import {
  Alert,
  Autocomplete,
  Button,
  Dialog,
  DialogActions,
  DialogContent,
  DialogTitle,
  TextField,
} from "@mui/material";
import { useId, useRef, useState, type ReactNode } from "react";
import { toast } from "sonner";
import { normalizeError } from "@/api/errors";
import { useTagOptions, type TagOption } from "@/api/hooks/applications";
import {
  MAX_TAG_NAME,
  MIN_TAG_REASON,
  useDeactivateTag,
  useMergeTag,
  useRenameTag,
  type TagAdminRow,
} from "@/api/hooks/tagsAdmin";
import { onCtrlEnter } from "@/shared/layout/shortcuts";

interface DialogProps {
  company: string;
  tag: TagAdminRow;
  onClose(): void;
}

function Shell({
  title,
  error,
  children,
  submitLabel,
  submitColor,
  busy,
  onSubmit,
  onClose,
  focusRef,
}: {
  title: string;
  error: string | null;
  children: ReactNode;
  submitLabel: string;
  submitColor?: "primary" | "error";
  busy: boolean;
  onSubmit(): void;
  onClose(): void;
  focusRef: React.RefObject<HTMLElement | null>;
}) {
  const titleId = useId();
  return (
    <Dialog
      open
      onClose={onClose}
      fullWidth
      maxWidth="xs"
      aria-labelledby={titleId}
      onKeyDown={onCtrlEnter(onSubmit)}
      slotProps={{ transition: { onEntered: () => focusRef.current?.focus() } }}
    >
      <DialogTitle id={titleId}>{title}</DialogTitle>
      <form
        noValidate
        onSubmit={(e) => {
          e.preventDefault();
          onSubmit();
        }}
      >
        <DialogContent className="flex flex-col gap-3">
          {error ? (
            <Alert severity="error" role="alert">
              {error}
            </Alert>
          ) : null}
          {children}
        </DialogContent>
        <DialogActions>
          <Button variant="text" onClick={onClose}>
            Cancel
          </Button>
          <Button
            type="submit"
            variant="contained"
            color={submitColor ?? "primary"}
            disabled={busy}
          >
            {submitLabel}
          </Button>
        </DialogActions>
      </form>
    </Dialog>
  );
}

function message(e: unknown, fallback: string): { text: string; field: string | null } {
  const error = normalizeError(e);
  const first = Object.entries(error.fieldErrors).find(([, m]) => m.length > 0);
  return {
    text: first ? first[1].join(" ") : error.detail || error.title || fallback,
    field: first ? first[0] : null,
  };
}

/** Rename: 60 characters, unique ignoring upper/lower case. Linked applications keep the tag. */
export function RenameTagDialog({ company, tag, onClose }: DialogProps) {
  const rename = useRenameTag(company);
  const ref = useRef<HTMLInputElement>(null);
  const [name, setName] = useState(tag.name);
  const [error, setError] = useState<string | null>(null);
  const clean = name.trim().replace(/\s+/g, " ");
  const submit = async () => {
    if (!clean) return setError("Enter a name.");
    if (clean.length > MAX_TAG_NAME) return setError(`Use ${MAX_TAG_NAME} characters or fewer.`);
    if (clean === tag.name) return onClose();
    setError(null);
    try {
      await rename.mutateAsync({ id: tag.id, name: clean });
      toast.success(`Renamed to "${clean}"`);
      onClose();
    } catch (e) {
      setError(message(e, "The tag could not be renamed.").text);
    }
  };
  return (
    <Shell
      title="Rename tag"
      error={error}
      submitLabel={rename.isPending ? "Saving…" : "Save"}
      busy={rename.isPending}
      onSubmit={() => void submit()}
      onClose={onClose}
      focusRef={ref}
    >
      <TextField
        label="Tag name"
        required
        autoComplete="off"
        value={name}
        inputRef={ref}
        onChange={(e) => setName(e.target.value)}
        error={error !== null}
        slotProps={{ htmlInput: { maxLength: MAX_TAG_NAME } }}
        helperText="Everyone who sees this tag sees the new name. Capital letters do not make a different tag."
      />
    </Shell>
  );
}

/** Merge into another active tag: the uses move over, this tag is switched off and points at it. */
export function MergeTagDialog({ company, tag, onClose }: DialogProps) {
  const merge = useMergeTag(company);
  const ref = useRef<HTMLInputElement>(null);
  const [search, setSearch] = useState("");
  const [target, setTarget] = useState<TagOption | null>(null);
  const [error, setError] = useState<string | null>(null);
  const options = useTagOptions(company, search.trim());
  const choices = (options.data ?? []).filter((t) => t.id !== tag.id);
  const submit = async () => {
    if (!target) return setError("Pick the tag to merge into.");
    setError(null);
    try {
      await merge.mutateAsync({ id: tag.id, targetId: target.id });
      toast.success(`Merged "${tag.name}" into "${target.name}"`);
      onClose();
    } catch (e) {
      setError(message(e, "The tags could not be merged.").text);
    }
  };
  return (
    <Shell
      title={`Merge "${tag.name}"`}
      error={error}
      submitLabel={merge.isPending ? "Merging…" : "Merge"}
      busy={merge.isPending}
      onSubmit={() => void submit()}
      onClose={onClose}
      focusRef={ref}
    >
      <Autocomplete<TagOption>
        options={choices}
        value={target}
        inputValue={search}
        onInputChange={(_, v, reason) => {
          if (reason !== "reset") setSearch(v);
        }}
        onChange={(_, v) => {
          setTarget(v);
          setError(null);
        }}
        getOptionLabel={(t) => t.name}
        isOptionEqualToValue={(a, b) => a.id === b.id}
        filterOptions={(all) => all}
        noOptionsText="No active tag matches"
        renderOption={(props, t) => {
          const { key, ...rest } = props as typeof props & { key: string };
          return (
            <li key={key} {...rest}>
              {t.name} ({t.uses})
            </li>
          );
        }}
        renderInput={(params) => (
          <TextField {...params} label="Merge into" required inputRef={ref} autoComplete="off" />
        )}
      />
      <p className="m-0 text-sm text-ink-2">
        The {tag.uses} {tag.uses === 1 ? "use" : "uses"} of "{tag.name}" move to the chosen tag. "
        {tag.name}" is then switched off; typing it later adds the chosen tag. Nothing is deleted.
      </p>
    </Shell>
  );
}

/** Switch off: typed reason (3 to 500 characters). Existing uses stay and can be removed. */
export function DeactivateTagDialog({ company, tag, onClose }: DialogProps) {
  const deactivate = useDeactivateTag(company);
  const ref = useRef<HTMLTextAreaElement>(null);
  const [reason, setReason] = useState("");
  const [touched, setTouched] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const trimmed = reason.trim();
  const invalid =
    trimmed.length < MIN_TAG_REASON
      ? `Give a reason of at least ${MIN_TAG_REASON} characters.`
      : null;
  const submit = async () => {
    setTouched(true);
    if (invalid) return;
    setError(null);
    try {
      await deactivate.mutateAsync({ id: tag.id, reason: trimmed });
      toast.success(`Switched off "${tag.name}"`);
      onClose();
    } catch (e) {
      setError(message(e, "The tag could not be switched off.").text);
    }
  };
  return (
    <Shell
      title={`Switch off "${tag.name}"`}
      error={error}
      submitLabel={deactivate.isPending ? "Switching off…" : "Switch off"}
      submitColor="error"
      busy={deactivate.isPending}
      onSubmit={() => void submit()}
      onClose={onClose}
      focusRef={ref}
    >
      <p className="m-0 text-sm text-ink-2">
        The tag can no longer be added to applications and is not suggested. Applications that
        already have it keep it (shown as switched off) and it can be removed from them.
      </p>
      <TextField
        label="Reason"
        required
        multiline
        minRows={2}
        value={reason}
        inputRef={ref}
        onChange={(e) => setReason(e.target.value)}
        onBlur={() => setTouched(true)}
        error={touched && invalid !== null}
        helperText={touched && invalid ? invalid : "Kept on the record and in the audit log."}
        slotProps={{ htmlInput: { maxLength: 500 } }}
      />
    </Shell>
  );
}
