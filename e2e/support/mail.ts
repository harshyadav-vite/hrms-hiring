// Reads the stub mail transport (MAIL_TRANSPORT=file): one .eml per message in MAIL_FILE_DIR.
// In dev every message is redirected to DEV_MAIL_REDIRECT_TO (J03); the address the app meant is in
// X-HRMS-Original-To, so matching checks both headers.
import { readdirSync, readFileSync, statSync } from "node:fs";
import { join } from "node:path";
import { env } from "./env";

export interface MailMessage {
  readonly file: string;
  readonly receivedAt: number;
  readonly subject: string;
  readonly to: string;
  readonly originalTo: string;
  readonly text: string;
  readonly html: string;
}

function unfold(header: string): string {
  return header.replace(/\r?\n[ \t]+/g, " ");
}

function headerOf(block: string, name: string): string {
  const pattern = new RegExp(`^${name}:\\s*(.*)$`, "im");
  const match = pattern.exec(unfold(block));
  return match?.[1]?.trim() ?? "";
}

function decodeBody(body: string, encoding: string): string {
  const kind = encoding.trim().toLowerCase();
  if (kind === "base64") return Buffer.from(body.replace(/\s+/g, ""), "base64").toString("utf8");
  if (kind === "quoted-printable") {
    const text = body.replace(/=\r?\n/g, "");
    const bytes: number[] = [];
    for (let i = 0; i < text.length; i++) {
      const hex = text.slice(i + 1, i + 3);
      if (text[i] === "=" && /^[0-9A-Fa-f]{2}$/.test(hex)) {
        bytes.push(parseInt(hex, 16));
        i += 2;
      } else {
        bytes.push(...Buffer.from(text[i] ?? "", "utf8"));
      }
    }
    return Buffer.from(bytes).toString("utf8");
  }
  return body;
}

/** Splits a multipart body into parts and returns the decoded text/plain and text/html bodies. */
function collectBodies(raw: string): { text: string; html: string } {
  const split = (block: string): { headers: string; body: string } => {
    const at = block.search(/\r?\n\r?\n/);
    if (at < 0) return { headers: block, body: "" };
    return { headers: block.slice(0, at), body: block.slice(at).replace(/^\r?\n\r?\n/, "") };
  };
  const top = split(raw);
  const contentType = headerOf(top.headers, "Content-Type");
  const boundary = /boundary="?([^";]+)"?/i.exec(contentType)?.[1];
  const found = { text: "", html: "" };

  const visit = (block: string): void => {
    const part = split(block);
    const type = headerOf(part.headers, "Content-Type").toLowerCase();
    const encoding = headerOf(part.headers, "Content-Transfer-Encoding");
    const partBoundary = /boundary="?([^";]+)"?/i.exec(type)?.[1];
    if (partBoundary) {
      for (const child of part.body.split(`--${partBoundary}`).slice(1)) {
        if (child.startsWith("--")) continue;
        visit(child.replace(/^\r?\n/, ""));
      }
      return;
    }
    if (type.startsWith("text/plain") && !found.text) found.text = decodeBody(part.body, encoding);
    if (type.startsWith("text/html") && !found.html) found.html = decodeBody(part.body, encoding);
  };

  if (boundary) {
    for (const child of top.body.split(`--${boundary}`).slice(1)) {
      if (child.startsWith("--")) continue;
      visit(child.replace(/^\r?\n/, ""));
    }
  } else {
    const encoding = headerOf(top.headers, "Content-Transfer-Encoding");
    const body = decodeBody(top.body, encoding);
    if (/text\/html/i.test(contentType)) found.html = body;
    else found.text = body;
  }
  return found;
}

/** Parses one .eml file's text. Exported so the parser is unit-tested without a mail folder. */
export function parseEml(file: string, raw: string, receivedAt: number): MailMessage {
  const at = raw.search(/\r?\n\r?\n/);
  const headers = at < 0 ? raw : raw.slice(0, at);
  const bodies = collectBodies(raw);
  return {
    file,
    receivedAt,
    subject: headerOf(headers, "Subject"),
    to: headerOf(headers, "To"),
    originalTo: headerOf(headers, "X-HRMS-Original-To"),
    text: bodies.text,
    html: bodies.html,
  };
}

function parse(file: string, path: string): MailMessage {
  return parseEml(file, readFileSync(path, "utf8"), statSync(path).mtimeMs);
}

/** Every message in the mail folder, newest first. */
export function listMail(): MailMessage[] {
  if (!env.mailDir) throw new Error("MAIL_FILE_DIR is not set in the worktree .env (MAIL_TRANSPORT=file).");
  let names: string[];
  try {
    names = readdirSync(env.mailDir).filter((name) => name.endsWith(".eml"));
  } catch {
    return [];
  }
  return names
    .map((name) => parse(name, join(env.mailDir as string, name)))
    .sort((a, b) => b.receivedAt - a.receivedAt);
}

export interface MailQuery {
  /** Address the app sent to (matched against To and X-HRMS-Original-To, case-insensitive). */
  readonly to: string;
  /** Subject text the email type always carries (e.g. "verification code"). */
  readonly subjectIncludes: string;
  /** Only messages written at or after this time (ms since epoch). Use Date.now() before the action. */
  readonly sinceMs?: number;
}

/**
 * The newest message matching the query. Polls for up to `timeoutMs` because the send runs on the
 * Celery worker, a few hundred milliseconds after the click.
 */
export async function latestMail(query: MailQuery, timeoutMs = 20_000): Promise<MailMessage> {
  const target = query.to.toLowerCase();
  const started = Date.now();
  for (;;) {
    const hit = listMail().find(
      (m) =>
        (m.to.toLowerCase().includes(target) || m.originalTo.toLowerCase().includes(target)) &&
        m.subject.toLowerCase().includes(query.subjectIncludes.toLowerCase()) &&
        (query.sinceMs === undefined || m.receivedAt >= query.sinceMs - 1000),
    );
    if (hit) return hit;
    if (Date.now() - started > timeoutMs) {
      throw new Error(`No mail to ${query.to} with subject containing "${query.subjectIncludes}" in ${timeoutMs} ms`);
    }
    await new Promise((resolve) => setTimeout(resolve, 500));
  }
}

/** The 6-digit verification code from an OTP email (the code is never in the subject line). */
export function otpFrom(message: MailMessage): string {
  const body = message.text || message.html.replace(/<[^>]+>/g, " ");
  // The plain-text part can run the code into the next word ("is:966144It works"): no word boundary there.
  const match = /(?<!\d)(\d{6})(?!\d)/.exec(body);
  if (!match?.[1]) throw new Error("No 6-digit code found in the email");
  return match[1];
}

/** The candidate status-page link (/status/<token>) from an email body, as a path. */
export function statusPathFrom(message: MailMessage): string {
  // The HTML part has the exact link in its href; the plain-text part can run the token into the next word.
  const href = /href="[^"]*(\/status\/[A-Za-z0-9_-]+)"/.exec(message.html);
  if (href?.[1]) return href[1];
  const body = `${message.text}\n${message.html}`;
  const match = /(\/status\/[A-Za-z0-9_\-.]+)/.exec(body);
  if (!match?.[1]) throw new Error("No status link found in the email");
  return match[1];
}
