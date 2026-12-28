import { Icon } from "@/shared/components/feedback/Icon";

/** The product mark: the same on every company (v1.7, one HRMS look). */
export function HrmsMark({ size = "md" }: { size?: "md" | "lg" }) {
  const box = size === "lg" ? "h-9 w-9" : "h-7 w-7";
  return (
    <span className="flex items-center gap-2">
      <span
        aria-hidden="true"
        className={`flex ${box} shrink-0 items-center justify-center rounded-ui bg-primary-600 text-white`}
      >
        <Icon name="BriefcaseBusiness" decorative size={size === "lg" ? 20 : 16} />
      </span>
      <span className="flex flex-col leading-tight">
        <span className="font-semibold text-ink-1">HRMS</span>{" "}
        <span className="text-xs text-ink-3">Hiring</span>
      </span>
    </span>
  );
}
