/* Ctrl+Enter saves from anywhere in the form (D13); the inputs inside carry the real semantics. */
/* eslint-disable jsx-a11y/no-noninteractive-element-interactions */
import { zodResolver } from "@hookform/resolvers/zod";
import { Alert, Button, NativeSelect, OutlinedInput } from "@mui/material";
import { useCallback, useEffect, useRef, useState } from "react";
import { Controller, useForm } from "react-hook-form";
import { toast } from "sonner";
import { z } from "zod";
import { applyFieldErrors, normalizeError, toastApiError } from "@/api/errors";
import { senderLabel, useSenders } from "@/api/hooks/companies";
import {
  useEmailTemplate,
  usePreviewTemplate,
  useSaveTemplate,
  useTestSendTemplate,
  type MergeField,
  type TemplatePreview,
} from "@/api/hooks/messages";
import { FieldShell, TextField, focusFirstInvalid } from "@/shared/components/fields";
import { onCtrlEnter } from "@/shared/layout/shortcuts";
import { useDebounce } from "@/shared/hooks/useDebounce";
import { formatDateTime } from "@/shared/utils/format";
import { MergeFieldPicker } from "./MergeFieldPicker";
import { SafeHtml } from "./SafeHtml";
import { applyFormat, insertAt, mergeSnippet, type Format } from "./templateText";

const schema = z.object({
  subject: z.string().trim().min(1, "Enter a subject.").max(200, "Use 200 characters or fewer."),
  bodyHtml: z
    .string()
    .trim()
    .min(1, "Write the message.")
    .max(50_000, "Use 50,000 characters or fewer."),
});
type Values = z.infer<typeof schema>;

const FORMATS: Array<{ id: Format; label: string }> = [
  { id: "paragraph", label: "Paragraph" },
  { id: "bold", label: "Bold" },
  { id: "italic", label: "Italic" },
  { id: "bullets", label: "Bullet list" },
  { id: "link", label: "Link" },
];

export interface TemplateEditorProps {
  company: string;
  emailType: string;
  /** Lets the page ask before the user leaves unsaved changes. */
  onDirtyChange?: (dirty: boolean) => void;
}

