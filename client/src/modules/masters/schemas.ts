import { z } from "zod";
import type { MasterKindConfig } from "@/api/hooks/masters";

/** Same rule as the server (apps.masters.kinds.CODE_PATTERN); the server stays the authority. */
export const CODE_PATTERN = /^[A-Z][A-Z0-9]{1,15}$/;
const CODE_MESSAGE = "Use 2 to 16 letters or digits, starting with a letter (for example AUD)";

export interface MasterFormValues {
  text: string;
  code: string;
}

/** Same limits as the server (apps.masters.services.LABEL_MAX). */
export function labelMaxLength(config: MasterKindConfig): number {
  return config.kind === "rejection-reasons" ? 200 : config.kind === "employment-types" ? 80 : 120;
}

export function masterSchema(config: MasterKindConfig) {
  const max = labelMaxLength(config);
  return z.object({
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
  });
}
