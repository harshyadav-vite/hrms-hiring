import dayjs, { type Dayjs } from "dayjs";
import customParseFormat from "dayjs/plugin/customParseFormat";
import timezone from "dayjs/plugin/timezone";
import utc from "dayjs/plugin/utc";

// The only place dates, times and money are formatted (CONTRACTS 9.7, decisions D01-D04).
// Wire values are ISO (date "2026-11-30", datetime UTC "2026-11-30T09:00:00Z"); screens show IST.

dayjs.extend(utc);
dayjs.extend(timezone);
dayjs.extend(customParseFormat);

export const IST = "Asia/Kolkata";

/** What every formatter returns for a missing or unreadable value. */
export const EMPTY = "—";

export type DateInput = string | number | Date | null | undefined;

const DATE_ONLY = /^\d{4}-\d{2}-\d{2}$/;
const TIME_ONLY = /^(\d{1,2}):(\d{2})(?::\d{2})?$/;

/** A calendar date has no time zone: format it as written, never shift it. */
function asCalendarDate(v: DateInput): Dayjs | null {
  if (typeof v === "string" && DATE_ONLY.test(v)) {
    const d = dayjs(v, "YYYY-MM-DD", true);
    return d.isValid() ? d : null;
  }
  return null;
}

/** An instant (ISO datetime, epoch ms, Date) shown on the IST wall clock. */
function asIst(v: DateInput): Dayjs | null {
  if (v === null || v === undefined || v === "") return null;
  const d = dayjs.utc(v).tz(IST);
  return d.isValid() ? d : null;
}

function dateLike(v: DateInput): Dayjs | null {
  if (v === null || v === undefined || v === "") return null;
  return asCalendarDate(v) ?? asIst(v);
}

/** 30-11-2026 */
export function formatDate(v: DateInput): string {
  const d = dateLike(v);
  return d ? d.format("DD-MM-YYYY") : EMPTY;
}

/** 30 Nov 2026 (letters and emails) */
export function formatDateLong(v: DateInput): string {
  const d = dateLike(v);
  return d ? d.format("DD MMM YYYY") : EMPTY;
}

/** 02:30 PM. Accepts an instant, or a wall-clock time string such as "14:30" or "14:30:00". */
export function formatTime(v: DateInput): string {
  if (typeof v === "string") {
    const m = TIME_ONLY.exec(v);
    if (m) {
      const h = Number(m[1]);
      const min = Number(m[2]);
      if (h > 23 || min > 59) return EMPTY;
      return `${String(h % 12 === 0 ? 12 : h % 12).padStart(2, "0")}:${m[2]} ${h < 12 ? "AM" : "PM"}`;
    }
    if (DATE_ONLY.test(v)) return EMPTY;
  }
  const d = asIst(v);
  return d ? d.format("hh:mm A") : EMPTY;
}

/** 30-11-2026 02:30 PM (IST). A bare calendar date comes back as just the date. */
export function formatDateTime(v: DateInput): string {
  if (typeof v === "string" && DATE_ONLY.test(v)) return formatDate(v);
  const d = asIst(v);
  return d ? d.format("DD-MM-YYYY hh:mm A") : EMPTY;
}

/** Indian digit grouping of a string of digits: "1234567" -> "12,34,567". */
function groupIndian(intPart: string): string {
  if (intPart.length <= 3) return intPart;
  const last3 = intPart.slice(-3);
  const rest = intPart.slice(0, -3).replace(/\B(?=(\d{2})+(?!\d))/g, ",");
  return `${rest},${last3}`;
}

/** 1432 -> "1,432", 12345678 -> "1,23,45,678". Up to 2 decimals only when not whole. */
export function formatNumber(n: number | null | undefined): string {
  if (n === null || n === undefined || !Number.isFinite(n)) return EMPTY;
  const [i = "0", f] = Math.abs(n)
    .toFixed(Number.isInteger(n) ? 0 : 2)
    .split(".");
  const sign = n < 0 && (Number(i) !== 0 || Number(f ?? 0) !== 0) ? "-" : "";
  return `${sign}${groupIndian(i)}${f ? `.${f}` : ""}`;
}

/** ₹ 6,00,000 · ₹ 1,23,45,678 · -₹ 5,000 · ₹ 1,250.50 (paise only when non-zero) */
export function formatINR(amount: number | null | undefined): string {
  if (amount === null || amount === undefined || !Number.isFinite(amount)) return EMPTY;
  const body = formatNumber(Math.abs(amount));
  return `${amount < 0 ? "-" : ""}₹ ${body}`;
}

/** 3 yrs 4 mos (zero parts are dropped; 0 and 0 -> "0 yrs"). */
export function formatExperience(years: number, months: number): string {
  const parts: string[] = [];
  if (years > 0) parts.push(`${years} ${years === 1 ? "yr" : "yrs"}`);
  if (months > 0) parts.push(`${months} ${months === 1 ? "mo" : "mos"}`);
  return parts.length ? parts.join(" ") : "0 yrs";
}

/** One decimal place (H10): 7.5, 8 -> "8.0". */
export function formatScore(x: number | null | undefined): string {
  if (x === null || x === undefined || !Number.isFinite(x)) return EMPTY;
  return x.toFixed(1);
}

/** "30-11-2026" -> "2026-11-30"; null for anything that is not a real calendar date. */
export function parseDateInput(text: string): string | null {
  const d = dayjs(text.trim(), "DD-MM-YYYY", true);
  return d.isValid() ? d.format("YYYY-MM-DD") : null;
}

/** Today's date in IST as ISO "YYYY-MM-DD". */
export function todayIst(): string {
  return dayjs().tz(IST).format("YYYY-MM-DD");
}

/** Filename stamp "30-11-2026_1430" in IST (exports, D10). */
export function fileStamp(now: DateInput = new Date()): string {
  const d = asIst(now);
  return d ? d.format("DD-MM-YYYY_HHmm") : "";
}
