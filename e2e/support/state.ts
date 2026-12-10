// Small shared state between the serial flow specs (ids of the requisition, job, applicant and offer
// the UI created). Stored in support/.cache (git-ignored), never printed. Each spec reads what the
// earlier steps wrote; a missing key means the earlier spec did not run, and the test fails clearly.
import { existsSync, mkdirSync, readFileSync, writeFileSync } from "node:fs";
import { dirname } from "node:path";
import { fileURLToPath } from "node:url";

const cacheDir = fileURLToPath(new URL("./.cache/", import.meta.url));

/** The VDTC flow keeps its state in vdtc-state.json; another company's flow uses its own file. */
function stateFileFor(namespace: string): string {
  return `${cacheDir}${namespace}-state.json`;
}

export type FlowState = Record<string, string | number | boolean>;

function read(namespace: string): FlowState {
  const file = stateFileFor(namespace);
  if (!existsSync(file)) return {};
  return JSON.parse(readFileSync(file, "utf8")) as FlowState;
}

function save(namespace: string, patch: FlowState): void {
  mkdirSync(dirname(stateFileFor(namespace)), { recursive: true });
  const next = { ...read(namespace), ...patch };
  writeFileSync(stateFileFor(namespace), `${JSON.stringify(next, null, 2)}\n`, { encoding: "utf8", mode: 0o600 });
}

function require(namespace: string, key: string): string {
  const value = read(namespace)[key];
  if (value === undefined || value === "") {
    throw new Error(`Flow state "${key}" is missing: run the earlier ${namespace.toUpperCase()} spec first.`);
  }
  return String(value);
}

/** State helpers bound to one company's flow ("vdtc" or "vite"). */
export interface FlowStateApi {
  readonly namespace: string;
  readState(): FlowState;
  saveState(patch: FlowState): void;
  requireState(key: string): string;
}

export function stateFor(namespace: string): FlowStateApi {
  return {
    namespace,
    readState: () => read(namespace),
    saveState: (patch) => save(namespace, patch),
    requireState: (key) => require(namespace, key),
  };
}

const vdtc = stateFor("vdtc");
export const readState = vdtc.readState;
export const saveState = vdtc.saveState;
export const requireState = vdtc.requireState;
