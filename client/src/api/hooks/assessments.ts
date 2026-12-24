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

export function useTestSet(company: string, jobId: string, enabled = true) {
  return useQuery({
    queryKey: assessmentKeys.job(company, jobId),
    enabled,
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

// --- Test scores (U26) --------------------------------------------------------------------------
// Staff only; the score is never shown to candidates. Query keys (AS-43):
// ["assessments", company, "score", applicationId] and ["assessments", company, "grid", batchId].

/** One entered result as the team sees it (marks are JSON numbers with at most one decimal). */
export interface ScoreResult {
  id: string;
  attended: boolean;
  marks: number | null;
  maxMarks: number;
  passMarks: number | null;
  setLabel: string;
  remark: string;
  enteredBy: string;
  enteredAt: string;
  /** The test-set version the candidate was scored against. */
  version: number;
  correctionReason: string;
  /** Rows in the candidate's chain (1 = first entry): send it back as `expectedRevision`. */
  revision: number;
  isCurrent?: boolean;
}

export interface ScoreTab {
  hasTestSet: boolean;
  maxMarks: number | null;
  passMarks: number | null;
  versionNo: number | null;
  setLabels: string[];
  result: ScoreResult | null;
  /** Newest first. */
  history: ScoreResult[];
  canScore: boolean;
  corrected?: boolean;
}

export interface ScoreInput {
  attended: boolean;
  marks: number | string | null;
  setLabel: string;
  remark: string;
  correctionReason?: string;
  expectedRevision?: number | null;
}

export interface ScoreGridRow {
  applicationId: string;
  number: string;
  candidateName: string;
  startsAt: string | null;
  attendance: "present" | "absent" | null;
  result: ScoreResult | null;
}

export interface ScoreGrid {
  batch: {
    id: string;
    jobId: string;
    jobTitle: string;
    roundNo: number;
    roundName: string;
    date: string;
  };
  hasTestSet: boolean;
  maxMarks: number | null;
  passMarks: number | null;
  versionNo: number | null;
  setLabels: string[];
  canScore: boolean;
  rows: ScoreGridRow[];
}

export interface ScoreGridRowInput extends ScoreInput {
  applicationId: string;
}

export interface ScoreRowResult {
  id: string;
  ok: boolean;
  code?: string;
  detail?: string;
  fieldErrors?: Record<string, string[]>;
}

export interface ScoreGridResult {
  succeeded: number;
  failed: number;
  results: ScoreRowResult[];
}

export const scoreKeys = {
  application: (company: string, applicationId: string) =>
    ["assessments", company, "score", applicationId] as const,
  grid: (company: string, batchId: string) => ["assessments", company, "grid", batchId] as const,
};

const scoreUrl = (company: string, applicationId: string) =>
  cpath(company, `/applications/${applicationId}/assessment-result`);
const gridUrl = (company: string, batchId: string) =>
  cpath(company, `/interview-batches/${batchId}/assessment-results`);

function useInvalidateScores(company: string) {
  const qc = useQueryClient();
  return () => {
    void qc.invalidateQueries({ queryKey: ["assessments", company] });
    void qc.invalidateQueries({ queryKey: ["applications", company] });
    void qc.invalidateQueries({ queryKey: ["interviews", company] }); // the packet and the day sheet
    void qc.invalidateQueries({ queryKey: ["history", company] });
  };
}

/** The score, its pass mark and its history for one application (the `assessment` tab). */
export function useApplicationScore(company: string, applicationId: string) {
  return useQuery({
    queryKey: scoreKeys.application(company, applicationId),
    queryFn: async ({ signal }) =>
      (await api.get<ScoreTab>(scoreUrl(company, applicationId), { signal })).data,
  });
}

/** Enter the first score, or correct it (`correctionReason` required once a score exists). */
export function useRecordScore(company: string, applicationId: string) {
  const invalidate = useInvalidateScores(company);
  const qc = useQueryClient();
  return useIdempotentMutation<ScoreInput, ScoreTab>({
    mutationFn: async (input, ctx) =>
      (
        await api.post<ScoreTab>(scoreUrl(company, applicationId), input, {
          idempotencyKey: ctx.idempotencyKey,
        })
      ).data,
    onSuccess: (data) => {
      qc.setQueryData(scoreKeys.application(company, applicationId), data);
      invalidate();
    },
  });
}

/** The day sheet: a row per candidate in slot order. */
export function useScoreGrid(company: string, batchId: string) {
  return useQuery({
    queryKey: scoreKeys.grid(company, batchId),
    queryFn: async ({ signal }) =>
      (await api.get<ScoreGrid>(gridUrl(company, batchId), { signal })).data,
  });
}

/** Save the changed rows of the day sheet; the answer says, row by row, what was saved. */
export function useSaveScoreGrid(company: string, batchId: string) {
  const invalidate = useInvalidateScores(company);
  return useIdempotentMutation<ScoreGridRowInput[], ScoreGridResult>({
    mutationFn: async (rows, ctx) =>
      (
        await api.put<ScoreGridResult>(
          gridUrl(company, batchId),
          { rows },
          { idempotencyKey: ctx.idempotencyKey },
        )
      ).data,
    onSettled: invalidate,
  });
}
