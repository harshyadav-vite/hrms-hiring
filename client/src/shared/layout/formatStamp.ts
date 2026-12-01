import dayjs from "dayjs";
import timezone from "dayjs/plugin/timezone";
import utc from "dayjs/plugin/utc";

dayjs.extend(utc);
dayjs.extend(timezone);

/**
 * "2026-11-30T09:00:00Z" -> "30-11-2026 02:30 PM" (IST, D01-D03).
 * TODO(U03 format): replace with `formatDateTime` from `@/shared/utils/format` once U03 has merged.
 */
export function stamp(iso: string): string {
  const d = dayjs(iso).tz("Asia/Kolkata");
  return d.isValid() ? d.format("DD-MM-YYYY hh:mm A") : iso;
}
