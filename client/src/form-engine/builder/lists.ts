// What the builder may know about the company's master lists (U55). The builder itself never talks to an
// API: the host (the job form tab) provides this through context; without a provider the "Fill from a list"
// button and the education suggestions are simply not offered.
import { createContext, useContext } from "react";
import type { OptionSource } from "../schema";
import type { ListItem } from "./optionSource";

export interface AnswerListChoice {
  id: string;
  name: string;
  itemCount: number;
}

export interface BuilderLists {
  /** Active answer lists for the menu (Qualifications is always offered first). */
  answerLists: { loading: boolean; failed: boolean; lists: AnswerListChoice[] };
  /** The current items of a list, fetched fresh (never from a stale cache): used by Fill and Refresh. */
  fetchItems(source: OptionSource): Promise<{ name: string; items: ListItem[] }>;
  /** Names of the active qualifications, for the education question's "Suggest degrees". */
  fetchQualificationNames(): Promise<string[]>;
}

export const BuilderListsContext = createContext<BuilderLists | null>(null);

/** The host's list access, or null when the builder runs without one (checklists, tests). */
export function useBuilderLists(): BuilderLists | null {
  return useContext(BuilderListsContext);
}