export function TemplateEditor({ company, emailType, onDirtyChange }: TemplateEditorProps) {
  const detail = useEmailTemplate(company, emailType);
  const save = useSaveTemplate(company);
  const previewMutation = usePreviewTemplate(company);
  const testSend = useTestSendTemplate(company);
  const senders = useSenders(company);
  const [senderId, setSenderId] = useState("");
  const [preview, setPreview] = useState<TemplatePreview | null>(null);
  const [previewError, setPreviewError] = useState<string | null>(null);
  const bodyRef = useRef<HTMLTextAreaElement | null>(null);

  const form = useForm<Values>({
    resolver: zodResolver(schema),
    defaultValues: { subject: "", bodyHtml: "" },
  });
  const { isDirty } = form.formState;
  useEffect(() => onDirtyChange?.(isDirty), [isDirty, onDirtyChange]);
  useEffect(() => () => onDirtyChange?.(false), [onDirtyChange]);

  const loaded = detail.data;
  useEffect(() => {
    if (loaded && !form.formState.isDirty) {
      form.reset({ subject: loaded.subject, bodyHtml: loaded.bodyHtml });
    }
  }, [loaded, form]);

  // The preview follows the draft (debounced). Nothing is saved or sent by previewing.
  const draftSubject = form.watch("subject");
  const draftBody = form.watch("bodyHtml");
  const dSubject = useDebounce(draftSubject, 500);
  const dBody = useDebounce(draftBody, 500);
  const { mutate: runPreview } = previewMutation;
  useEffect(() => {
    if (!loaded) return;
    if (!dSubject.trim() && !dBody.trim() && !form.formState.isDirty) return; // form not filled yet
    runPreview(
      { emailType, subject: dSubject, bodyHtml: dBody },
      {
        onSuccess: (data) => {
          setPreview(data);
          setPreviewError(null);
        },
        onError: (e) => {
          const error = normalizeError(e);
          const first = Object.values(error.fieldErrors).flat()[0];
          setPreview(null);
          setPreviewError(first ?? error.detail ?? error.title);
        },
      },
    );
  }, [loaded, emailType, dSubject, dBody, runPreview, form]);

  const submit = form.handleSubmit(
    async (values) => {
      try {
        const saved = await save.mutateAsync({
          emailType,
          subject: values.subject,
          bodyHtml: values.bodyHtml,
          expectedVersion: loaded?.version ?? null,
        });
        form.reset({ subject: saved.subject, bodyHtml: saved.bodyHtml });
        toast.success(
          saved.created ? `Saved as version ${String(saved.version)}` : "Nothing had changed",
        );
      } catch (e) {
        const error = normalizeError(e);
        if (error.code === "STALE_WRITE") {
          toast.error(error.detail || "Someone else changed this template. Reload and try again.");
          void detail.refetch();
        } else if (!applyFieldErrors(e, form.setError)) {
          toastApiError(e, "Could not save the template");
        }
      }
    },
    (errors) => focusFirstInvalid(errors, form.setFocus),
  );

  const edit = useCallback(
    (make: (text: string, start: number, end: number) => ReturnType<typeof insertAt>) => {
      const box = bodyRef.current;
      const text = form.getValues("bodyHtml");
      const start = box?.selectionStart ?? text.length;
      const end = box?.selectionEnd ?? text.length;
      const next = make(text, start, end);
      form.setValue("bodyHtml", next.text, { shouldDirty: true, shouldValidate: true });
      requestAnimationFrame(() => {
        box?.focus();
        box?.setSelectionRange(next.start, next.end);
      });
    },
    [form],
  );
  const insertField = (field: MergeField) =>
    edit((text, start, end) => insertAt(text, start, end, mergeSnippet(field)));

  const runTest = async () => {
    try {
      const out = await testSend.mutateAsync({ emailType, senderId: senderId || null });
      toast.success(`Test email queued to ${out.to}`);
    } catch (e) {
      toastApiError(e, "Could not send the test");
    }
  };

  if (detail.isLoading) return <p role="status">Loading the template…</p>;
  if (detail.isError || !loaded) return <p role="alert">Could not load this template.</p>;

  return (
    <form
      className="flex flex-col gap-4"
      onSubmit={(e) => {
        e.preventDefault();
        void submit();
      }}
      onKeyDown={onCtrlEnter(() => void submit())}
      aria-label={`${loaded.label} template`}
      noValidate
    >
      <div className="flex flex-wrap items-baseline gap-3">
        <h2 className="m-0 text-lg font-semibold">{loaded.label}</h2>
        <span className="text-xs text-ink-3">
          {loaded.customised
            ? `Version ${String(loaded.version)} is in use`
            : "Starting wording, not saved yet"}
        </span>
      </div>

      <TextField<Values> name="subject" label="Subject" required control={form.control} />

      <Controller
        control={form.control}
        name="bodyHtml"
        render={({ field, fieldState }) => (
          <FieldShell
            label="Message"
            required
            hint="Plain HTML: paragraphs, bold, lists and links. Anything unsafe is removed when you save."
            error={fieldState.error?.message}
          >
            {(a11y) => (
              <>
                <div role="toolbar" aria-label="Formatting" className="mb-1 flex flex-wrap gap-1">
                  {FORMATS.map((f) => (
                    <Button
                      key={f.id}
                      size="small"
                      variant="outlined"
                      onClick={() =>
                        edit((text, start, end) => applyFormat(text, start, end, f.id))
                      }
                    >
                      {f.label}
                    </Button>
                  ))}
                </div>
                <OutlinedInput
                  id={a11y.id}
                  multiline
                  minRows={12}
                  fullWidth
                  value={field.value}
                  onChange={field.onChange}
                  onBlur={field.onBlur}
                  inputRef={(el: HTMLTextAreaElement | null) => {
                    bodyRef.current = el;
                    field.ref(el);
                  }}
                  error={Boolean(fieldState.error)}
                  inputProps={{
                    "aria-describedby": a11y["aria-describedby"],
                    "aria-invalid": a11y["aria-invalid"],
                    "aria-required": a11y["aria-required"],
                    spellCheck: true,
                    style: { fontFamily: "ui-monospace, Menlo, Consolas, monospace" },
                  }}
                />
              </>
            )}
          </FieldShell>
        )}
      />

      <MergeFieldPicker fields={loaded.mergeFields} onInsert={insertField} />

      <section aria-label="Preview" className="flex flex-col gap-2">
        <h3 className="m-0 text-sm font-semibold">Preview with sample values</h3>
        {previewError ? <Alert severity="error">{previewError}</Alert> : null}
        {preview ? (
          <>
            {preview.warnings.length > 0 ? (
              <Alert severity="warning" role="status">
                <ul className="m-0 pl-4">
                  {preview.warnings.map((w) => (
                    <li key={w.variable}>{w.message}</li>
                  ))}
                </ul>
              </Alert>
            ) : null}
            <p className="m-0 text-sm">
              <strong>Subject:</strong> {preview.subject}
            </p>
            <SafeHtml html={preview.bodyHtml} label="Rendered preview" />
          </>
        ) : previewError ? null : (
          <p role="status" className="m-0 text-sm text-ink-3">
            Preparing the preview…
          </p>
        )}
      </section>

      <div className="flex flex-wrap items-end gap-3">
        <Button type="submit" variant="contained" disabled={save.isPending}>
          Save
        </Button>
        <Button
          variant="text"
          disabled={!isDirty}
          onClick={() => form.reset({ subject: loaded.subject, bodyHtml: loaded.bodyHtml })}
        >
          Discard changes
        </Button>
        <span className="ml-auto flex flex-wrap items-end gap-2">
          <FieldShell label="Send the test from">
            {(a11y) => (
              <NativeSelect
                value={senderId}
                onChange={(e) => setSenderId(e.target.value)}
                input={<OutlinedInput />}
                inputProps={{ id: a11y.id }}
              >
                <option value="">Default sender</option>
                {(senders.data ?? []).map((s) => (
                  <option key={s.id} value={s.id}>
                    {senderLabel(s)}
                  </option>
                ))}
              </NativeSelect>
            )}
          </FieldShell>
          <Button
            variant="outlined"
            disabled={isDirty || testSend.isPending || !loaded.customised}
            title={
              isDirty
                ? "Save your changes first: the test sends the saved version."
                : !loaded.customised
                  ? "Save once first: the test sends the saved version."
                  : undefined
            }
            onClick={() => void runTest()}
          >
            Send test to me
          </Button>
        </span>
      </div>
      <p className="m-0 text-xs text-ink-3">
        The test goes to your own email address. Outside production, all mail is redirected to the
        test inbox.
      </p>

      <section aria-label="Versions" className="flex flex-col gap-1">
        <h3 className="m-0 text-sm font-semibold">Versions</h3>
        <ul className="m-0 flex list-none flex-col gap-1 p-0">
          {loaded.versions.map((v) => (
            <li key={v.version} className="flex flex-wrap items-center gap-2 text-sm">
              <strong>Version {v.version}</strong>
              {v.active ? <span className="text-xs text-ink-3">(in use)</span> : null}
              <span className="text-ink-3">
                {formatDateTime(v.savedAt)} · {v.savedBy}
              </span>
              {!v.active ? (
                <Button
                  size="small"
                  onClick={() => {
                    form.setValue("subject", v.subject, { shouldDirty: true });
                    form.setValue("bodyHtml", v.bodyHtml, { shouldDirty: true });
                  }}
                  aria-label={`Load version ${String(v.version)} into the editor`}
                >
                  Load version {v.version}
                </Button>
              ) : null}
            </li>
          ))}
          {loaded.versions.length === 0 ? (
            <li className="text-sm text-ink-3">No version saved yet.</li>
          ) : null}
        </ul>
      </section>
    </form>
  );
}
