import { roleLabel } from "@/api/hooks/users";
import { useAuthStore } from "@/shared/auth/authStore";
import { useCurrentCompany } from "@/shared/auth/permissions";
import { ToneChip, type Tone } from "@/shared/components/chips";

const TECHNICAL_ADMIN = "technical_admin";

const ROLE_TONES: Record<string, Tone> = {
  [TECHNICAL_ADMIN]: "warning",
  hr_admin: "accent",
  recruiter: "info",
  hiring_manager: "success",
  panel_member: "neutral",
};

/**
 * The signed-in person's roles in the current company, as chips. `/me` reports a technical
 * admin as the single role "technical_admin"; off a company page the user flag supplies it.
 * Display only: access is still decided by permissions, never by these names.
 */
export function RoleChips({ className = "" }: { className?: string }) {
  const company = useCurrentCompany();
  const isTechnicalAdmin = useAuthStore((s) => s.me?.user.isTechnicalAdmin ?? false);
  const roles = [...(company?.roles ?? [])];
  if (isTechnicalAdmin && !roles.includes(TECHNICAL_ADMIN)) roles.unshift(TECHNICAL_ADMIN);
  if (roles.length === 0) return null;
  return (
    <ul aria-label="Your roles" className={`m-0 flex list-none flex-wrap gap-1 p-0 ${className}`}>
      {roles.map((role) => (
        <li key={role}>
          <ToneChip
            tone={ROLE_TONES[role] ?? "neutral"}
            label={role === TECHNICAL_ADMIN ? "Technical admin" : roleLabel(role)}
          />
        </li>
      ))}
    </ul>
  );
}
