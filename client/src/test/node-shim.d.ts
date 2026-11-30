// The client tsconfig has no Node types; tests that read repo files declare the one call they use.
declare module "node:fs" {
  export function readFileSync(path: URL | string, encoding: "utf8"): string;
}
