import { zodResolver } from "@hookform/resolvers/zod";
import { Alert, Button, Chip } from "@mui/material";
import { useEffect, useRef, useState } from "react";
import { FormProvider, useForm } from "react-hook-form";
import { toast } from "sonner";
import { applyFieldErrors, normalizeError, toastApiError } from "@/api/errors";
import {
  useRemoveTestSetFile,
  useSaveTestSet,
  useTestSet,
  useUploadTestSetFile,
  type TestSet,
  type TestSetFile,
} from "@/api/hooks/assessments";
import type { JobBuilderSectionProps } from "@/app/registry-types";
import { useConfirm } from "@/shared/components/confirm";
import { Icon, IconAction } from "@/shared/components/feedback";
import { TextField, focusFirstInvalid } from "@/shared/components/fields";
import { formatScore } from "@/shared/utils/format";
import { DocumentDialog } from "./DocumentDialog";
import {
  INSTRUCTIONS_MAX,
  LABEL_MAX,
  marksText,
  parseMarks,
  testSetSchema,
  type TestSetFormValues,
} from "./schemas";

const sizeText = (bytes: number) =>
  bytes >= 1024 * 1024
    ? `${(bytes / (1024 * 1024)).toFixed(1)} MB`
    : `${Math.max(1, Math.round(bytes / 1024))} KB`;

function toForm(data: TestSet): TestSetFormValues {
  return {
    maxMarks: marksText(data.maxMarks),
    passMarks: marksText(data.passMarks),
    instructions: data.instructions,
  };
}

interface FileRowProps {
  file: TestSetFile;
  canRemove: boolean;
  onView(): void;
  onRemove(): void;
}

function FileRow({ file, canRemove, onView, onRemove }: FileRowProps) {
  return (
    <li className="flex items-center gap-3 rounded border border-[var(--color-border,#d8dce3)] px-3 py-2">
      <Icon name="FileText" size={18} decorative />
      <div className="min-w-0 flex-1">
        <div className="font-medium">{file.label}</div>
        <div className="truncate text-sm opacity-70">
          {file.fileName} · {sizeText(file.sizeBytes)}
        </div>
      </div>
      <Button size="small" variant="outlined" onClick={onView} aria-label={`View ${file.label}`}>
        View
      </Button>
      {canRemove ? <IconAction icon="X" label={`Remove ${file.label}`} onClick={onRemove} /> : null}
    </li>
  );
}

interface UploaderProps {
  kind: "paper" | "answer_key";
  hasKey: boolean;
  disabled: boolean;
  busy: boolean;
  error: string | null;
  fieldErrors: { label?: string; file?: string };
  onUpload(file: File, label: string): Promise<boolean>;
}

