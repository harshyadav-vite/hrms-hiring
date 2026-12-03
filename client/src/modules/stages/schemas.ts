import { z } from "zod";

/** Same limits as the server (apps.stages.services). The server stays the authority. */
export const STAGE_NAME_MAX = 120;
export const CANDIDATE_LABEL_MAX = 60;
export const TEMPLATE_NAME_MAX = 120;
export const DEFAULT_CANDIDATE_LABEL = "Under review";

export const stageSchema = z.object({
  name: z
    .string()
    .trim()
    .min(1, "Enter a name for the stage")
    .max(STAGE_NAME_MAX, `Use ${STAGE_NAME_MAX} characters or fewer`),
  candidateLabel: z
    .string()
    .trim()
    .min(1, "Enter what the candidate should see")
    .max(CANDIDATE_LABEL_MAX, `Use ${CANDIDATE_LABEL_MAX} characters or fewer`),
});
export type StageFormValues = z.infer<typeof stageSchema>;

export const templateNameSchema = z.object({
  name: z
    .string()
    .trim()
    .min(1, "Enter a name for the template")
    .max(TEMPLATE_NAME_MAX, `Use ${TEMPLATE_NAME_MAX} characters or fewer`),
});
export type TemplateNameValues = z.infer<typeof templateNameSchema>;
