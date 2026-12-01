import { createContext, useContext, type ReactNode } from "react";
import { registry as defaultRegistry, type Registry } from "./registry";

const RegistryContext = createContext<Registry>(defaultRegistry);

/** The menu, routes and commands the layouts read. Tests provide a fake registry; the app uses the real one. */
export function RegistryProvider({ value, children }: { value: Registry; children: ReactNode }) {
  return <RegistryContext.Provider value={value}>{children}</RegistryContext.Provider>;
}

export function useRegistry(): Registry {
  return useContext(RegistryContext);
}
