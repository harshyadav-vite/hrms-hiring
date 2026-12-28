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

/** Labels the shared `roleLabel` does not know (it lists only the assignable roles). */
const EXTRA_LABELS: Record<string, string> = { [TECHNICAL_ADMIN]: "Technical admin (full access)" };

/**
 * The signed-in person's roles in the current company, as chips, exactly as `/me` reports them
 * (a technical admin comes back as the single role "technical_admin"). Off a company page there is
 * no company, so the user flag supplies the technical admin chip.
 * Display only: nothing here decides access, which stays with permissions (usePermission).
 */
export function RoleChips({ className = "" }: { className?: string }) {
  const company = useCurrentCompany();
  const isTechnicalAdmin = useAuthStore((s) => s.me?.user.isTechnicalAdmin ?? false);
  const shown = company ? company.roles : isTechnicalAdmin ? [TECHNICAL_ADMIN] : [];
  if (shown.length === 0) return null;
  return (
    <ul aria-label="Your roles" className={`m-0 flex list-none flex-wrap gap-1 p-0 ${className}`}>
      {shown.map((role) => (
        <li key={role}>
          <ToneChip
            tone={ROLE_TONES[role] ?? "neutral"}
            label={EXTRA_LABELS[role] ?? roleLabel(role)}
          />
        </li>
      ))}
    </ul>
  );
}
