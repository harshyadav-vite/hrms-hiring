import { Button, LinearProgress } from "@mui/material";
import { useEffect, useRef, useState } from "react";
import {
  FILE_EXTENSIONS,
  FILE_KINDS,
  FILE_MAX_FILES_DEFAULT,
  FILE_MAX_MB_DEFAULT,
  MB,
} from "../../engine/constants";
import type { FileRef, Question } from "../../schema";
import { describeError } from "../describeError";
import type { ControlProps } from "./controls";

interface Pending {
  key: number;
  file: File;
  state: "uploading" | "failed";
}

/** Same rules as the engine, applied to a picked File before anything is uploaded. */
export function checkPickedFile(file: File, q: Question): "file_type" | "file_size" | null {
  const v = q.validation ?? {};
  const allowed = (v.accept ?? FILE_KINDS).flatMap((k) => FILE_EXTENSIONS[k]);
  const dot = file.name.lastIndexOf(".");
  const ext = dot >= 0 ? file.name.slice(dot + 1).toLowerCase() : "";
  if (!allowed.includes(ext)) return "file_type";
  if (file.size > (v.maxSizeMb ?? FILE_MAX_MB_DEFAULT) * MB) return "file_size";
  return null;
}

function formatBytes(n: number): string {
  if (n < 1024) return `${n} B`;
  if (n < MB) return `${(n / 1024).toFixed(0)} KB`;
  return `${(n / MB).toFixed(1)} MB`;
}

/**
 * File question: the file is checked (type, size, count) and uploaded the moment it is picked through
 * the injected `uploader`; progress, retry and remove are shown. In preview nothing is uploaded; a
 * locked question (a verified document) can be viewed but not replaced or removed.
 */
