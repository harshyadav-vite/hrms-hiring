import { useMemo } from "react";
import { useAuthStore } from "@/shared/auth/authStore";
import { useCurrentCompany } from "@/shared/auth/permissions";
import type { Viewer } from "./navModel";

/** The signed-in person as the menu logic sees them: company keys held now, technical admin or not. */
export function useViewer(): Viewer {
  const company = useCurrentCompany();
  const isTechnicalAdmin = useAuthStore((s) => s.me?.user.isTechnicalAdmin ?? false);
  return useMemo(
    () => ({
      slug: company?.slug ?? null,
      permissions: new Set(company?.permissions ?? []),
      isTechnicalAdmin,
    }),
    [company, isTechnicalAdmin],
  );
}
