// Dialogs of the builder toolbar: start from a template, save as a template, import from Excel (F09).
import {
  Alert,
  Button,
  Dialog,
  DialogActions,
  DialogContent,
  DialogTitle,
  FormControlLabel,
  Radio,
  RadioGroup,
} from "@mui/material";
import { useEffect, useId, useRef, useState } from "react";
import { toast } from "sonner";
import { useConfirm } from "@/shared/components/confirm";
import { onCtrlEnter } from "@/shared/layout/shortcuts";
import type { FormSchema } from "../schema";
import { useBuilderUi } from "./context";
import { TextInput } from "./inputs";
import { isLockedSection } from "./ops";
import { LIMITS } from "./rules";
import { useBuilderStoreApi } from "./store";
import type { FormBuilderProps } from "./FormBuilder";

type Templates = NonNullable<FormBuilderProps["templates"]>;

function messageOf(e: unknown, fallback: string): string {
  return e instanceof Error && e.message ? e.message : fallback;
}

/** True when the form holds anything beyond the locked default block. */
function hasUserContent(schema: FormSchema): boolean {
  return schema.sections.some((s) => !isLockedSection(schema, s));
}

export function TemplatePickerDialog({ open, onClose, templates }: { open: boolean; onClose: () => void; templates: Templates }) {
  const store = useBuilderStoreApi();
  const { kind, announce } = useBuilderUi();
  const confirm = useConfirm();
  const titleId = useId();
  const [items, setItems] = useState<{ id: string; name: string }[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [selected, setSelected] = useState("");
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    if (!open) return;
    let cancelled = false;
    setItems(null);
    setError(null);
    setSelected("");
    templates
      .list()
      .then((list) => !cancelled && setItems(list))
      .catch((e: unknown) => !cancelled && setError(messageOf(e, "Could not load the templates.")));
    return () => {
      cancelled = true;
    };
  }, [open, templates]);

  const use = async () => {
    if (!selected || busy) return;
    setBusy(true);
    setError(null);
    try {
      const tpl = await templates.load(selected);
      if (tpl.kind !== kind) {
        setError(`This template is for a ${tpl.kind === "checklist" ? "document checklist" : "application form"}, not for this tab.`);
        return;
      }
      const current = store.getState().schema;
      if (hasUserContent(current)) {
        const sections = current.sections.filter((s) => !isLockedSection(current, s));
        const count = sections.reduce((n, s) => n + s.items.length, 0);
        const ok = await confirm({
          title: "Replace what you have built?",
          body: (
            <>
              Starting from this template replaces your {sections.length} {sections.length === 1 ? "section" : "sections"} and {count}{" "}
              {count === 1 ? "question" : "questions"}. {kind === "application" ? "The default block stays. " : ""}You can undo this with Ctrl+Z.
            </>
          ),
          confirmLabel: "Replace",
          tone: "danger",
        });
        if (!ok) return;
      }
      const res = store.getState().replaceSchema(tpl);
      if (!res.ok) {
        setError(res.reason);
        return;
      }
      const note =
        res.skipped + res.trimmed + res.limited > 0
          ? ` ${res.skipped > 0 ? `${res.skipped} unsupported ${res.skipped === 1 ? "question was" : "questions were"} left out. ` : ""}${res.limited > 0 ? `${res.limited} ${res.limited === 1 ? "question was" : "questions were"} not added because the form is full (${LIMITS.sections} sections, ${LIMITS.questionsTotal} questions at most). ` : ""}${res.trimmed > 0 ? "Some values were shortened to fit the limits." : ""}`.trimEnd()
          : "";
      announce(`Template loaded.${note}`);
      toast.success(`Template loaded.${note}`);
      onClose();
    } catch (e: unknown) {
      setError(messageOf(e, "Could not load that template."));
    } finally {
      setBusy(false);
    }
  };

  return (
    <Dialog open={open} onClose={onClose} fullWidth maxWidth="xs" aria-labelledby={titleId} onKeyDown={onCtrlEnter(() => void use())}>
      <DialogTitle id={titleId}>Start from a template</DialogTitle>
      <DialogContent>
        {error ? <Alert severity="error" role="alert">{error}</Alert> : null}
        {items === null && !error ? <p role="status">Loading templates…</p> : null}
        {items?.length === 0 ? <p>There are no saved templates yet. Build a form and use “Save as template”.</p> : null}
        {items && items.length > 0 ? (
          <RadioGroup aria-label="Template" value={selected} onChange={(_, v) => setSelected(v)}>
            {items.map((t) => (
              <FormControlLabel key={t.id} value={t.id} control={<Radio size="small" />} label={t.name} />
            ))}
          </RadioGroup>
        ) : null}
      </DialogContent>
      <DialogActions>
        <Button onClick={onClose}>Cancel</Button>
        <Button variant="contained" disabled={!selected || busy} onClick={() => void use()}>
          Use template
        </Button>
      </DialogActions>
    </Dialog>
  );
}

