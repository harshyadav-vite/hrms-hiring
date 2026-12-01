// Form engine public API (CONTRACTS section 7). FormBuilder is exported by `./builder` (U08) and
// re-exported here by U13 once both units are merged.
export type * from "./schema";
export { cleanAnswers, validateAnswers, visibleQuestionIds } from "./engine/answers";
export { defaultApplicationSchema } from "./engine/defaults";
export { ANSWER_MESSAGES, answerMessage, errorMessages, SCHEMA_MESSAGES } from "./engine/messages";
export { knockoutFlags, visibility } from "./engine/logic";
export { normalizePhone } from "./engine/phone";
export { validateSchema, validateSchemaAs, type SchemaError } from "./engine/validateSchema";
export { buildZodSchema } from "./engine/zod";
export { ANSWER_CODES, SCHEMA_CODES, type AnswerCode, type SchemaCode } from "./engine/constants";
export {
  FormRenderer,
  type FormRendererHandle,
  type FormRendererProps,
} from "./render/FormRenderer";
