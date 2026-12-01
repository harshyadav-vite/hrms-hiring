/**
 * Pure parsing and formatting for the form fields (the "input" side). Display formatting of stored
 * values elsewhere in the app goes through `shared/utils/format` (U03); these exist because a field must
 * turn what a person types ("30/11/26", "2.30pm", "6,00,000") into the wire value.
 * AS-50: kept here, not in `format.ts`, so U02 and U03 do not touch the same file.
 */

export type Parsed<V> = { kind: "empty" } | { kind: "ok"; value: V } | { kind: "invalid" };

const EMPTY = { kind: "empty" } as const;
const INVALID = { kind: "invalid" } as const;

// ---- dates: typed DD-MM-YYYY (D01), wire ISO YYYY-MM-DD ---------------------------------------

export function isRealDate(y: number, m: number, d: number): boolean {
  if (m < 1 || m > 12 || d < 1) return false;
  const probe = new Date(Date.UTC(y, m - 1, d));
  return probe.getUTCFullYear() === y && probe.getUTCMonth() === m - 1 && probe.getUTCDate() === d;
}

/** "30-11-2026", "30/11/2026", "30.11.2026", "3-1-2026" -> "2026-11-30". */
export function parseDateText(text: string): Parsed<string> {
  const t = text.trim();
  if (t === "") return EMPTY;
  const m = /^(\d{1,2})[-/.](\d{1,2})[-/.](\d{4})$/.exec(t);
  if (!m) return INVALID;
  const [d, mo, y] = [Number(m[1]), Number(m[2]), Number(m[3])];
  if (!isRealDate(y, mo, d)) return INVALID;
  return {
    kind: "ok",
    value: `${String(y).padStart(4, "0")}-${String(mo).padStart(2, "0")}-${String(d).padStart(2, "0")}`,
  };
}

/** "2026-11-30" -> "30-11-2026"; anything else -> "". */
export function formatDateText(iso: string | null | undefined): string {
  const m = /^(\d{4})-(\d{2})-(\d{2})/.exec(iso ?? "");
  return m ? `${m[3]}-${m[2]}-${m[1]}` : "";
}

// ---- time: typed 12-hour (D02), wire "HH:mm" 24-hour ------------------------------------------

/** "2:30 pm", "02:30PM", "2.30 p.m.", "14:30", "9" (24-hour 09:00) -> "14:30". */
export function parseTimeText(text: string): Parsed<string> {
  const t = text.trim().toLowerCase().replace(/\./g, "");
  if (t === "") return EMPTY;
  const m = /^(\d{1,2})(?::?(\d{2}))?\s*(am|pm|a|p)?$/.exec(t);
  if (!m) return INVALID;
  let hour = Number(m[1]);
  const minute = m[2] === undefined ? 0 : Number(m[2]);
  const meridiem = m[3] === undefined ? undefined : m[3].startsWith("a") ? "am" : "pm";
  if (minute > 59) return INVALID;
  if (meridiem) {
    if (hour < 1 || hour > 12) return INVALID;
    if (meridiem === "pm" && hour !== 12) hour += 12;
    if (meridiem === "am" && hour === 12) hour = 0;
  } else if (hour > 23) {
    return INVALID;
  }
  return {
    kind: "ok",
    value: `${String(hour).padStart(2, "0")}:${String(minute).padStart(2, "0")}`,
  };
}

/** "14:30" -> "02:30 PM"; "00:05" -> "12:05 AM". */
export function formatTimeText(hhmm: string | null | undefined): string {
  const m = /^(\d{2}):(\d{2})/.exec(hhmm ?? "");
  if (!m) return "";
  const h = Number(m[1]);
  const suffix = h >= 12 ? "PM" : "AM";
  const h12 = h % 12 === 0 ? 12 : h % 12;
  return `${String(h12).padStart(2, "0")}:${m[2]} ${suffix}`;
}

// ---- money: integer rupees, Indian grouping (D04) ---------------------------------------------

/** 600000 -> "6,00,000"; 1234567 -> "12,34,567"; 999 -> "999". */
export function groupIndian(n: number): string {
  const digits = String(Math.trunc(Math.abs(n)));
  const sign = n < 0 ? "-" : "";
  if (digits.length <= 3) return sign + digits;
  const last3 = digits.slice(-3);
  const rest = digits.slice(0, -3).replace(/\B(?=(\d{2})+(?!\d))/g, ",");
  return `${sign}${rest},${last3}`;
}

