// Small shared state between the serial flow specs (ids of the requisition, job, applicant and offer
// the UI created). Stored in support/.cache (git-ignored), never printed. Each spec reads what the
// earlier steps wrote; a missing key means the earlier spec did not run, and the test fails clearly.
import { existsSync, mkdirSync, readFileSync, writeFileSync } from "node:fs";
import { dirname } from "node:path";
import { fileURLToPath } from "node:url";

const stateFile = fileURLToPath(new URL("./.cache/vdtc-state.json", import.meta.url));

export type FlowState = Record<string, string | number | boolean>;

export function readState(): FlowState {
  if (!existsSync(stateFile)) return {};
  return JSON.parse(readFileSync(stateFile, "utf8")) as FlowState;
}

export function saveState(patch: FlowState): void {
  mkdirSync(dirname(stateFile), { recursive: true });
  const next = { ...readState(), ...patch };
  writeFileSync(stateFile, `${JSON.stringify(next, null, 2)}\n`, { encoding: "utf8", mode: 0o600 });
}

/** Returns a state value or throws, naming the spec that should have written it. */
export function requireState(key: string): string {
  const value = readState()[key];
  if (value === undefined || value === "") {
    throw new Error(`Flow state "${key}" is missing: run the earlier VDTC spec first.`);
  }
  return String(value);
}
