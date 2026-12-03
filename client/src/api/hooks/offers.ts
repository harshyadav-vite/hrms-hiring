import { useQuery, useQueryClient } from "@tanstack/react-query";
import { api, cpath } from "@/api/client";
import { useIdempotentMutation } from "@/api/errors";
import type { ListResponse } from "@/shared/hooks/useListQuery";

// Offer letter templates API (U14), staff only. Lists follow AS-43: ["offer-templates", company, ...].
// There is no salary merge field and there never will be: pay is not in the letter (I04).

export interface TemplateVersion {
  id: string;
  version: number;
  isDraftSeed: boolean;
  salaryCheckPassed: boolean;
  createdAt: string;
}

export interface OfferTemplateRow {
  id: string;
  name: string;
  version: number;
  versionCount: number;
  isDraftSeed: boolean;
  salaryCheckPassed: boolean;
  mergeFields: string[];
  documentId: string;
  fileName: string;
  sizeBytes: number;
  createdAt: string;
  updatedAt: string;
  /** Only on the detail, upload and check answers. */
  versions?: TemplateVersion[];
}

export interface MergeFieldHelp {
  name: string;
  description: string;
}

export interface CheckResult {
  template: OfferTemplateRow;
  passed: boolean;
  unsafe: string | null;
  unknownFields: string[];
  /** The lines that mention pay (salary-word check, I04). */
  lines: string[];
  fields: string[];
}

export interface PreviewResult {
  templateId: string;
  documentId: string;
  fileName: string;
  pageCount: number;
}

export interface JobOfferTemplate {
  /** What was picked in tab 6. */
  template: OfferTemplateRow | null;
  /** What letters will use: the latest version of the same name that passed its checks. */
  effective: OfferTemplateRow | null;
}

export const offerKeys = {
  all: (company: string) => ["offer-templates", company] as const,
  fields: (company: string) => ["offer-templates", company, "fields"] as const,
  options: (company: string) => ["offer-templates", company, "options"] as const,
  job: (company: string, jobId: string) => ["offer-templates", company, "job", jobId] as const,
};

export function useMergeFields(company: string) {
  return useQuery({
    queryKey: offerKeys.fields(company),
    staleTime: 60 * 60 * 1000,
    queryFn: async () =>
      (await api.get<{ fields: MergeFieldHelp[] }>(cpath(company, "/offer-templates/fields"))).data
        .fields,
  });
}

/** The latest version of every template, for pickers. */
export function useOfferTemplateOptions(company: string, enabled = true) {
  return useQuery({
    queryKey: offerKeys.options(company),
    enabled,
    queryFn: async ({ signal }) =>
      (
        await api.get<ListResponse<OfferTemplateRow>>(cpath(company, "/offer-templates"), {
          params: { pageSize: "100", sort: "name" },
          signal,
        })
      ).data.results,
  });
}

export function useOfferTemplate(company: string, id: string | null) {
  return useQuery({
    queryKey: [...offerKeys.all(company), "detail", id] as const,
    enabled: id !== null,
    queryFn: async () =>
      (await api.get<OfferTemplateRow>(cpath(company, `/offer-templates/${id}`))).data,
  });
}

export interface TemplateUpload {
  file: File;
  name: string;
}

export function useUploadOfferTemplate(company: string) {
  const qc = useQueryClient();
  return useIdempotentMutation<TemplateUpload, OfferTemplateRow>({
    mutationFn: async ({ file, name }, ctx) => {
      const body = new FormData();
      body.append("file", file);
      if (name.trim()) body.append("name", name.trim());
      return (
        await api.post<OfferTemplateRow>(cpath(company, "/offer-templates"), body, {
          idempotencyKey: ctx.idempotencyKey,
        })
      ).data;
    },
    onSuccess: () => qc.invalidateQueries({ queryKey: offerKeys.all(company) }),
  });
}

export function useCheckOfferTemplate(company: string) {
  const qc = useQueryClient();
  return useIdempotentMutation<string, CheckResult>({
    mutationFn: async (id, ctx) =>
      (
        await api.post<CheckResult>(
          cpath(company, `/offer-templates/${id}/check`),
          {},
          { idempotencyKey: ctx.idempotencyKey },
        )
      ).data,
    onSuccess: () => qc.invalidateQueries({ queryKey: offerKeys.all(company) }),
  });
}

export function usePreviewOfferTemplate(company: string) {
  return useIdempotentMutation<string, PreviewResult>({
    mutationFn: async (id, ctx) =>
      (
        await api.post<PreviewResult>(
          cpath(company, `/offer-templates/${id}/preview`),
          {},
          // LibreOffice can take up to two minutes under load (the server stops it at 120 s).
          { idempotencyKey: ctx.idempotencyKey, timeout: 150_000 },
        )
      ).data,
  });
}

export function useJobOfferTemplate(company: string, jobId: string) {
  return useQuery({
    queryKey: offerKeys.job(company, jobId),
    queryFn: async ({ signal }) =>
      (
        await api.get<JobOfferTemplate>(cpath(company, `/jobs/${jobId}/offer-template`), {
          signal,
        })
      ).data,
  });
}

export function useSetJobOfferTemplate(company: string, jobId: string) {
  const qc = useQueryClient();
  return useIdempotentMutation<string | null, JobOfferTemplate>({
    mutationFn: async (templateId, ctx) =>
      (
        await api.put<JobOfferTemplate>(
          cpath(company, `/jobs/${jobId}/offer-template`),
          { templateId },
          { idempotencyKey: ctx.idempotencyKey },
        )
      ).data,
    onSuccess: (data) => {
      qc.setQueryData(offerKeys.job(company, jobId), data);
      void qc.invalidateQueries({ queryKey: ["jobs", company] });
    },
  });
}
