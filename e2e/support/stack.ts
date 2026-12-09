// Stack check: the flows need the API (/readyz) and the Vite client. Fails with a clear message
// instead of letting the first click time out.
import { apiBase, env } from "./env";

export interface StackStatus {
  readonly apiUp: boolean;
  readonly clientUp: boolean;
  readonly detail: string;
}

async function answers(url: string): Promise<{ ok: boolean; status: number }> {
  try {
    const response = await fetch(url, { signal: AbortSignal.timeout(4000) });
    return { ok: response.ok, status: response.status };
  } catch {
    return { ok: false, status: 0 };
  }
}

export async function checkStack(): Promise<StackStatus> {
  const api = await answers(`${env.apiOrigin}/readyz`);
  const client = await answers(env.appOrigin);
  const detail = `API ${env.apiOrigin} (readyz ${api.status || "no answer"}), client ${env.appOrigin} (${client.status || "no answer"})`;
  return { apiUp: api.ok, clientUp: client.ok, detail };
}

/** Call from beforeAll in every flow spec. Throws with the start-up hint when the stack is down. */
export async function assertStackUp(): Promise<void> {
  const status = await checkStack();
  if (!status.apiUp || !status.clientUp) {
    throw new Error(
      `Dev stack is not up: ${status.detail}. Start it from the worktree with ` +
        "scripts\\dev-up.ps1 (redirect its output to a file) and export VITE_PORT / DJANGO_PORT.",
    );
  }
}

export { apiBase };