/** Pick a PDF (and, for papers, its label such as Set A) and upload it. */
function Uploader({ kind, hasKey, disabled, busy, error, fieldErrors, onUpload }: UploaderProps) {
  const [label, setLabel] = useState("");
  const [file, setFile] = useState<File | null>(null);
  const [labelProblem, setLabelProblem] = useState<string | null>(null);
  const input = useRef<HTMLInputElement>(null);
  const isKey = kind === "answer_key";
  const noun = isKey ? "answer key" : "paper";

  const submit = async () => {
    if (!file) return;
    if (!isKey && !label.trim()) {
      setLabelProblem("Give the paper a label, for example Set A");
      return;
    }
    setLabelProblem(null);
    const ok = await onUpload(file, isKey ? "Answer key" : label.trim());
    if (ok) {
      setFile(null);
      setLabel("");
      if (input.current) input.current.value = "";
    }
  };
  const labelError = labelProblem ?? fieldErrors.label ?? null;
  return (
    <div className="flex flex-wrap items-end gap-3">
      {isKey ? null : (
        <div className="flex min-w-48 flex-col gap-1">
          <label
            htmlFor={`paper-label-${kind}`}
            className="flex flex-col gap-1 text-sm font-medium"
          >
            Paper label
            <input
              id={`paper-label-${kind}`}
              aria-label="Paper label"
              value={label}
              maxLength={LABEL_MAX}
              disabled={disabled}
              onChange={(e) => setLabel(e.target.value)}
              aria-invalid={labelError ? true : undefined}
              aria-describedby={labelError ? `paper-label-error-${kind}` : undefined}
              placeholder="Set A"
              className="rounded border border-[var(--color-border,#b8bec9)] px-3 py-2 font-normal"
            />
          </label>
          {labelError ? (
            <span
              id={`paper-label-error-${kind}`}
              role="alert"
              className="text-sm text-[var(--color-danger,#b02020)]"
            >
              {labelError}
            </span>
          ) : null}
        </div>
      )}
      <div className="flex flex-col gap-1">
        <label htmlFor={`paper-file-${kind}`} className="flex flex-col gap-1 text-sm font-medium">
          {isKey ? "Answer key (PDF)" : "Paper (PDF)"}
          <input
            id={`paper-file-${kind}`}
            aria-label={isKey ? "Answer key (PDF)" : "Paper (PDF)"}
            ref={input}
            type="file"
            accept="application/pdf,.pdf"
            disabled={disabled}
            onChange={(e) => setFile(e.target.files?.[0] ?? null)}
            aria-describedby={fieldErrors.file ? `paper-file-error-${kind}` : undefined}
            className="font-normal"
          />
        </label>
        {fieldErrors.file ? (
          <span
            id={`paper-file-error-${kind}`}
            role="alert"
            className="text-sm text-[var(--color-danger,#b02020)]"
          >
            {fieldErrors.file}
          </span>
        ) : null}
      </div>
      <Button
        variant="contained"
        disabled={disabled || busy || !file}
        startIcon={<Icon name={isKey ? "Upload" : "Plus"} size={15} decorative />}
        onClick={() => void submit()}
      >
        {isKey ? (hasKey ? "Replace answer key" : "Upload answer key") : "Add paper"}
      </Button>
      {error ? (
        <Alert severity="error" role="alert" className="w-full">
          {error}
        </Alert>
      ) : null}
      <span className="sr-only">{`Adds a ${noun} to this test set`}</span>
    </div>
  );
}

/**
 * Tab 3 "Test set" (U14): maximum and pass marks, instructions, labelled PDF papers and the answer
 * key. Team only, never shown to candidates. The answer key controls exist only for people holding
 * `assessments.answer_key.view` (the server leaves the key out of everyone else's answer). Once
 * marks have been entered, a change makes the next version and the old one stays as it was.
 */
