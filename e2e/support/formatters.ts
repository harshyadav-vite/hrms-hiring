// Format rules every screen must follow (DECISIONS D01-D04): dates DD-MM-YYYY, 12-hour times with
// AM/PM, money as ₹ with Indian grouping. Assertions run against visible text; the helpers below
// also build expected strings so a test can compare a value it typed with what the screen shows.
import { expect, type Locator, type Page } from "@playwright/test";

export const DATE_DMY = /\b\d{2}-\d{2}-\d{4}\b/;
export const TIME_12H = /\b(0[1-9]|1[0-2]):[0-5]\d\s?(AM|PM)\b/;
/** A datetime as the screens show it, e.g. 30-11-2026 02:30 PM (D02). */
export const DATETIME_12H = /\b\d{2}-\d{2}-\d{4}\s+(0[1-9]|1[0-2]):[0-5]\d\s?(AM|PM)\b/;
/** ISO timestamps must never leak onto a staff or candidate screen. */
const ISO_LEAK = /\b\d{4}-\d{2}-\d{2}T\d{2}:\d{2}/;

/** DD-MM-YYYY for a calendar date (no timezone shift: pass the IST calendar date). */
export function dmy(year: number, month: number, day: number): string {
  return `${String(day).padStart(2, "0")}-${String(month).padStart(2, "0")}-${year}`;
}

/** Indian digit grouping: 600000 -> "6,00,000"; 12345678 -> "1,23,45,678". */
export function inrDigits(amount: number): string {
  const digits = Math.trunc(Math.abs(amount)).toString();
  if (digits.length <= 3) return digits;
  const last3 = digits.slice(-3);
  const rest = digits.slice(0, -3).replace(/\B(?=(\d{2})+(?!\d))/g, ",");
  return `${rest},${last3}`;
}

/** Money as the screens show it: "₹ 6,00,000". */
export function rupees(amount: number): string {
  return `₹ ${inrDigits(amount)}`;
}

/** Fails if the page shows an ISO timestamp (formats are always the display form). */
export async function expectNoIsoTimestamps(page: Page): Promise<void> {
  const text = await page.locator("body").innerText();
  expect(ISO_LEAK.test(text), "an ISO-8601 timestamp is shown on screen").toBe(false);
}

/** Asserts that a locator's visible text shows a DD-MM-YYYY date. */
export async function expectDateShown(locator: Locator): Promise<void> {
  await expect(locator).toHaveText(DATE_DMY);
}

/** Asserts that visible text carries a 12-hour time (the 24-hour form must not appear alone). */
export function expectTwelveHourIn(text: string): void {
  expect(TIME_12H.test(text), `no 12-hour time in "${text}"`).toBe(true);
}