export function formatRupees(n: number): string {
  return `₹ ${groupIndian(n)}`;
}

/** "6,00,000", "₹ 6,00,000", "600000" -> 600000. Decimals are not rupees we store: "5.5" is invalid. */
export function parseMoneyText(text: string): Parsed<number> {
  const t = text.replace(/[₹\s,]/g, "");
  if (t === "") return EMPTY;
  if (!/^\d+$/.test(t)) return INVALID;
  const n = Number(t);
  if (!Number.isSafeInteger(n)) return INVALID;
  return { kind: "ok", value: n };
}

// ---- phone: +91 default, wire E.164 (D05) -----------------------------------------------------

export const DIAL_CODES: ReadonlyArray<{ code: string; country: string }> = [
  { code: "+91", country: "India" },
  { code: "+1", country: "USA / Canada" },
  { code: "+44", country: "United Kingdom" },
  { code: "+971", country: "UAE" },
  { code: "+966", country: "Saudi Arabia" },
  { code: "+974", country: "Qatar" },
  { code: "+965", country: "Kuwait" },
  { code: "+968", country: "Oman" },
  { code: "+973", country: "Bahrain" },
  { code: "+65", country: "Singapore" },
  { code: "+60", country: "Malaysia" },
  { code: "+61", country: "Australia" },
  { code: "+49", country: "Germany" },
  { code: "+33", country: "France" },
  { code: "+81", country: "Japan" },
  { code: "+86", country: "China" },
  { code: "+92", country: "Pakistan" },
  { code: "+94", country: "Sri Lanka" },
  { code: "+880", country: "Bangladesh" },
  { code: "+977", country: "Nepal" },
  { code: "+27", country: "South Africa" },
];

export const DEFAULT_DIAL_CODE = "+91";

/** Longest known dial code the digits start with. */
function matchDialCode(digits: string): string | null {
  const hits = DIAL_CODES.map((d) => d.code).filter((c) => digits.startsWith(c.slice(1)));
  hits.sort((a, b) => b.length - a.length);
  return hits[0] ?? null;
}

/** "+919876543210" -> { code: "+91", national: "9876543210" }. Unknown prefixes keep the whole number. */
export function splitE164(e164: string | null | undefined): { code: string; national: string } {
  const digits = (e164 ?? "").replace(/\D/g, "");
  if (!digits) return { code: DEFAULT_DIAL_CODE, national: "" };
  const code = matchDialCode(digits);
  if (!code) return { code: `+${digits.slice(0, 2)}`, national: digits.slice(2) };
  return { code, national: digits.slice(code.length - 1) };
}

/**
 * Light E.164 check in the browser (the server's `phonenumbers` is the authority, CONTRACTS 12.3):
 * India needs 10 digits starting 6-9; any other country 6-12 national digits (E.164 allows 15 in total).
 * A number typed with a leading "+" overrides the code box.
 */
export function parsePhone(code: string, nationalText: string): Parsed<string> & { code?: string } {
  const typed = nationalText.trim();
  if (typed === "") return EMPTY;
  let useCode = code;
  let digits = typed.replace(/\D/g, "");
  if (typed.startsWith("+")) {
    const matched = matchDialCode(digits);
    if (!matched) return INVALID;
    useCode = matched;
    digits = digits.slice(matched.length - 1);
  } else if (/^0+\d/.test(digits) && useCode === DEFAULT_DIAL_CODE) {
    digits = digits.replace(/^0+/, ""); // trunk prefix typed by habit: 098765 43210
  }
  const codeDigits = useCode.replace(/\D/g, "");
  if (useCode === DEFAULT_DIAL_CODE) {
    if (!/^[6-9]\d{9}$/.test(digits)) return INVALID;
  } else if (digits.length < 6 || digits.length + codeDigits.length > 15) {
    return INVALID;
  }
  return { kind: "ok", value: `+${codeDigits}${digits}`, code: useCode };
}

// ---- experience: years + months (D09) ---------------------------------------------------------

export interface Experience {
  years: number;
  months: number;
}

/** 14 months -> 1 year 2 months. Negative or non-integer input becomes 0. */
export function normalizeExperience(years: number, months: number): Experience {
  const y = Number.isFinite(years) && years > 0 ? Math.trunc(years) : 0;
  const m = Number.isFinite(months) && months > 0 ? Math.trunc(months) : 0;
  return { years: y + Math.floor(m / 12), months: m % 12 };
}
