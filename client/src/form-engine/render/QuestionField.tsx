import type { FileRef, Question } from "../schema";
import {
  CheckboxesControl,
  DateControl,
  DeclarationControl,
  DropdownControl,
  MoneyControl,
  MultipleChoiceControl,
  ScaleControl,
  TextControl,
  YesNoControl,
  type ControlProps,
} from "./inputs/controls";
import { FileControl } from "./inputs/FileControl";
import { EducationControl, ExperienceControl } from "./inputs/RepeatableControls";
import { Frame } from "./Frame";
import { isSensitive, ReadonlyValue } from "./ReadonlyValue";

export interface QuestionFieldProps {
  q: Question;
  id: string;
  value: unknown;
  /** Messages already shown for this question. */
  errors: string[];
  mode: "apply" | "preview" | "checklist" | "readonly";
  disabled: boolean;
  locked: boolean;
  hideSensitive: boolean;
  onChange: (next: unknown) => void;
  onBlur: () => void;
  /** Change from the latest stored value (uploads finish after the render that started them). */
  update: (fn: (prev: unknown) => unknown) => void;
  uploader?: ((file: File, q: Question) => Promise<FileRef>) | undefined;
  fileViewer?: ((ref: FileRef) => void) | undefined;
  /** Checklist: a note shown first, for example why the document must be uploaded again. */
  note?: string | undefined;
}

const GROUP_TYPES = new Set([
  "multiple_choice",
  "checkboxes",
  "yes_no",
  "linear_scale",
  "education",
  "experience",
  "file",
]);

function helpText(q: Question): string | undefined {
  const parts: string[] = [];
  if (q.help) parts.push(q.help);
  const v = q.validation ?? {};
  if (q.type === "date") parts.push("Format: DD-MM-YYYY");
  if (q.type === "compensation") parts.push("Amount in rupees per year.");
  if (q.type === "link" && v.domainHint) parts.push(`A link on ${v.domainHint}.`);
  if (q.type === "linear_scale") {
    const max = v.scaleMax ?? 5;
    if (v.minLabel) parts.push(`1 = ${v.minLabel}`);
    if (v.maxLabel) parts.push(`${max} = ${v.maxLabel}`);
  }
  return parts.length > 0 ? parts.join("\n") : undefined;
}

/** One question: frame (label, help, errors) plus the control that fits its type. */
export function QuestionField(props: QuestionFieldProps) {
  const { q, id, value, errors, mode, disabled, locked, hideSensitive, onChange, onBlur } = props;

  if (mode === "readonly") {
    return (
      <div className="flex flex-col gap-0.5">
        <dt className="text-sm font-medium text-ink-2 whitespace-pre-line">{q.label}</dt>
        <dd className="m-0 text-ink-1">
          <ReadonlyValue
            q={q}
            value={value}
            hideSensitive={hideSensitive && isSensitive(q)}
            fileViewer={props.fileViewer}
          />
        </dd>
      </div>
    );
  }

  const declaration = q.system === "declaration";
  const kind = declaration ? "inline" : GROUP_TYPES.has(q.type) ? "group" : "field";
  const readOnly = locked;
  const lockedHint = locked
    ? q.system === "email"
      ? "This is the email address you verified."
      : mode === "checklist"
        ? "This document is verified and cannot be replaced."
        : "This answer cannot be changed."
    : undefined;

  return (
    <Frame
      id={id}
      label={q.label}
      required={q.required}
      help={helpText(q)}
      errors={errors}
      kind={kind}
      lockedHint={lockedHint}
      note={props.note}
    >
      {(a11y) => {
        const cp: ControlProps = {
          q,
          a11y,
          value,
          onChange,
          onBlur,
          disabled,
          readOnly,
          update: props.update,
          mode,
          uploader: props.uploader,
          fileViewer: props.fileViewer,
        };
        if (declaration) return <DeclarationControl {...cp} />;
        switch (q.type) {
          case "short_text":
          case "paragraph":
          case "number":
          case "link":
            return <TextControl {...cp} />;
          case "date":
            return <DateControl {...cp} />;
          case "compensation":
            return <MoneyControl {...cp} />;
          case "dropdown":
            return <DropdownControl {...cp} />;
          case "multiple_choice":
            return <MultipleChoiceControl {...cp} />;
          case "checkboxes":
            return <CheckboxesControl {...cp} />;
          case "yes_no":
            return <YesNoControl {...cp} />;
          case "linear_scale":
            return <ScaleControl {...cp} />;
          case "file":
            return <FileControl {...cp} />;
          case "education":
            return <EducationControl {...cp} />;
          case "experience":
            return <ExperienceControl {...cp} />;
          default:
            return null;
        }
      }}
    </Frame>
  );
}
