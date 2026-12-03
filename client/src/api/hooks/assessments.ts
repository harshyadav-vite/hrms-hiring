import { useQuery, useQueryClient } from "@tanstack/react-query";
import { api, cpath } from "@/api/client";
import { useIdempotentMutation } from "@/api/errors";

// Test set API (U14), staff only. The test set is never shown to candidates and no public
// endpoint exists. Query keys: ["assessments", company, "job", jobId].

export interface TestSetFile {
  id: string;
  label: string;
  kind: "paper" | "answer_key";
  documentId: string;
  fileName: string;
  sizeBytes: number;
  uploadedAt: string;
}

export interface TestSetVersion {
  versionNo: number;
  maxMarks: number | null;
  passMarks: number | null;
  createdAt: string;
}

export interface TestSet {
  exists: boolean;
  id: string | null;
  jobId: string;
  versionNo: number;
  maxMarks: number | null;
  passMarks: number | null;
  instructions: string;
  /** Marks were entered against this version: a change makes the next version. */
  scored: boolean;
  papers: TestSetFile[];
  /** Absent unless the viewer holds `assessments.answer_key.view`. */
  answerKey?: TestSetFile | null;
  updatedAt: string | null;
  versions: TestSetVersion[];
  canManage: boolean;
  canViewAnswerKey: boolean;
  /** Present on the answer of a change. */
  versioned?: boolean;
  fileId?: string;
}

export interface TestSetInput {
  maxMarks: number | string | null;
  passMarks: number | string | null;
  instructions: string;
  expectedUpdatedAt?: string | null;
}

export const assessmentKeys = {
  job: (company: string, jobId: string) => ["assessments", company, "job", jobId] as const,
};

const base = (company: string, jobId: string) => cpath(company, `/jobs/${jobId}/assessment`);

export function useTestSet(company: string, jobId: string) {
  return useQuery({
    queryKey: assessmentKeys.job(company, jobId),
    queryFn: async ({ signal }) => (await api.get<TestSet>(base(company, jobId), { signal })).data,
  });
}

export function useSaveTestSet(company: string, jobId: string) {
  const qc = useQueryClient();
  return useIdempotentMutation<TestSetInput, TestSet>({
    mutationFn: async (input, ctx) =>
      (await api.put<TestSet>(base(company, jobId), input, { idempotencyKey: ctx.idempotencyKey }))
        .data,
    onSuccess: (data) => qc.setQueryData(assessmentKeys.job(company, jobId), data),
  });
}

export interface PaperUpload {
  file: File;
  label: string;
  kind: "paper" | "answer_key";
}

export function useUploadTestSetFile(company: string, jobId: string) {
  const qc = useQueryClient();
  return useIdempotentMutation<PaperUpload, TestSet>({
    mutationFn: async ({ file, label, kind }, ctx) => {
      const body = new FormData();
      body.append("file", file);
      body.append("label", label);
      body.append("kind", kind);
      return (
        await api.post<TestSet>(`${base(company, jobId)}/files`, body, {
          idempotencyKey: ctx.idempotencyKey,
        })
      ).data;
    },
    onSuccess: (data) => qc.setQueryData(assessmentKeys.job(company, jobId), data),
  });
}

export function useRemoveTestSetFile(company: string, jobId: string) {
  const qc = useQueryClient();
  return useIdempotentMutation<string, TestSet>({
    mutationFn: async (fileId, ctx) =>
      (
        await api.delete<TestSet>(`${base(company, jobId)}/files/${fileId}`, {
          idempotencyKey: ctx.idempotencyKey,
        })
      ).data,
    onSuccess: (data) => qc.setQueryData(assessmentKeys.job(company, jobId), data),
  });
}
