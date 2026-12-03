import { Alert } from "@mui/material";

export interface FindingsProps {
  /** Why the document was refused as unsafe (macro, external link, ...). */
  unsafe?: string | null;
  /** Merge fields that are not on the allowed list, as written in the document. */
  unknownFields?: string[];
  /** The lines that mention pay (salary-word check, I04). */
  lines?: string[];
}

/**
 * What the template checks found, in plain words: the unsafe reason, the merge fields that are not
 * allowed and each line that mentions pay, so the person can fix the Word file and upload again.
 */
export function CheckFindings({ unsafe, unknownFields = [], lines = [] }: FindingsProps) {
  if (!unsafe && unknownFields.length === 0 && lines.length === 0) return null;
  return (
    <div className="flex flex-col gap-3" data-testid="check-findings">
      {unsafe ? (
        <Alert severity="error" role="alert">
          {unsafe}
        </Alert>
      ) : null}
      {unknownFields.length > 0 ? (
        <Alert severity="error" role="alert">
          <p className="font-medium">These merge fields are not allowed</p>
          <ul className="mt-1 list-disc pl-5 font-mono text-sm">
            {unknownFields.map((f) => (
              <li key={f}>{f}</li>
            ))}
          </ul>
        </Alert>
      ) : null}
      {lines.length > 0 ? (
        <Alert severity="error" role="alert">
          <p className="font-medium">
            An offer letter must not state pay.{" "}
            {lines.length === 1 ? "This line mentions" : `These ${lines.length} lines mention`}{" "}
            salary or allowances
          </p>
          <ol
            aria-label="Lines that mention pay"
            className="mt-2 list-decimal space-y-1 pl-5 text-sm"
          >
            {lines.map((line) => (
              <li key={line} className="rounded bg-white/60 px-2 py-1 font-mono break-words">
                {line}
              </li>
            ))}
          </ol>
        </Alert>
      ) : null}
    </div>
  );
}
