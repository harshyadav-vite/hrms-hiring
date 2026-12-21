import { Alert, Button, Dialog, DialogActions, DialogContent, DialogTitle } from "@mui/material";
import { useCallback, useEffect, useId, useMemo, useRef, useState } from "react";
import { normalizeError } from "@/api/errors";
import {
  downloadPublicDocument,
  publicFilePath,
  removePublicFile,
  savePublicAnswer,
  submitPublicDocuments,
  uploadPublicDocument,
  type DocumentsSection,
} from "@/api/hooks/documents";
import { COMPANY_INACTIVE_CODE, COMPANY_INACTIVE_MESSAGE } from "@/api/hooks/status";
import { FormRenderer, type FormRendererHandle } from "@/form-engine";
import type { AnswerMap, FileRef, Question } from "@/form-engine/schema";
import { ToneChip, type Tone } from "@/shared/components/chips";
import { DocumentViewer, publicSource } from "@/shared/components/viewer";
import { formatDate } from "@/shared/utils/format";

const ANSWER_SAVE_DELAY_MS = 700;

const STATE_NOTE: Record<
  DocumentsSection["state"],
  { label: string; tone: Tone; message: string }
> = {
  sent: {
    label: "Waiting for your documents",
    tone: "info",
    message:
      "Upload each document below. Your uploads are saved as you go; press Submit when done.",
  },
  sent_back: {
    label: "Please fix the marked items",
    tone: "danger",
    message:
      "Some documents need to be uploaded again. The reason is shown beside each one. Press Submit when you have replaced them.",
  },
  submitted: {
    label: "With us for checking",
    tone: "warning",
    message: "Thank you. Your documents were submitted and are being checked.",
  },
  verified: {
    label: "All verified",
    tone: "success",
    message: "Your documents are verified. Nothing more is needed from you here.",
  },
};

function fileIds(value: unknown): string[] {
  return Array.isArray(value)
    ? (value as FileRef[]).flatMap((f) => (f.documentId ? [f.documentId] : []))
    : [];
}

function isEmptyAnswer(v: unknown): boolean {
  return v === undefined || v === null || v === "" || (Array.isArray(v) && v.length === 0);
}

interface Props {
  token: string;
  data: unknown;
  refresh(): void;
}

/**
 * The candidate's documents on the status page (U22): the frozen checklist in `FormRenderer
 * mode="checklist"`, one card per item with its state and, for an item sent back, the reason. Each file
 * is stored the moment it is picked and typed answers are saved after a short pause, so closing the
 * page loses nothing. Items already verified are locked (I02) and a verified or submitted request is
 * read-only. Nothing here names who checked a document.
 */
