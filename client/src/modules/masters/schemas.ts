import { z } from "zod";
import type { MasterFieldConfig, MasterKindConfig } from "@/api/hooks/masters";

/** Same rule as the server (apps.masters.kinds.CODE_PATTERN); the server stays the authority. */
export const CODE_PATTERN = /^[A-Z][A-Z0-9]{1,15}$/;
const CODE_MESSAGE = "Use 2 to 16 letters or digits, starting with a letter (for example AUD)";

/** Every form field as text; numbers are parsed on submit. Unused keys stay empty. */
export interface MasterFormValues {
  text: string;
  code: string;
  address: string;
  title: string;
  description: string;
  category: string;
  position: string;
}

export const EMPTY_FORM_VALUES: MasterFormValues = {
  text: "",
  code: "",
  address: "",
  title: "",
  description: "",
  category: "",
  position: "",
};

/** Same limits as the server (apps.masters.kinds Kind.label_max). */
export function labelMaxLength(config: MasterKindConfig): number {
  return config.labelMax;
}

function fieldSchema(f: MasterFieldConfig): z.ZodType<string> {
  const lower = f.label.toLowerCase();
  if (f.type === "int") {
    return z
      .string()
      .trim()
      .refine((v) => v === "" || /^\d+$/.test(v), "Enter a whole number")
      .refine((v) => v === "" || Number(v) <= f.max, `Use a number from 0 to ${f.max}`);
  }
  if (f.type === "choice") {
    const allowed = new Set((f.options ?? []).map((o) => o.value));
    return z
      .string()
      .trim()
      .refine((v) => !f.required || v !== "", `Choose ${lower}`)
      .refine((v) => v === "" || allowed.has(v), "Choose one of the listed values");
  }
  return z
    .string()
    .trim()
    .refine((v) => !f.required || v !== "", `Enter the ${lower}`)
    .refine((v) => v.length <= f.max, `Use ${f.max} characters or fewer`);
}

export function masterSchema(config: MasterKindConfig) {
  const max = labelMaxLength(config);
  const shape: Record<string, z.ZodType<string>> = {
    text: z
      .string()
      .trim()
      .min(1, `Enter the ${config.labelHeader.toLowerCase()}`)
      .max(max, `Use ${max} characters or fewer`),
    code: config.hasCode
      ? z
          .string()
          .trim()
          .transform((v) => v.toUpperCase())
          .refine((v) => (config.codeRequired ? v !== "" : true), "Enter the code")
          .refine((v) => v === "" || CODE_PATTERN.test(v), CODE_MESSAGE)
      : z.string(),
    address: z.string(),
    title: z.string(),
    description: z.string(),
    category: z.string(),
    position: z.string(),
  };
  for (const f of config.fields) shape[f.key] = fieldSchema(f);
  return z.object(shape) as unknown as z.ZodType<MasterFormValues, MasterFormValues>;
}
