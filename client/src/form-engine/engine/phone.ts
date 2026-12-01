import calling from "../../../../shared/form-engine-vectors/calling-codes.json";
import { stripText } from "./values";

/**
 * Phone normalisation to E.164 (D05: any country, +91 default). Twin of
 * `server/apps/forms/engine/phone.py`; the calling-code list is generated from `phonenumbers` and a
 * server test keeps it in sync. The server additionally asks `phonenumbers.is_possible_number` for
 * non-Indian numbers, so the browser may accept a few numbers the server refuses.
 * (libphonenumber-js is not a dependency, CONTRACTS / U07 brief.)
 */
const CALLING_CODES = new Set<string>(calling.codes);
const INDIA_NATIONAL = /^[6-9][0-9]{9}$/;

export function normalizePhone(raw: string): string | null {
  let s = stripText(raw);
  for (const ch of " -().\t") s = s.split(ch).join("");
  if (s === "") return null;
  let digits: string;
  let international: boolean;
  if (s.startsWith("+")) {
    digits = s.slice(1);
    international = true;
  } else if (s.startsWith("00") && s.length > 2) {
    digits = s.slice(2);
    international = true;
  } else {
    digits = s;
    international = false;
  }
  if (digits === "" || !/^[0-9]+$/.test(digits)) return null;
  let code = "";
  let national = "";
  if (!international) {
    code = "91";
    if (digits.length === 10) national = digits;
    else if (digits.length === 11 && digits.startsWith("0")) national = digits.slice(1);
    else if (digits.length === 12 && digits.startsWith("91")) national = digits.slice(2);
    else return null;
  } else {
    for (const n of [1, 2, 3]) {
      if (CALLING_CODES.has(digits.slice(0, n))) {
        code = digits.slice(0, n);
        national = digits.slice(n);
        break;
      }
    }
    if (code === "") return null;
  }
  if (code === "91") {
    if (!INDIA_NATIONAL.test(national)) return null;
  } else {
    if (code === "1" && national.length !== 10) return null;
    if (national.length < 4 || national.length > 12 || code.length + national.length > 15) {
      return null;
    }
  }
  return `+${code}${national}`;
}