export function DocumentsStatusSection({ token, data, refresh }: Props) {
  const headingId = useId();
  const [view, setView] = useState<DocumentsSection>(data as DocumentsSection);
  useEffect(() => setView(data as DocumentsSection), [data]);
  const [answers, setAnswers] = useState<AnswerMap>(view.answers);
  const [errors, setErrors] = useState<Record<string, string[]>>({});
  const [notice, setNotice] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);
  const [viewing, setViewing] = useState<FileRef | null>(null);
  const handle = useRef<FormRendererHandle>(null);
  const answersRef = useRef(answers);
  useEffect(() => {
    answersRef.current = answers;
  });
  const timers = useRef(new Map<string, ReturnType<typeof setTimeout>>());
  useEffect(() => {
    const live = timers.current;
    return () => live.forEach((t) => clearTimeout(t));
  }, []);

  const questions = useMemo(() => {
    const map = new Map<string, Question>();
    for (const s of view.schema.sections) for (const q of s.items) map.set(q.id, q);
    return map;
  }, [view.schema]);

  // Take the server's copy, but never over a typed answer that is still waiting to be saved.
  const adopt = useCallback((next: DocumentsSection) => {
    setView(next);
    setAnswers((prev) => {
      const merged: AnswerMap = { ...next.answers };
      for (const id of timers.current.keys()) {
        if (prev[id] !== undefined) merged[id] = prev[id];
        else delete merged[id];
      }
      return merged;
    });
  }, []);

  const fail = useCallback(
    (e: unknown, fallback: string) => {
      const error = normalizeError(e);
      if (error.code === COMPANY_INACTIVE_CODE) {
        setNotice(COMPANY_INACTIVE_MESSAGE);
        refresh(); // the refreshed page no longer offers the upload and Submit buttons
        return;
      }
      setNotice(error.detail || error.title || fallback);
    },
    [refresh],
  );

  const uploader = useCallback(
    async (file: File, q: Question): Promise<FileRef> => {
      setNotice(null);
      try {
        // One file per item: the server is strict, so the old file is removed before the new one.
        const existing = fileIds(answersRef.current[q.id]);
        const single = (q.validation?.maxFiles ?? 1) === 1;
        if (single) {
          for (const id of existing) adopt(await removePublicFile(token, q.id, id));
        }
        const before = new Set(single ? [] : existing);
        const next = await uploadPublicDocument(token, q.id, file);
        adopt(next);
        const stored = (next.answers[q.id] as FileRef[] | undefined) ?? [];
        const added = stored.find((f) => f.documentId && !before.has(f.documentId));
        if (!added) throw new Error("The file was not stored.");
        return added;
      } catch (e) {
        fail(e, "That file could not be uploaded.");
        throw e;
      }
    },
    [token, adopt, fail],
  );

  const saveLater = (id: string, value: unknown) => {
    const timers_ = timers.current;
    const old = timers_.get(id);
    if (old) clearTimeout(old);
    timers_.set(
      id,
      setTimeout(() => {
        timers_.delete(id);
        savePublicAnswer(token, id, isEmptyAnswer(value) ? null : value)
          .then((next) => {
            setErrors((prev) => {
              const rest = { ...prev };
              delete rest[id];
              return rest;
            });
            adopt(next);
          })
          .catch((e: unknown) => {
            const error = normalizeError(e);
            const own = error.fieldErrors?.[id];
            if (own) setErrors((prev) => ({ ...prev, [id]: own }));
            else fail(e, "That answer could not be saved.");
          });
      }, ANSWER_SAVE_DELAY_MS),
    );
  };

  const onChange = (next: AnswerMap) => {
    const prev = answersRef.current;
    setAnswers(next);
    for (const id of new Set([...Object.keys(prev), ...Object.keys(next)])) {
      if (JSON.stringify(prev[id]) === JSON.stringify(next[id])) continue;
      const q = questions.get(id);
      if (!q) continue;
      if (q.type === "file") {
        // Added files were stored by the uploader; a removed one is detached here.
        const kept = new Set(fileIds(next[id]));
        for (const docId of fileIds(prev[id]).filter((d) => !kept.has(d))) {
          setNotice(null);
          removePublicFile(token, id, docId)
            .then(adopt)
            .catch((e: unknown) => fail(e, "Could not remove that file."));
        }
      } else {
        saveLater(id, next[id]);
      }
    }
  };

  const submit = async () => {
    setNotice(null);
    if (!(handle.current?.validate() ?? true)) return;
    setSubmitting(true);
    try {
      const next = await submitPublicDocuments(token);
      setErrors({});
      setView(next);
      setAnswers(next.answers);
      refresh();
    } catch (e) {
      const error = normalizeError(e);
      if (error.fieldErrors && Object.keys(error.fieldErrors).length > 0) {
        setErrors(error.fieldErrors);
      } else {
        fail(e, "We could not submit your documents.");
      }
    } finally {
      setSubmitting(false);
    }
  };

  const note = STATE_NOTE[view.state];
  const lockedIds = Object.entries(view.itemStatus)
    .filter(([, s]) => s.state === "verified")
    .map(([id]) => id);

  return (
    <section aria-labelledby={headingId} className="flex flex-col gap-3">
      <div className="flex flex-wrap items-center gap-2">
        <h2 id={headingId} className="m-0 text-lg font-semibold">
          Your documents
        </h2>
        <ToneChip tone={note.tone} label={note.label} />
      </div>
      <p className="m-0 text-sm">
        Please upload by <strong>{formatDate(view.dueDate)}</strong>.
      </p>
      {view.overdue ? (
        <Alert severity="warning">
          The due date has passed. You can still upload your documents; please do it as soon as you
          can.
        </Alert>
      ) : null}
      <Alert severity={view.state === "verified" ? "success" : "info"}>{note.message}</Alert>
      {notice ? (
        <Alert severity="error" onClose={() => setNotice(null)}>
          {notice}
        </Alert>
      ) : null}

      <FormRenderer
        schema={view.schema}
        mode="checklist"
        value={answers}
        onChange={onChange}
        errors={errors}
        itemStatus={view.itemStatus}
        lockedIds={lockedIds}
        uploader={uploader}
        fileViewer={setViewing}
        disabled={!view.canEdit}
        handleRef={handle}
      />

      {view.canEdit ? (
        <div>
          <Button
            variant="contained"
            size="large"
            onClick={() => void submit()}
            disabled={submitting}
            sx={{ minHeight: 44 }}
          >
            {submitting ? "Submitting…" : "Submit documents"}
          </Button>
        </div>
      ) : null}

      {viewing?.documentId ? (
        <Dialog open onClose={() => setViewing(null)} fullWidth maxWidth="md">
          <DialogTitle>{viewing.filename}</DialogTitle>
          <DialogContent>
            <div className="h-[70vh] min-h-[360px]">
              <DocumentViewer
                source={publicSource(publicFilePath(token, viewing.documentId))}
                title={viewing.filename}
                download={() => downloadPublicDocument(token, viewing.documentId as string)}
              />
            </div>
          </DialogContent>
          <DialogActions>
            <Button onClick={() => setViewing(null)}>Close</Button>
          </DialogActions>
        </Dialog>
      ) : null}
    </section>
  );
}
