import { JOB_LINK_PATTERN } from "./sanitize";

export type LinkResult = { href: string; error?: never } | { error: string; href?: never };

const EMAIL = /^[^\s@<>"']+@[^\s@<>"']+\.[A-Za-z]{2,}$/;
const BARE_DOMAIN = /^(?:[A-Za-z0-9-]+\.)+[A-Za-z]{2,}(?:[/?#]\S*)?$/;
const OTHER_SCHEME = /^[A-Za-z][A-Za-z0-9+.-]*:/;
// eslint-disable-next-line no-control-regex -- control characters are exactly what is refused
const BAD_CHARS = /[\s\u0000-\u001f\u007f-\u009f]/;

const WRONG_KIND =
  "Only web addresses (https:// or http://) and email addresses (mailto:) can be linked.";

/**
 * What the link dialog stores for what the user typed, or why it cannot. Only http, https and
 * mailto addresses pass (the server's allow-list); a bare `example.com` becomes https and a bare
 * email address becomes mailto. `javascript:`, `data:` and the rest are refused with a sentence.
 */
export function linkAddress(raw: string): LinkResult {
  const text = raw.trim();
  if (text === "") return { error: "Enter an address." };
  if (BAD_CHARS.test(text)) return { error: "Remove spaces and line breaks from the address." };
  let candidate = text;
  if (!OTHER_SCHEME.test(text)) {
    if (EMAIL.test(text)) candidate = `mailto:${text}`;
    else if (BARE_DOMAIN.test(text)) candidate = `https://${text}`;
    else return { error: "Enter a web address such as https://example.com or an email address." };
  }
  if (!JOB_LINK_PATTERN.test(candidate)) return { error: WRONG_KIND };
  if (candidate.toLowerCase().startsWith("mailto:")) {
    return EMAIL.test(candidate.slice(7).split("?")[0] ?? "")
      ? { href: candidate }
      : { error: "Enter a valid email address." };
  }
  try {
    const url = new URL(candidate);
    if (!url.hostname) return { error: "Enter a web address such as https://example.com." };
  } catch {
    return { error: "Enter a web address such as https://example.com." };
  }
  return { href: candidate };
}
