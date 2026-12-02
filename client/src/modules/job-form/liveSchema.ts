import { create } from "zustand";
import type { FormSchema } from "@/form-engine/schema";

// What the builder holds right now (before it is saved), per job and builder kind. The Preview that the
// job builder shows next to the tab reads it, so the preview follows every edit, not only saved ones.

interface LiveState {
  schemas: Record<string, FormSchema>;
  set: (key: string, schema: FormSchema) => void;
  clear: (key: string) => void;
}

export const useLiveSchemas = create<LiveState>((set) => ({
  schemas: {},
  set: (key, schema) => set((s) => ({ schemas: { ...s.schemas, [key]: schema } })),
  clear: (key) =>
    set((s) => {
      const rest = { ...s.schemas };
      delete rest[key];
      return { schemas: rest };
    }),
}));

export const liveKey = (kind: "application" | "checklist", jobId: string) => `${kind}:${jobId}`;
