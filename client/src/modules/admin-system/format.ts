import type { Tone } from "@/theme/tokens";
import type { IconName } from "@/shared/icons";

/** 1536 -> "1.5 KB", 5_242_880 -> "5.0 MB" (binary units, one decimal from KB up). */
export function formatBytes(bytes: number | null | undefined): string {
  if (bytes === null || bytes === undefined || !Number.isFinite(bytes) || bytes < 0) return "—";
  if (bytes < 1024) return `${bytes} B`;
  const units = ["KB", "MB", "GB", "TB"];
  let value = bytes / 1024;
  let unit = 0;
  while (value >= 1024 && unit < units.length - 1) {
    value /= 1024;
    unit += 1;
  }
  return `${value.toFixed(1)} ${units[unit]}`;
}

/** 130 -> "2 min", 7260 -> "2 h 1 min", 90000 -> "1 d 1 h". */
export function formatAge(seconds: number | null | undefined): string {
  if (seconds === null || seconds === undefined || !Number.isFinite(seconds)) return "—";
  const s = Math.max(0, Math.round(seconds));
  if (s < 60) return `${s} s`;
  const minutes = Math.floor(s / 60);
  if (minutes < 60) return `${minutes} min`;
  const hours = Math.floor(minutes / 60);
  if (hours < 24) return `${hours} h${minutes % 60 ? ` ${minutes % 60} min` : ""}`;
  const days = Math.floor(hours / 24);
  return `${days} d${hours % 24 ? ` ${hours % 24} h` : ""}`;
}

export interface StatusLook {
  tone: Tone;
  label: string;
  icon: IconName;
}

const LOOKS: Record<string, StatusLook> = {
  ok: { tone: "success", label: "OK", icon: "Check" },
  running: { tone: "info", label: "Running", icon: "LoaderCircle" },
  failed: { tone: "danger", label: "Failed", icon: "CircleAlert" },
  error: { tone: "danger", label: "Error", icon: "CircleAlert" },
  unreachable: { tone: "danger", label: "Unreachable", icon: "CircleAlert" },
  missing: { tone: "danger", label: "Missing", icon: "CircleAlert" },
  late: { tone: "warning", label: "Late", icon: "Clock" },
  stale: { tone: "warning", label: "Out of date", icon: "Clock" },
  none: { tone: "warning", label: "None yet", icon: "Info" },
  unknown: { tone: "neutral", label: "Unknown", icon: "CircleHelp" },
  open: { tone: "danger", label: "Open", icon: "CircleAlert" },
  retry_pending: { tone: "info", label: "Retry pending", icon: "LoaderCircle" },
  retried: { tone: "warning", label: "Retried", icon: "Clock" },
  resolved: { tone: "success", label: "Resolved", icon: "Check" },
};

/** Every status is a word plus an icon, never colour alone (accessibility guide, section 5). */
export function statusLook(status: string): StatusLook {
  return LOOKS[status] ?? { tone: "neutral", label: status || "Unknown", icon: "CircleHelp" };
}
