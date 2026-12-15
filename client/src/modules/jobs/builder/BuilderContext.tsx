import { createContext, useContext, useEffect, type ReactNode } from "react";
import type { ExperienceValue } from "@/api/hooks/jobs";

/** What the candidate preview shows of tab 1 while it is still being typed (not yet saved). */
export interface PreviewDraft {
  title: string;
  locations: string[];
  employmentType: string;
  expMin: ExperienceValue | null;
  expMax: ExperienceValue | null;
  openings: number | null;
  salaryMin: number | null;
  salaryMax: number | null;
  showSalary: boolean;
  description: string;
  responsibilities: string;
  requirements: string;
  skills: string[];
  closingDate: string;
}

export interface SectionStatus {
  saving: boolean;
  /** A short message when the last save failed. */
  error: string | null;
  dirty: boolean;
}

export interface BuilderContextValue {
  setDraft(draft: PreviewDraft | null): void;
  reportStatus(sectionId: string, status: SectionStatus | null): void;
  /** Ask the builder to re-read the post (after a stale write, say). */
  reloadJob(): void;
  /**
   * A section that can store its blocking edits registers how (null to withdraw). The leave-tab prompt
   * then offers "Save" and runs this; it resolves true only when everything was saved.
   */
  registerBlockingSave(sectionId: string, save: (() => Promise<boolean>) | null): void;
}

const noop: BuilderContextValue = {
  setDraft: () => undefined,
  reportStatus: () => undefined,
  reloadJob: () => undefined,
  registerBlockingSave: () => undefined,
};

const Ctx = createContext<BuilderContextValue>(noop);

export function BuilderProvider({
  value,
  children,
}: {
  value: BuilderContextValue;
  children: ReactNode;
}) {
  return <Ctx.Provider value={value}>{children}</Ctx.Provider>;
}

/** For U12's own sections. Outside the builder (tests) every call is a no-op. */
export function useBuilder(): BuilderContextValue {
  return useContext(Ctx);
}

/** Report a section's save state to the autosave indicator; cleared when the section unmounts. */
export function useReportStatus(sectionId: string, status: SectionStatus): void {
  const { reportStatus } = useBuilder();
  const { saving, error, dirty } = status;
  useEffect(() => {
    reportStatus(sectionId, { saving, error, dirty });
  }, [reportStatus, sectionId, saving, error, dirty]);
  useEffect(() => () => reportStatus(sectionId, null), [reportStatus, sectionId]);
}
