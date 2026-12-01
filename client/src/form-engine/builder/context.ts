import { createContext, useContext } from "react";
import type { FormKind } from "./rules";

export interface BuilderUi {
  kind: FormKind;
  readOnly: boolean;
  /** Politely announce a change to assistive technology (live region). */
  announce: (text: string) => void;
}

export const BuilderUiContext = createContext<BuilderUi | null>(null);

export function useBuilderUi(): BuilderUi {
  const ui = useContext(BuilderUiContext);
  if (!ui) throw new Error("useBuilderUi() needs a <FormBuilder> above it");
  return ui;
}
