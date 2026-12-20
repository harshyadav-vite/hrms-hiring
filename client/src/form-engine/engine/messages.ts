import type { AnswerCode, SchemaCode } from "./constants";

/** Code to English text. Twin of messages.py (the engine itself only produces codes). */
export const ANSWER_MESSAGES: Record<AnswerCode, string> = {
  required: "This field is required.",
  min_length: "This answer is too short.",
  max_length: "This answer is too long.",
  pattern: "This answer is not in the expected format.",
  email: "Enter a valid email address.",
  url: "Enter a valid web address starting with http:// or https://.",
  number: "Enter a number.",
  min: "This number is too small.",
  max: "This number is too large.",
  decimals: "Too many decimal places.",
  min_selected: "Select more options.",
  max_selected: "Select fewer options.",
  min_date: "This date is too early.",
  max_date: "This date is too late.",
  file_type: "This file type is not allowed.",
  file_size: "This file is too large.",
  max_files: "Too many files.",
  min_rows: "Add more entries.",
  must_be_true: "You must tick this box to continue.",
  invalid_option: "Choose one of the listed options.",
  invalid: "This answer is not valid.",
};

export const SCHEMA_MESSAGES: Record<SchemaCode, string> = {
  schema_version: "schemaVersion must be 1.",
  kind_mismatch: "The schema kind does not match where it is used.",
  structure: "The schema is malformed.",
  bad_id: "Ids are lower-case letters and digits, 6 to 24 characters, starting s, q or o.",
  duplicate_id: "This id is used more than once.",
  default_block_missing: "The default block must be the first section.",
  default_block_invalid: "The default block cannot be changed.",
  system_misplaced: "System questions belong only in the default block.",
  forbidden_type: "This question type is not allowed here.",
  file_limit: "File limits are out of range (size 1 to 10 MB, 1 to 10 files).",
  compensation_pii: "Compensation questions must be sensitive_pii.",
  condition_ref: "A condition can only refer to an earlier question.",
  condition_value: "The condition operator and value do not fit.",
  knockout_invalid: "This knockout rule is not allowed.",
  options_required: "Add at least one option.",
  validation_invalid: "A validation setting is not valid.",
  invalid_pattern: "The pattern is not allowed.",
  option_source: "The list this question was filled from is not valid.",
  schema_too_large: "The form is too large (50 sections, 200 questions, 100 options in one).",
  text_too_long: "A label, title or help text is too long.",
};

export function answerMessage(code: string): string {
  return (ANSWER_MESSAGES as Record<string, string>)[code] ?? ANSWER_MESSAGES.invalid;
}

/** {questionId: [codes]} to {questionId: [English messages]} (the same shape as API fieldErrors). */
export function errorMessages(errors: Record<string, string[]>): Record<string, string[]> {
  return Object.fromEntries(
    Object.entries(errors).map(([qid, codes]) => [qid, codes.map(answerMessage)]),
  );
}
