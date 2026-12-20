export type QuestionType = "short_text" | "paragraph" | "multiple_choice" | "checkboxes" | "dropdown"
  | "yes_no" | "number" | "date" | "linear_scale" | "file" | "link" | "education" | "experience" | "compensation";
export type SystemField = "full_name" | "email" | "phone" | "resume" | "declaration";
export type FileKind = "pdf" | "jpg" | "png" | "docx" | "xlsx";
export type PiiClass = "none" | "pii" | "sensitive_pii";
export type ConditionOp = "equals" | "not_equals" | "in" | "not_in" | "contains" | "gt" | "gte" | "lt" | "lte" | "is_answered" | "is_empty";
export interface Condition { questionId: string; op: ConditionOp; value?: string | number | boolean | string[] }
export interface ConditionGroup { all: Condition[] }                 // AND only (F10, AS-12)
export interface KnockoutRule { op: ConditionOp; value?: Condition["value"]; label: string } // flag only (F11)
export interface Option { id: string; label: string }
/**
 * Bookmark of the master list a choice question was filled from (U55). The options themselves are copied
 * into the question, so the public form never reads masters; `id` is the answer list's id, or the
 * nil UUID for "qualifications" (this company's own list; AS-279). The server drops it from the public form payload.
 */
export interface OptionSource { type: "qualifications" | "answerList"; id: string; name: string }
export interface Validation {
  minLength?: number; maxLength?: number; pattern?: string; patternMessage?: string; format?: "email" | "url" | "number";
  minSelected?: number; maxSelected?: number; min?: number; max?: number; decimals?: number;
  minDate?: string; maxDate?: string; scaleMax?: 5 | 10; minLabel?: string; maxLabel?: string;
  accept?: FileKind[]; maxSizeMb?: number; maxFiles?: number; domainHint?: string; minRows?: number; mustBeTrue?: boolean;
}
export interface Question {
  id: string; type: QuestionType; label: string; help?: string; required: boolean;
  system?: SystemField; locked?: boolean; options?: Option[]; allowOther?: boolean;
  optionSource?: OptionSource; degreeSuggestions?: string[];
  validation?: Validation; conditions?: ConditionGroup | null; knockout?: KnockoutRule | null; pii: PiiClass;
}
export interface Section { id: string; title: string; description?: string; conditions?: ConditionGroup | null; items: Question[] }
export interface FormSchema { schemaVersion: 1; kind: "application" | "checklist";
  settings: { layout: "single" | "stepper" }; sections: Section[] }

export type FileRef = { uploadId?: string; documentId?: string; filename: string; sizeBytes: number };
export type AnswerValue = string | number | boolean | string[] | { optionId: string; other?: string }
  | FileRef[] | { amount: number }
  | { degree: string; institute: string; year: number; score: string }[]
  | { company: string; role: string; from: string; to: string | null; current: boolean }[];
export type AnswerMap = Record<string, AnswerValue>;