export default function TestSetSection({
  company,
  jobId,
  readOnly,
  onDirtyChange,
}: JobBuilderSectionProps) {
  const query = useTestSet(company, jobId);
  const save = useSaveTestSet(company, jobId);
  const upload = useUploadTestSetFile(company, jobId);
  const remove = useRemoveTestSetFile(company, jobId);
  const confirm = useConfirm();
  const [viewing, setViewing] = useState<TestSetFile | null>(null);
  const [formError, setFormError] = useState<string | null>(null);
  const [uploadError, setUploadError] = useState<{
    kind: string;
    message: string;
    label?: string;
    file?: string;
  } | null>(null);

  const form = useForm<TestSetFormValues>({
    resolver: zodResolver(testSetSchema),
    defaultValues: { maxMarks: "", passMarks: "", instructions: "" },
  });
  const { reset } = form;
  const data = query.data;
  const stamp = data?.updatedAt ?? null;
  useEffect(() => {
    if (data) reset(toForm(data));
    // Reload the form only when the saved record changes, never while the user is typing.
  }, [stamp, data?.versionNo, reset]); // eslint-disable-line react-hooks/exhaustive-deps

  const dirty = form.formState.isDirty;
  useEffect(() => onDirtyChange(dirty), [dirty, onDirtyChange]);

  if (query.isPending) return <p role="status">Loading the test set…</p>;
  if (query.isError || !data) {
    return (
      <Alert severity="error" role="alert">
        {normalizeError(query.error).detail || "The test set could not be loaded."}{" "}
        <Button size="small" onClick={() => void query.refetch()}>
          Try again
        </Button>
      </Alert>
    );
  }

  const canEdit = data.canManage && !readOnly;
  const showKey = data.canViewAnswerKey;

  const submit = form.handleSubmit(
    async (values) => {
      setFormError(null);
      if (data.scored) {
        const ok = await confirm({
          title: `Create version ${data.versionNo + 1}?`,
          body: `Marks have already been entered against version ${data.versionNo}. Saving makes version ${data.versionNo + 1} with these changes; version ${data.versionNo} and its marks stay exactly as they are.`,
          confirmLabel: `Create version ${data.versionNo + 1}`,
        });
        if (!ok) return;
      }
      const max = parseMarks(values.maxMarks);
      const pass = parseMarks(values.passMarks);
      try {
        const next = await save.mutateAsync({
          maxMarks: typeof max === "number" ? max : null,
          passMarks: typeof pass === "number" ? pass : null,
          instructions: values.instructions.trim(),
          expectedUpdatedAt: data.updatedAt,
        });
        reset(toForm(next));
        toast.success(next.versioned ? `Saved as version ${next.versionNo}` : "Test set saved");
      } catch (e) {
        const err = normalizeError(e);
        if (err.code === "STALE_WRITE") {
          setFormError("Someone else changed the test set. Reload this tab and try again.");
        } else if (Object.keys(err.fieldErrors).length > 0) {
          applyFieldErrors(e, form.setError);
        } else {
          setFormError(err.detail || err.title);
        }
      }
    },
    (errors) => focusFirstInvalid(errors, form.setFocus),
  );

  const doUpload =
    (kind: "paper" | "answer_key") =>
    async (file: File, label: string): Promise<boolean> => {
      setUploadError(null);
      try {
        const next = await upload.mutateAsync({ file, label, kind });
        toast.success(next.versioned ? `Added, as version ${next.versionNo}` : "File added");
        return true;
      } catch (e) {
        const err = normalizeError(e);
        const first = (k: string) => err.fieldErrors[k]?.[0];
        setUploadError({
          kind,
          message: first("label") || first("file") ? "" : err.detail || err.title,
          ...(first("label") ? { label: first("label") as string } : {}),
          ...(first("file") ? { file: first("file") as string } : {}),
        });
        return false;
      }
    };

  const doRemove = async (file: TestSetFile) => {
    const ok = await confirm({
      title: `Remove ${file.label}?`,
      body: data.scored
        ? `Marks exist for version ${data.versionNo}, so this makes version ${data.versionNo + 1} without it. The earlier version keeps its file.`
        : "The file is taken off this test set.",
      confirmLabel: "Remove",
      tone: "danger",
    });
    if (!ok) return;
    try {
      const next = await remove.mutateAsync(file.id);
      toast.success(next.versioned ? `Removed, as version ${next.versionNo}` : "File removed");
    } catch (e) {
      toastApiError(e, "Could not remove the file");
    }
  };

  const uploaderErrors = (kind: string) =>
    uploadError?.kind === kind
      ? {
          ...(uploadError.label ? { label: uploadError.label } : {}),
          ...(uploadError.file ? { file: uploadError.file } : {}),
        }
      : {};

  return (
    <div className="flex flex-col gap-5">
      <div className="flex flex-wrap items-center gap-3">
        <Chip
          icon={<Icon name="Lock" size={14} decorative />}
          label="Team only — never shown to candidates"
          color="warning"
          variant="outlined"
          size="small"
        />
        {data.exists ? (
          <span className="text-sm opacity-80">
            Version {data.versionNo}
            {data.maxMarks !== null ? ` · maximum ${formatScore(data.maxMarks)}` : ""}
            {data.passMarks !== null ? ` · pass mark ${formatScore(data.passMarks)}` : ""}
          </span>
        ) : null}
      </div>

      {data.scored ? (
        <Alert severity="info">
          Marks have been entered against version {data.versionNo}. Any change you save now creates
          version {data.versionNo + 1}; version {data.versionNo} stays as it was.
        </Alert>
      ) : null}
      {readOnly ? (
        <Alert severity="info">This job cannot be edited in its current state.</Alert>
      ) : !data.canManage ? (
        <Alert severity="info">You can read the test set but not change it.</Alert>
      ) : null}

      <FormProvider {...form}>
        <form
          noValidate
          aria-label="Test set details"
          className="flex flex-col gap-4"
          onSubmit={(e) => void submit(e)}
        >
          {formError ? (
            <Alert severity="error" role="alert">
              {formError}
            </Alert>
          ) : null}
          <div className="grid gap-4 sm:grid-cols-2">
            <TextField<TestSetFormValues>
              name="maxMarks"
              label="Maximum marks"
              required
              inputMode="decimal"
              disabled={!canEdit}
              hint="Required. One decimal place at most, for example 50 or 62.5."
            />
            <TextField<TestSetFormValues>
              name="passMarks"
              label="Pass mark"
              inputMode="decimal"
              disabled={!canEdit}
              hint="Optional, for reference only. It does not decide anything."
            />
          </div>
          <TextField<TestSetFormValues>
            name="instructions"
            label="Instructions for the team"
            multiline
            rows={4}
            maxLength={INSTRUCTIONS_MAX}
            disabled={!canEdit}
            hint="Shown to the people who run and mark the test."
          />
          {canEdit ? (
            <div>
              <Button type="submit" variant="contained" disabled={save.isPending || !dirty}>
                {save.isPending ? "Saving…" : data.exists ? "Save changes" : "Save test set"}
              </Button>
            </div>
          ) : null}
        </form>
      </FormProvider>

      <section aria-labelledby="papers-heading" className="flex flex-col gap-3">
        <h3 id="papers-heading" className="text-base font-semibold">
          Papers
        </h3>
        {data.papers.length === 0 ? (
          <p className="text-sm opacity-70">
            {data.exists ? "No papers yet." : "Save the maximum marks first, then add the papers."}
          </p>
        ) : (
          <ul className="flex flex-col gap-2" aria-label="Papers">
            {data.papers.map((file) => (
              <FileRow
                key={file.id}
                file={file}
                canRemove={canEdit}
                onView={() => setViewing(file)}
                onRemove={() => void doRemove(file)}
              />
            ))}
          </ul>
        )}
        {canEdit ? (
          <Uploader
            kind="paper"
            hasKey={false}
            disabled={!data.exists}
            busy={upload.isPending}
            error={uploadError?.kind === "paper" ? uploadError.message || null : null}
            fieldErrors={uploaderErrors("paper")}
            onUpload={doUpload("paper")}
          />
        ) : null}
      </section>

      {showKey ? (
        <section aria-labelledby="key-heading" className="flex flex-col gap-3">
          <h3 id="key-heading" className="text-base font-semibold">
            Answer key
          </h3>
          <p className="text-sm opacity-70">
            Visible to HR admins and the hiring manager only. Recruiters and panel members never see
            it.
          </p>
          {data.answerKey ? (
            <ul className="flex flex-col gap-2" aria-label="Answer key">
              <FileRow
                file={data.answerKey}
                canRemove={canEdit}
                onView={() => setViewing(data.answerKey ?? null)}
                onRemove={() => void doRemove(data.answerKey as TestSetFile)}
              />
            </ul>
          ) : (
            <p className="text-sm opacity-70">No answer key uploaded.</p>
          )}
          {canEdit ? (
            <Uploader
              kind="answer_key"
              hasKey={Boolean(data.answerKey)}
              disabled={!data.exists}
              busy={upload.isPending}
              error={uploadError?.kind === "answer_key" ? uploadError.message || null : null}
              fieldErrors={uploaderErrors("answer_key")}
              onUpload={doUpload("answer_key")}
            />
          ) : null}
        </section>
      ) : null}

      {viewing ? (
        <DocumentDialog
          company={company}
          documentId={viewing.documentId}
          title={`${viewing.label} — ${viewing.fileName}`}
          onClose={() => setViewing(null)}
        />
      ) : null}
    </div>
  );
}
