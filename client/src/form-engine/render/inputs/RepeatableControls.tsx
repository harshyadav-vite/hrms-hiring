import { Button, Checkbox, FormControlLabel, FormLabel, OutlinedInput } from "@mui/material";
import { useEffect, useRef, type ReactNode } from "react";
import { ROWS_MAX } from "../../engine/constants";
import { processAnswer } from "../../engine/rules";
import type { Question } from "../../schema";
import { describeError } from "../describeError";
import { DateTextInput, type ControlProps } from "./controls";

type Row = Record<string, unknown>;

const touch = { minHeight: 44 } as const;

const ROW_MESSAGES: Record<string, string> = {
  required: "Fill in every required field of this entry.",
  invalid: "Check this entry: the year or a date is not valid.",
  max_length: "One answer in this entry is too long.",
  min_date: "The end date is before the start date.",
};

/** Messages for one row, found by running the engine on that row alone. */
function rowProblems(q: Question, row: Row): string[] {
  const v = { ...(q.validation ?? {}) };
  delete v.minRows;
  const { codes } = processAnswer({ ...q, required: false, validation: v }, [row]);
  return codes.map((c) => ROW_MESSAGES[c] ?? describeError(q, c));
}

function Field({ id, label, children }: { id: string; label: string; children: ReactNode }) {
  return (
    <div className="flex min-w-0 flex-1 basis-56 flex-col gap-1">
      <FormLabel
        component="label"
        htmlFor={id}
        className="text-sm font-medium text-ink-1"
        sx={{ color: "var(--ink-1)", "&.Mui-focused": { color: "var(--ink-1)" } }}
      >
        {label}
      </FormLabel>
      {children}
    </div>
  );
}

function TextBox({
  id,
  value,
  onChange,
  disabled,
  readOnly,
  invalid,
  inputMode,
  maxLength,
  suggestions,
}: {
  id: string;
  value: unknown;
  onChange: (next: string) => void;
  disabled: boolean;
  readOnly: boolean;
  invalid: boolean;
  inputMode?: "numeric";
  maxLength?: number;
  /** Offered as a drop-down of suggestions; anything else can still be typed. */
  suggestions?: readonly string[];
}) {
  const listId = suggestions && suggestions.length > 0 ? `${id}-suggestions` : undefined;
  return (
    <>
      <OutlinedInput
        id={id}
        value={typeof value === "string" || typeof value === "number" ? String(value) : ""}
        onChange={(e) => onChange(e.target.value)}
        disabled={disabled}
        readOnly={readOnly}
        error={invalid}
        fullWidth
        sx={touch}
        inputProps={{ "aria-invalid": invalid, inputMode, maxLength, list: listId }}
      />
      {listId ? (
        <datalist id={listId}>
          {suggestions?.map((s) => (
            // a datalist entry is read out through the input it belongs to; it needs no label of its own
            // eslint-disable-next-line jsx-a11y/control-has-associated-label
            <option key={s} value={s} />
          ))}
        </datalist>
      ) : null}
    </>
  );
}

interface RowsProps extends ControlProps {
  noun: string;
  /** Id suffix of the first field of a row (focus goes there after Add). */
  firstField: string;
  blank: () => Row;
  renderRow: (args: {
    row: Row;
    index: number;
    idBase: string;
    invalid: boolean;
    set: (patch: Row) => void;
  }) => ReactNode;
}

function Rows({
  q,
  a11y,
  value,
  update,
  disabled,
  readOnly,
  noun,
  firstField,
  blank,
  renderRow,
}: RowsProps) {
  const stored = Array.isArray(value) ? (value as Row[]) : [];
  const needsRow = q.required || (q.validation?.minRows ?? 0) > 0;
  // A required group shows one empty entry from the start; it is stored on the first keystroke.
  const rows = stored.length === 0 && needsRow ? [blank()] : stored;
  const frozen = disabled || readOnly;
  const groupInvalid = a11y["aria-invalid"];

  // Keyboard users: after Add the focus moves to the new entry; after Remove it returns to Add.
  const pendingFocus = useRef<string | null>(null);
  const rowCount = stored.length;
  useEffect(() => {
    const target = pendingFocus.current;
    if (target) {
      pendingFocus.current = null;
      document.getElementById(target)?.focus();
    }
  }, [rowCount]);

  const write = (next: Row[]) => update(() => (next.length === 0 ? undefined : next));
  const set = (index: number, patch: Row) =>
    write(rows.map((r, i) => (i === index ? { ...r, ...patch } : r)));

  return (
    <div className="flex flex-col gap-3" id={a11y.id}>
      {rows.map((row, i) => {
        const idBase = `${a11y.id}-r${i + 1}`;
        const problems = groupInvalid ? rowProblems(q, row) : [];
        return (
          <fieldset
            key={i}
            className="m-0 flex min-w-0 flex-col gap-3 rounded-ui border border-line p-3"
          >
            <legend className="px-1 text-sm font-medium text-ink-1">
              {noun} {i + 1}
            </legend>
            <div className="flex flex-wrap gap-3">
              {renderRow({
                row,
                index: i,
                idBase,
                invalid: problems.length > 0,
                set: (patch) => set(i, patch),
              })}
            </div>
            {problems.length > 0 ? (
              <p className="m-0 text-sm text-danger">
                <span className="sr-only">Error: </span>
                {problems.join(" ")}
              </p>
            ) : null}
            {frozen || (rows.length === 1 && stored.length === 0) ? null : (
              <Button
                type="button"
                variant="text"
                color="error"
                size="small"
                onClick={() => {
                  pendingFocus.current = `${a11y.id}-add`;
                  write(stored.filter((_, j) => j !== i));
                }}
                aria-label={`Remove ${noun.toLowerCase()} ${i + 1}`}
                sx={{ alignSelf: "flex-start", minHeight: 44 }}
              >
                Remove
              </Button>
            )}
          </fieldset>
        );
      })}
      {frozen ? null : (
        <Button
          type="button"
          variant="outlined"
          disabled={rows.length >= ROWS_MAX}
          id={`${a11y.id}-add`}
          onClick={() => {
            const base = stored.length === 0 && needsRow ? rows : stored;
            pendingFocus.current = `${a11y.id}-r${base.length + 1}-${firstField}`;
            write([...base, blank()]);
          }}
          sx={{ alignSelf: "flex-start", minHeight: 44 }}
        >
          Add {noun.toLowerCase()}
        </Button>
      )}
    </div>
  );
}

