import type { Me, MeCompany } from "@/api/hooks/me";
import { useAuthStore } from "@/shared/auth/authStore";

/** A company as `/me` returns it. Override any field. */
export function makeCompany(overrides: Partial<MeCompany> = {}): MeCompany {
  const slug = overrides.slug ?? "vdtc";
  return {
    slug,
    code: slug.toUpperCase(),
    name: slug === "vdtc" ? "V. D. Tiwari & Co." : "Vite Knowledge Pvt. Ltd.",
    roles: ["hr_admin"],
    permissions: ["requisitions.view", "jobs.view"],
    departmentIds: [],
    setupComplete: true,
    branding: {
      primary: "#1B2A4A",
      accent: "#E8692E",
      headingFont: "Cormorant Garamond",
      bodyFont: "Inter",
      logoUrl: `/api/v1/public/companies/${slug}/logo`,
    },
    ...overrides,
  };
}

/** A `/me` payload. Defaults: one company (vdtc), 30-minute idle, 2-minute warning, 60 s polling. */
export function makeMe(overrides: Partial<Me> = {}): Me {
  const companies = overrides.companies ?? [makeCompany()];
  return {
    user: {
      id: "u1",
      email: "asha@vdtc.co.in",
      fullName: "Asha Verma",
      employeeId: "E-001",
      isTechnicalAdmin: false,
      mustChangePassword: false,
    },
    companies,
    defaultCompany: companies[0]?.slug ?? null,
    session: {
      accessExpiresAt: "2099-01-01T00:00:00Z",
      absoluteExpiresAt: "2099-01-01T12:00:00Z",
      idleTimeoutSeconds: 1800,
      idleWarningSeconds: 120,
    },
    pollSeconds: 60,
    environment: "test",
    version: "0.0.0-test",
    ...overrides,
  };
}

/** Put the auth store in the signed-in state without any network. */
export function signInAs(me: Me = makeMe(), token = "test-token"): Me {
  useAuthStore.setState({
    accessToken: token,
    accessExpiresAt: "2099-01-01T00:00:00Z",
    me,
    status: "authenticated",
    logoutReason: null,
  });
  return me;
}

export function resetAuthStore(status: "booting" | "anonymous" = "anonymous"): void {
  useAuthStore.setState({
    accessToken: null,
    accessExpiresAt: null,
    me: null,
    status,
    logoutReason: null,
  });
}
