import { api } from "@/api/client";
import { useIdempotentMutation } from "@/api/errors";
import type { AnswerMap, FileRef } from "@/form-engine";

// Public apply API (U20). No sign-in: every call carries the apply token from the email step
// (`X-Apply-Token`, this verified email for this job). The token lives in memory only.

const APPLY_TOKEN_HEADER = "X-Apply-Token";

export interface SubmitVars {
  /** The signed form token that came with the job (G07: the server refuses it under 8 seconds). */
  formToken: string;
  answers: AnswerMap;
  /** Honeypot: a person never fills it. */
  website: string;
  whatsappOptIn: boolean;
}

/** The submit answer carries no status link: it goes by email (AS-195). */
export interface ApplyResult {
  number: string;
  confirmationMessage: string;
}

interface UploadResult {
  uploadId: string;
  filename: string;
  sizeBytes: number;
}

/** Upload a picked file at once. The server checks type and size again and reads them from the stored file. */
export async function uploadApplyFile(
  jobId: string,
  applyToken: string,
  questionId: string,
  file: File,
): Promise<FileRef> {
  const body = new FormData();
  body.append("file", file);
  body.append("questionId", questionId);
  const res = await api.post<UploadResult>(
    `/public/jobs/${encodeURIComponent(jobId)}/uploads`,
    body,
    {
      headers: { [APPLY_TOKEN_HEADER]: applyToken },
    },
  );
  return {
    uploadId: res.data.uploadId,
    filename: res.data.filename,
    sizeBytes: res.data.sizeBytes,
  };
}

/** One Idempotency-Key per submit intent: pressing Submit again after an unknown outcome replays. */
export function useSubmitApplication(jobId: string, applyToken: string) {
  return useIdempotentMutation<SubmitVars, ApplyResult>({
    mutationFn: async (vars, ctx) =>
      (
        await api.post<ApplyResult>(`/public/jobs/${encodeURIComponent(jobId)}/apply`, vars, {
          idempotencyKey: ctx.idempotencyKey,
          headers: { [APPLY_TOKEN_HEADER]: applyToken },
        })
      ).data,
  });
}