export function EducationControl(props: ControlProps) {
  const frozen = { disabled: props.disabled, readOnly: props.readOnly };
  return (
    <Rows
      {...props}
      noun="Education"
      firstField="degree"
      blank={() => ({ degree: "", institute: "", year: null, score: "" })}
      renderRow={({ row, idBase, invalid, set }) => (
        <>
          <Field id={`${idBase}-degree`} label="Degree or course">
            <TextBox
              id={`${idBase}-degree`}
              value={row.degree}
              onChange={(degree) => set({ degree })}
              invalid={invalid}
              {...(props.q.degreeSuggestions ? { suggestions: props.q.degreeSuggestions } : {})}
              {...frozen}
            />
          </Field>
          <Field id={`${idBase}-institute`} label="School, college or university">
            <TextBox
              id={`${idBase}-institute`}
              value={row.institute}
              onChange={(institute) => set({ institute })}
              invalid={invalid}
              {...frozen}
            />
          </Field>
          <Field id={`${idBase}-year`} label="Year of passing">
            <TextBox
              id={`${idBase}-year`}
              value={row.year}
              inputMode="numeric"
              maxLength={4}
              onChange={(text) =>
                set({
                  year:
                    text.trim() === ""
                      ? null
                      : /^[0-9]+$/.test(text.trim())
                        ? Number(text.trim())
                        : text,
                })
              }
              invalid={invalid}
              {...frozen}
            />
          </Field>
          <Field id={`${idBase}-score`} label="Percentage or CGPA">
            <TextBox
              id={`${idBase}-score`}
              value={row.score}
              onChange={(score) => set({ score })}
              invalid={invalid}
              {...frozen}
            />
          </Field>
        </>
      )}
    />
  );
}

export function ExperienceControl(props: ControlProps) {
  const frozen = { disabled: props.disabled, readOnly: props.readOnly };
  return (
    <Rows
      {...props}
      noun="Experience"
      firstField="company"
      blank={() => ({ company: "", role: "", from: "", to: null, current: false })}
      renderRow={({ row, idBase, invalid, set }) => (
        <>
          <Field id={`${idBase}-company`} label="Company">
            <TextBox
              id={`${idBase}-company`}
              value={row.company}
              onChange={(company) => set({ company })}
              invalid={invalid}
              {...frozen}
            />
          </Field>
          <Field id={`${idBase}-role`} label="Role">
            <TextBox
              id={`${idBase}-role`}
              value={row.role}
              onChange={(role) => set({ role })}
              invalid={invalid}
              {...frozen}
            />
          </Field>
          <Field id={`${idBase}-from`} label="From (DD-MM-YYYY)">
            <DateTextInput
              id={`${idBase}-from`}
              value={row.from}
              onChange={(from) => set({ from: from ?? "" })}
              invalid={invalid}
              {...frozen}
            />
          </Field>
          <Field id={`${idBase}-to`} label="To (DD-MM-YYYY)">
            <DateTextInput
              id={`${idBase}-to`}
              value={row.current ? "" : row.to}
              onChange={(to) => set({ to: to ?? null })}
              invalid={invalid}
              disabled={props.disabled || row.current === true}
              readOnly={props.readOnly}
            />
          </Field>
          <FormControlLabel
            sx={{ ...touch, m: 0, flexBasis: "100%" }}
            control={
              <Checkbox
                sx={{ p: "10px" }}
                checked={row.current === true}
                disabled={props.disabled || props.readOnly}
                onChange={(e) => set({ current: e.target.checked, to: null })}
              />
            }
            label="I currently work here"
          />
        </>
      )}
    />
  );
}
