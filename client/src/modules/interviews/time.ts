import dayjs from "dayjs";
import customParseFormat from "dayjs/plugin/customParseFormat";
import timezone from "dayjs/plugin/timezone";
import utc from "dayjs/plugin/utc";
import { IST } from "@/shared/utils/format";

dayjs.extend(utc);
dayjs.extend(timezone);
dayjs.extend(customParseFormat);

/** An IST wall-clock date "2026-11-30" and time "14:30" to the UTC instant the API takes. */
export function istToIso(date: string, time: string): string {
  return dayjs
    .tz(`${date} ${time}`, "YYYY-MM-DD HH:mm", IST)
    .utc()
    .format("YYYY-MM-DD[T]HH:mm:ss[Z]");
}

/** The IST calendar date ("YYYY-MM-DD") and 24-hour time ("HH:mm") of a UTC instant. */
export function isoToIst(iso: string): { date: string; time: string } {
  const d = dayjs.utc(iso).tz(IST);
  return { date: d.format("YYYY-MM-DD"), time: d.format("HH:mm") };
}

/** True when the IST wall-clock moment is later than now. */
export function isFutureIst(date: string, time: string): boolean {
  return dayjs.tz(`${date} ${time}`, "YYYY-MM-DD HH:mm", IST).isAfter(dayjs());
}

export function minutesOf(time: string): number {
  const [h, m] = time.split(":").map(Number);
  return (h ?? 0) * 60 + (m ?? 0);
}
