import { Button, OutlinedInput } from "@mui/material";
import { useEffect, useId, useState } from "react";
import { toast } from "sonner";
import { normalizeError, toastApiError } from "@/api/errors";
import { FieldShell } from "@/shared/components/fields";
import { parseLines } from "../schemas";

export interface LineListCardProps {
  title: string;
  description: string;
  label: string;
  hint: string;
  /** Wire name of the field in server `fieldErrors` ("domains" / "origins"). */
  fieldName: string;
  values: string[] | undefined;
  /** Returns an error text, or null when the lines look fine. The server stays authoritative. */
  check: (text: string) => string | null;
  save: (lines: string[]) => Promise<unknown>;
  extra?: React.ReactNode;
}

/** A list edited as one line per item (allowed domains, allowed origins). */
export function LineListCard(props: LineListCardProps) {
  const id = useId();
  const [text, setText] = useState("");
  const [dirty, setDirty] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [pending, setPending] = useState(false);

  useEffect(() => {
    if (props.values && !dirty) setText(props.values.join("\n"));
  }, [props.values, dirty]);

  const submit = async () => {
    const problem = props.check(text);
    if (problem) {
      setError(problem);
      return;
    }
    setError(null);
    setPending(true);
    try {
      await props.save(parseLines(text));
      setDirty(false);
      toast.success(`${props.title} saved`);
    } catch (e) {
      const messages = normalizeError(e).fieldErrors[props.fieldName];
      if (messages?.length) setError(messages.join(" "));
      else toastApiError(e, "Could not save");
    } finally {
      setPending(false);
    }
  };

  return (
    <section
      aria-labelledby={`${id}-title`}
      className="rounded-lg border border-line bg-surface p-4"
    >
      <h2 id={`${id}-title`} className="m-0 mb-1 text-base font-semibold">
        {props.title}
      </h2>
      <p className="m-0 mb-3 text-ink-3">{props.description}</p>
      <FieldShell label={props.label} hint={props.hint} error={error ?? undefined}>
        {(a11y) => (
          <OutlinedInput
            id={a11y.id}
            value={text}
            multiline
            minRows={4}
            fullWidth
            error={Boolean(error)}
            onChange={(e) => {
              setText(e.target.value);
              setDirty(true);
            }}
            inputProps={{
              spellCheck: false,
              "aria-describedby": a11y["aria-describedby"],
              "aria-invalid": a11y["aria-invalid"],
            }}
          />
        )}
      </FieldShell>
      {props.extra}
      <div className="mt-3">
        <Button variant="contained" disabled={pending || !dirty} onClick={() => void submit()}>
          {pending ? "Saving…" : "Save"}
        </Button>
      </div>
    </section>
  );
}
