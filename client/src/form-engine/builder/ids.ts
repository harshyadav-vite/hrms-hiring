// Ids follow CONTRACTS section 7: lower-case letters and digits only, prefix s / q / o, 6-24 characters, no
// underscores or capitals (the API casing layer would rewrite them).
export type IdPrefix = "s" | "q" | "o";

export const ID_PATTERN = /^[sqo][a-z0-9]{5,23}$/;

const ALPHABET = "abcdefghijklmnopqrstuvwxyz0123456789";
const BODY_LENGTH = 9;

function randomBody(): string {
  const bytes = new Uint8Array(BODY_LENGTH);
  globalThis.crypto.getRandomValues(bytes);
  let out = "";
  for (const b of bytes) out += ALPHABET[b % ALPHABET.length];
  return out;
}

/** A new id such as `q4k9x2m1a`. Callers that must avoid a clash pass the ids already in use. */
export function newId(prefix: IdPrefix, taken?: ReadonlySet<string>): string {
  for (;;) {
    const id = `${prefix}${randomBody()}`;
    if (!taken || !taken.has(id)) return id;
  }
}

export function isValidId(id: string): boolean {
  return ID_PATTERN.test(id);
}