export function SaveTemplateDialog({ open, onClose, save }: { open: boolean; onClose: () => void; save: NonNullable<Templates["save"]> }) {
  const store = useBuilderStoreApi();
  const { announce } = useBuilderUi();
  const titleId = useId();
  const [name, setName] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    if (open) {
      setName("");
      setError(null);
    }
  }, [open]);

  const submit = async () => {
    if (busy) return;
    if (name.trim() === "") {
      setError("Enter a name for the template.");
      return;
    }
    setBusy(true);
    try {
      store.getState().flush();
      await save(name.trim(), store.getState().schema);
      announce(`Saved as template ${name.trim()}.`);
      toast.success("Template saved");
      onClose();
    } catch (e: unknown) {
      setError(messageOf(e, "Could not save the template."));
    } finally {
      setBusy(false);
    }
  };

  return (
    <Dialog open={open} onClose={onClose} fullWidth maxWidth="xs" aria-labelledby={titleId} onKeyDown={onCtrlEnter(() => void submit())}>
      <DialogTitle id={titleId}>Save as template</DialogTitle>
      <DialogContent>
        <div className="pt-1">
          <TextInput label="Template name" required value={name} onChange={setName} error={error ?? undefined} maxLength={120} />
        </div>
      </DialogContent>
      <DialogActions>
        <Button onClick={onClose}>Cancel</Button>
        <Button variant="contained" disabled={busy} onClick={() => void submit()}>
          Save template
        </Button>
      </DialogActions>
    </Dialog>
  );
}

const MAX_IMPORT_BYTES = 5 * 1024 * 1024;

export function ImportQuestionsDialog({
  open,
  onClose,
  importQuestions,
}: {
  open: boolean;
  onClose: () => void;
  importQuestions: NonNullable<FormBuilderProps["importQuestions"]>;
}) {
  const store = useBuilderStoreApi();
  const { announce, kind } = useBuilderUi();
  const titleId = useId();
  const fileRef = useRef<HTMLInputElement>(null);
  const [file, setFile] = useState<File | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [done, setDone] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    if (open) {
      setFile(null);
      setError(null);
      setDone(null);
    }
  }, [open]);

  const run = async () => {
    if (!file || busy) return;
    if (file.size > MAX_IMPORT_BYTES) {
      setError("The file is larger than 5 MB.");
      return;
    }
    setBusy(true);
    setError(null);
    try {
      const sections = await importQuestions(file);
      const res = store.getState().appendSections(sections);
      if (!res.ok) {
        setError(res.reason);
        return;
      }
      const text =
        `Added ${res.added} ${res.added === 1 ? "question" : "questions"} in ${sections.length} ${sections.length === 1 ? "section" : "sections"}.` +
        (res.skipped > 0 ? ` ${res.skipped} skipped because that type is not available here or the engine would refuse it.` : "") +
        (res.limited > 0 ? ` ${res.limited} not added because the form is full (${LIMITS.sections} sections, ${LIMITS.questionsTotal} questions at most).` : "") +
        (res.trimmed > 0 ? " Some values were shortened to fit the limits." : "");
      setDone(text);
      announce(text);
      toast.success(text);
    } catch (e: unknown) {
      setError(messageOf(e, "Could not read that file."));
    } finally {
      setBusy(false);
    }
  };

  return (
    <Dialog open={open} onClose={onClose} fullWidth maxWidth="sm" aria-labelledby={titleId} onKeyDown={onCtrlEnter(() => void run())}>
      <DialogTitle id={titleId}>Import from Excel</DialogTitle>
      <DialogContent>
        <p className="mt-0">
          Use one row per {kind === "checklist" ? "item" : "question"}. The first row holds these column names. Imported sections are added at the end; nothing already built is changed.
        </p>
        <table className="mb-3 w-full border-collapse text-left" aria-label="Import sheet columns">
          <thead>
            <tr>
              <th className="border-b border-line py-1 pr-2">Column</th>
              <th className="border-b border-line py-1">What to write</th>
            </tr>
          </thead>
          <tbody>
            {[
              ["section", "The section the row belongs to. Rows with the same section are grouped."],
              ["type", kind === "checklist" ? "file, short_text, date or yes_no" : "short_text, paragraph, multiple_choice, checkboxes, dropdown, yes_no, number, date, linear_scale, file, link, education, experience or compensation"],
              ["label", "The question or document name."],
              ["required", "yes or no."],
              ["options", "For choice questions: the options separated by ;  for example Fresher;1-3 years;3+ years"],
              ["help", "Optional help text."],
              ["validation", "Optional, for example max=2000 or accept=pdf;jpg"],
            ].map(([col, text]) => (
              <tr key={col}>
                <td className="py-0.5 pr-2 align-top font-mono">{col}</td>
                <td className="py-0.5">{text}</td>
              </tr>
            ))}
          </tbody>
        </table>
        <p className="mb-1 mt-0 font-semibold">Choose the Excel file</p>
        <input
          aria-label="Excel file"
          ref={fileRef}
          type="file"
          accept=".xlsx,.xls,.csv"
          onChange={(e) => {
            setFile(e.target.files?.[0] ?? null);
            setDone(null);
            setError(null);
          }}
        />
        {error ? <Alert severity="error" role="alert" className="mt-2">{error}</Alert> : null}
        {done ? <Alert severity="success" role="status" className="mt-2">{done}</Alert> : null}
      </DialogContent>
      <DialogActions>
        <Button onClick={onClose}>{done ? "Close" : "Cancel"}</Button>
        <Button variant="contained" disabled={!file || busy || done !== null} onClick={() => void run()}>
          Import
        </Button>
      </DialogActions>
    </Dialog>
  );
}