export function FileControl({
  q,
  a11y,
  value,
  disabled,
  readOnly,
  update,
  mode,
  uploader,
  fileViewer,
}: ControlProps) {
  const v = q.validation ?? {};
  const maxFiles = v.maxFiles ?? FILE_MAX_FILES_DEFAULT;
  const replace = maxFiles === 1;
  const accept = (v.accept ?? FILE_KINDS).flatMap((k) => FILE_EXTENSIONS[k].map((e) => `.${e}`));
  const files = Array.isArray(value) ? (value as FileRef[]) : [];
  const [pending, setPending] = useState<Pending[]>([]);
  const [notices, setNotices] = useState<string[]>([]);
  const [live, setLive] = useState("");
  const inputRef = useRef<HTMLInputElement>(null);
  const alive = useRef(true);
  const nextKey = useRef(1);
  useEffect(() => {
    alive.current = true;
    return () => {
      alive.current = false;
    };
  }, []);

  const preview = mode === "preview";
  const frozen = disabled || readOnly;
  const uploading = pending.filter((p) => p.state === "uploading").length;
  const full = !replace && files.length + uploading >= maxFiles;

  const upload = async (file: File, key: number) => {
    if (!uploader) return;
    setPending((p) => p.map((x) => (x.key === key ? { ...x, state: "uploading" } : x)));
    try {
      const ref = await uploader(file, q);
      update((prev) => append(prev, ref, replace));
      if (!alive.current) return;
      setPending((p) => p.filter((x) => x.key !== key));
      setLive(`Uploaded ${ref.filename}`);
    } catch {
      if (!alive.current) return;
      setPending((p) => p.map((x) => (x.key === key ? { ...x, state: "failed" } : x)));
      setLive(`Upload of ${file.name} failed`);
    }
  };

  const pick = (list: FileList | null) => {
    if (!list || list.length === 0 || frozen || preview) return;
    const rejected: string[] = [];
    let room = replace ? 1 : maxFiles - files.length - uploading;
    for (const file of Array.from(list)) {
      const code = checkPickedFile(file, q);
      if (code) {
        rejected.push(`${file.name}: ${describeError(q, code)}`);
      } else if (room <= 0) {
        rejected.push(`${file.name}: ${describeError(q, "max_files")}`);
      } else {
        room -= 1;
        const key = nextKey.current++;
        setPending((p) => [...p, { key, file, state: "uploading" }]);
        void upload(file, key);
      }
    }
    setNotices(rejected);
    if (rejected.length > 0) setLive(rejected.join(". "));
    if (inputRef.current) inputRef.current.value = "";
  };

  const choose = full
    ? `Maximum ${maxFiles} files`
    : replace && files.length > 0
      ? "Replace file"
      : files.length > 0
        ? "Add another file"
        : "Choose file";

  return (
    <div className="flex flex-col gap-2">
      {/* eslint-disable-next-line jsx-a11y/control-has-associated-label -- hidden; the visible button below carries the label */}
      <input
        ref={inputRef}
        type="file"
        hidden
        tabIndex={-1}
        accept={accept.join(",")}
        multiple={!replace}
        onChange={(e) => pick(e.target.files)}
        data-testid={`file-input-${q.id}`}
      />
      {frozen ? null : (
        <Button
          type="button"
          id={a11y.id}
          variant="outlined"
          disabled={preview || full}
          onClick={() => inputRef.current?.click()}
          aria-describedby={a11y["aria-describedby"]}
          aria-invalid={a11y["aria-invalid"]}
          aria-label={`${choose} for ${q.label}`}
          sx={{ alignSelf: "flex-start", minHeight: 44 }}
        >
          {choose}
        </Button>
      )}
      {preview ? (
        <p className="m-0 text-sm text-ink-3">Uploads are switched off in the preview.</p>
      ) : null}
      {files.length > 0 ? (
        <ul className="m-0 flex list-none flex-col gap-1 p-0" aria-label={`Files for ${q.label}`}>
          {files.map((f, i) => (
            <li
              key={`${f.uploadId ?? f.documentId ?? f.filename}-${i}`}
              className="flex flex-wrap items-center gap-2 rounded-ui border border-line px-3 py-1"
            >
              <span className="min-w-0 break-all text-sm text-ink-1">{f.filename}</span>
              <span className="text-xs text-ink-3">{formatBytes(f.sizeBytes)}</span>
              <span className="ml-auto flex gap-1">
                {fileViewer ? (
                  <Button
                    type="button"
                    size="small"
                    variant="text"
                    onClick={() => fileViewer(f)}
                    aria-label={`View ${f.filename}`}
                    sx={{ minHeight: 44 }}
                  >
                    View
                  </Button>
                ) : null}
                {frozen ? null : (
                  <Button
                    type="button"
                    size="small"
                    variant="text"
                    color="error"
                    onClick={() => update((prev) => removeAt(prev, i))}
                    aria-label={`Remove ${f.filename}`}
                    sx={{ minHeight: 44 }}
                  >
                    Remove
                  </Button>
                )}
              </span>
            </li>
          ))}
        </ul>
      ) : null}
      {pending.map((p) => (
        <div key={p.key} className="flex flex-col gap-1 rounded-ui border border-line px-3 py-2">
          <span className="break-all text-sm text-ink-1">{p.file.name}</span>
          {p.state === "uploading" ? (
            <LinearProgress aria-label={`Uploading ${p.file.name}`} />
          ) : (
            <span className="flex flex-wrap items-center gap-2 text-sm text-danger">
              Upload failed.
              <Button
                type="button"
                size="small"
                variant="outlined"
                onClick={() => void upload(p.file, p.key)}
                aria-label={`Retry upload of ${p.file.name}`}
                sx={{ minHeight: 44 }}
              >
                Retry
              </Button>
              <Button
                type="button"
                size="small"
                variant="text"
                onClick={() => setPending((list) => list.filter((x) => x.key !== p.key))}
                aria-label={`Dismiss ${p.file.name}`}
                sx={{ minHeight: 44 }}
              >
                Dismiss
              </Button>
            </span>
          )}
        </div>
      ))}
      {notices.length > 0 ? (
        <ul className="m-0 list-none p-0 text-sm text-danger">
          {notices.map((n) => (
            <li key={n}>{n}</li>
          ))}
        </ul>
      ) : null}
      <div role="status" className="sr-only">
        {live}
      </div>
    </div>
  );
}

function append(prev: unknown, ref: FileRef, replace: boolean): FileRef[] {
  const list = Array.isArray(prev) ? (prev as FileRef[]) : [];
  return replace ? [ref] : [...list, ref];
}

function removeAt(prev: unknown, index: number): FileRef[] | undefined {
  const list = Array.isArray(prev) ? (prev as FileRef[]) : [];
  const next = list.filter((_, i) => i !== index);
  return next.length === 0 ? undefined : next;
}
